import base64
import hashlib
import json
import mimetypes
import socket
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlparse

import httpx

from video_director.compiler import compile_board_prompt, compile_seedance_prompt
from video_director.config import Settings
from video_director.models import CreativePlan, ProductAnalysis, Storyboard
from video_director.prompts import CREATIVE_PLAN_INSTRUCTIONS, STORYBOARD_INSTRUCTIONS
from video_director.providers.errors import (
    DeferredStage,
    PermanentProviderError,
    SubmissionUnknownError,
    TransientProviderError,
)


def retry_delay(attempt: int) -> int | None:
    return 2**attempt if attempt <= 3 else None


class Worker:
    def __init__(
        self,
        runs,
        handlers: dict[str, Callable[[str], None]],
        store,
        lease_seconds: int = 1200,
        batch_scheduler=None,
        analysis_queue=None,
    ) -> None:
        self.runs = runs
        self.handlers = handlers
        self.store = store
        self.lease_seconds = lease_seconds
        self.batch_scheduler = batch_scheduler
        self.analysis_queue = analysis_queue
        self.owner = f"{socket.gethostname()}-{uuid.uuid4()}"

    def run_once(self) -> bool:
        if self.batch_scheduler is not None:
            self.batch_scheduler.reconcile()
            self.batch_scheduler.tick()
        claimed = self.runs.claim_next(self.owner, self.lease_seconds)
        if claimed is None:
            return bool(self.analysis_queue and self.analysis_queue.run_one())
        try:
            self.handlers[claimed["stage_name"]](claimed["run_id"])
            self.runs.complete_stage(claimed["run_id"], claimed["stage_name"])
        except SubmissionUnknownError:
            self.runs.mark_submission_unknown(claimed["run_id"])
        except DeferredStage as error:
            self.runs.defer_stage(claimed["id"], error.delay_seconds)
        except TransientProviderError as error:
            self.runs.fail_or_retry(
                claimed,
                str(error),
                retry_delay(int(claimed["attempt_count"])),
            )
        except Exception as error:
            self.runs.fail_stage(claimed, type(error).__name__, str(error))
        return True

    def run_forever(self) -> None:
        while True:
            self.store.atomic_write(
                Path("worker.heartbeat"),
                str(time.time()).encode(),
            )
            self.runs.recover_expired()
            if not self.run_once():
                time.sleep(1)


class StageHandlers:
    def __init__(
        self,
        runs,
        products,
        artifacts,
        attempts,
        store,
        openai,
        seedance,
        media,
        settings: Settings,
    ) -> None:
        self.runs = runs
        self.products = products
        self.artifacts = artifacts
        self.attempts = attempts
        self.store = store
        self.openai = openai
        self.seedance = seedance
        self.media = media
        self.settings = settings

    def _assert_budget(self) -> None:
        self.settings.assert_budget_profile()

    def _path(self, run_id: str, artifact_type: str) -> Path | None:
        row = self.artifacts.latest(run_id, artifact_type)
        if row is None:
            return None
        path = self.store.resolve(Path(str(row["relative_path"])))
        if not path.exists():
            raise RuntimeError(f"artifact missing: {artifact_type}")
        if hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"]:
            raise RuntimeError(f"artifact integrity failed: {artifact_type}")
        return path

    def _write(
        self,
        run_id: str,
        stage: str,
        artifact_type: str,
        payload: bytes,
        mime_type: str,
    ) -> Path:
        relative = Path("runs") / run_id / artifact_type
        stored = self.store.atomic_write(relative, payload)
        self.artifacts.add(run_id, stage, artifact_type, stored, mime_type)
        return stored.absolute_path

    def prepare_input(self, run_id: str) -> None:
        if self._path(run_id, "input-snapshot.json"):
            return
        run = self.runs.get(run_id)
        snapshot = json.loads(str(run["product_snapshot_json"]))
        copied = []
        for index, source in enumerate(self.products.image_paths(str(run["product_id"])), 1):
            relative = (
                Path("runs") / run_id / "inputs" / f"product-{index:02d}{source.suffix.lower()}"
            )
            stored = self.store.atomic_write(relative, source.read_bytes())
            copied.append({"path": str(stored.relative_path), "sha256": stored.sha256})
        snapshot["images"] = copied
        self._write(
            run_id,
            "prepare_input",
            "input-snapshot.json",
            json.dumps(snapshot, ensure_ascii=False, indent=2).encode(),
            "application/json",
        )

    def generate_creative_plan(self, run_id: str) -> None:
        if self._path(run_id, "creative-plan.json"):
            return
        self._assert_budget()
        snapshot_path = self._path(run_id, "input-snapshot.json")
        if snapshot_path is None:
            raise RuntimeError("input snapshot missing")
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
        images = [self.store.resolve(Path(item["path"])) for item in snapshot["images"]]
        run = self.runs.get(run_id)
        prompt_controls = [
            (
                f"人物偏好：{run['character_prompt']}"
                if run["character_prompt"]
                else "人物偏好：留空，由系统自动设计最终人物"
            ),
            f"固定场景：{run['fixed_scene_prompt']}" if run["fixed_scene_prompt"] else "固定场景：系统自动设计",
        ]
        plan = self.openai.structured(
            CreativePlan,
            CREATIVE_PLAN_INSTRUCTIONS,
            "\n".join(
                [
                    f"产品词：{snapshot['name']}",
                    "已确认产品事实："
                    + json.dumps(snapshot["analysis"], ensure_ascii=False, separators=(",", ":")),
                    f"产品尺寸（权威事实）：{snapshot.get('dimension_summary') or json.dumps(snapshot['dimensions'], ensure_ascii=False, separators=(',', ':'))}",
                    f"用户简单需求：{run['creative_request'] or '自动生成新场景线和新钩子'}",
                    *prompt_controls,
                ]
            ),
            images,
        )
        if not plan.protagonist.strip():
            raise RuntimeError("creative plan protagonist missing")
        self._write(
            run_id,
            "generate_creative_plan",
            "creative-plan.json",
            plan.model_dump_json(indent=2).encode(),
            "application/json",
        )

    def compile_board_prompt(self, run_id: str) -> None:
        if self._path(run_id, "board-prompt.txt"):
            return
        plan_path = self._path(run_id, "creative-plan.json")
        snapshot_path = self._path(run_id, "input-snapshot.json")
        if plan_path is None or snapshot_path is None:
            raise RuntimeError("board prompt inputs missing")
        plan = CreativePlan.model_validate_json(plan_path.read_text(encoding="utf-8"))
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
        product = ProductAnalysis.model_validate(snapshot["analysis"])
        run = self.runs.get(run_id)
        self._write(
            run_id,
            "compile_board_prompt",
            "board-prompt.txt",
            compile_board_prompt(
                plan,
                product,
                fixed_scene_prompt=str(run["fixed_scene_prompt"]),
            ).encode(),
            "text/plain",
        )

    def generate_board(self, run_id: str) -> None:
        if self._path(run_id, "board.png"):
            return
        self._assert_budget()
        prompt = self._path(run_id, "board-prompt.txt")
        snapshot_path = self._path(run_id, "input-snapshot.json")
        if prompt is None or snapshot_path is None:
            raise RuntimeError("board inputs missing")
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
        images = [self.store.resolve(Path(item["path"])) for item in snapshot["images"]]
        board = self.openai.generate_board(prompt.read_text(encoding="utf-8"), images[:1])
        self._write(run_id, "generate_board", "board.png", board, "image/png")

    def generate_storyboard(self, run_id: str) -> None:
        if self._path(run_id, "storyboard.json"):
            return
        self._assert_budget()
        board = self._path(run_id, "board.png")
        plan = self._path(run_id, "creative-plan.json")
        if board is None or plan is None:
            raise RuntimeError("storyboard inputs missing")
        creative_plan = CreativePlan.model_validate_json(plan.read_text(encoding="utf-8"))
        final_character = creative_plan.protagonist.strip()
        if not final_character:
            raise RuntimeError("creative plan protagonist missing")
        snapshot_path = self._path(run_id, "input-snapshot.json")
        if snapshot_path is None:
            raise RuntimeError("storyboard input snapshot missing")
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
        dimensions_text = "产品尺寸（权威事实）：" + str(
            snapshot.get("dimension_summary")
            or json.dumps(snapshot["dimensions"], ensure_ascii=False)
        )
        run = self.runs.get(run_id)
        storyboard = self.openai.structured(
            Storyboard,
            STORYBOARD_INSTRUCTIONS,
            "\n".join(
                [
                    creative_plan.model_dump_json(indent=2),
                    dimensions_text,
                    f"最终人物设定：{final_character}",
                    f"固定场景：{run['fixed_scene_prompt'] or '系统自动设计'}",
                ]
            ),
            [board],
        )
        self._write(
            run_id,
            "generate_storyboard",
            "storyboard.json",
            storyboard.model_dump_json(indent=2).encode(),
            "application/json",
        )

    def compile_seedance_prompt(self, run_id: str) -> None:
        if self._path(run_id, "seedance-prompt.txt"):
            return
        storyboard_path = self._path(run_id, "storyboard.json")
        snapshot_path = self._path(run_id, "input-snapshot.json")
        plan_path = self._path(run_id, "creative-plan.json")
        if storyboard_path is None or snapshot_path is None or plan_path is None:
            raise RuntimeError("Seedance prompt inputs missing")
        storyboard = Storyboard.model_validate_json(storyboard_path.read_text(encoding="utf-8"))
        plan = CreativePlan.model_validate_json(plan_path.read_text(encoding="utf-8"))
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
        product = ProductAnalysis.model_validate(snapshot["analysis"])
        run = self.runs.get(run_id)
        request = str(run["creative_request"])
        self._write(
            run_id,
            "compile_seedance_prompt",
            "seedance-prompt.txt",
            compile_seedance_prompt(
                storyboard,
                product,
                request,
                protagonist=plan.protagonist,
                fixed_scene_prompt=str(run["fixed_scene_prompt"]),
            ).encode(),
            "text/plain",
        )

    @staticmethod
    def _data_url(path: Path) -> str:
        mime = mimetypes.guess_type(path.name)[0] or "image/png"
        encoded = base64.b64encode(path.read_bytes()).decode("ascii")
        return f"data:{mime};base64,{encoded}"

    def submit_seedance(self, run_id: str) -> None:
        self._assert_budget()
        existing = self.attempts.external_task_id(run_id)
        if existing:
            self.runs.set_external_task(run_id, existing)
            return
        prompt = self._path(run_id, "seedance-prompt.txt")
        if prompt is None:
            raise RuntimeError("Seedance inputs missing")
        request = self._seedance_request(run_id, prompt.read_text(encoding="utf-8"))
        task_id = self._create_seedance_task(run_id, request)
        self.runs.set_external_task(run_id, task_id)

    def _seedance_request(self, run_id: str, prompt_text: str) -> dict[str, object]:
        snapshot_path = self._path(run_id, "input-snapshot.json")
        if snapshot_path is None:
            raise RuntimeError("Seedance inputs missing")
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
        if not snapshot["images"]:
            raise RuntimeError("Seedance product image missing")
        product_image = self.store.resolve(Path(snapshot["images"][0]["path"]))
        try:
            board_image = self._path(run_id, "board.png")
        except RuntimeError as error:
            if str(error) != "artifact missing: board.png":
                raise
            raise RuntimeError("Seedance board image missing") from error
        if board_image is None:
            raise RuntimeError("Seedance board image missing")
        references: list[dict[str, object]] = [
            {
                "type": "image_url",
                "image_url": {"url": self.settings.seedance_character_asset_uri},
                "role": "reference_image",
            },
            {
                "type": "image_url",
                "image_url": {"url": self._data_url(product_image)},
                "role": "reference_image",
            },
            {
                "type": "image_url",
                "image_url": {"url": self._data_url(board_image)},
                "role": "reference_image",
            },
        ]
        if len(references) != self.settings.seedance_reference_image_limit:
            raise RuntimeError("Seedance reference image count mismatch")
        content: list[dict[str, object]] = [
            {
                "type": "text",
                "text": prompt_text,
            },
            *references,
        ]
        return {
            "content": content,
            "duration": self.settings.seedance_duration_seconds,
            "ratio": "9:16",
            "resolution": self.settings.seedance_resolution,
            "generate_audio": True,
        }

    def _create_seedance_task(self, run_id: str, request: dict[str, object]) -> str:
        canonical = json.dumps(request, sort_keys=True, separators=(",", ":"))
        fingerprint = hashlib.sha256(canonical.encode()).hexdigest()
        attempt_id = self.attempts.begin(run_id, fingerprint)
        try:
            task_id = self.seedance.create_task(request)
        except SubmissionUnknownError as error:
            self.attempts.mark_error(
                attempt_id,
                "submission_unknown",
                "submission_unknown",
                str(error),
            )
            raise
        except TransientProviderError as error:
            self.attempts.mark_error(
                attempt_id,
                "transient_error",
                type(error).__name__,
                str(error),
            )
            raise
        except PermanentProviderError as error:
            self.attempts.mark_error(
                attempt_id,
                "rejected",
                type(error).__name__,
                str(error),
            )
            raise
        self.attempts.attach_external_task(attempt_id, task_id)
        return task_id

    def poll_seedance(self, run_id: str) -> None:
        if self._path(run_id, "seedance-response.json"):
            return
        task_id = self.attempts.external_task_id(run_id)
        if task_id is None:
            raise RuntimeError("Seedance task ID missing")
        task = self.seedance.get_task(task_id)
        if task.status in {"queued", "running"}:
            raise DeferredStage(15)
        if task.status != "succeeded" or not task.video_url:
            raise RuntimeError(task.error_code or "Seedance failed")
        if urlparse(task.video_url).scheme != "https":
            raise ValueError("video URL must use HTTPS")
        self.runs.set_video_url(run_id, task.video_url)
        payload = json.dumps(
            {
                "id": task.id,
                "status": task.status,
                "video_url": task.video_url,
                "usage_tokens": task.usage_tokens,
            },
            indent=2,
        ).encode()
        self._write(
            run_id,
            "poll_seedance",
            "seedance-response.json",
            payload,
            "application/json",
        )

    def download_video(self, run_id: str) -> None:
        if self._path(run_id, "final.mp4"):
            return
        url = str(self.runs.get(run_id)["video_url"] or "")
        if urlparse(url).scheme != "https":
            raise ValueError("video URL must use HTTPS")
        try:
            response = httpx.get(url, follow_redirects=True, timeout=120)
        except (httpx.TransportError, httpx.TimeoutException) as error:
            raise TransientProviderError(str(error)) from error
        if response.status_code == 429 or response.status_code >= 500:
            raise TransientProviderError("video download temporarily failed")
        response.raise_for_status()
        if not response.content:
            raise ValueError("downloaded video is empty")
        final = self.media.normalize_vertical(
            response.content,
            self.settings.final_duration_seconds,
        )
        self._write(
            run_id,
            "download_video",
            "final.mp4",
            final,
            "video/mp4",
        )

    def validate_media(self, run_id: str) -> None:
        if self._path(run_id, "validation-report.json"):
            return
        video = self._path(run_id, "final.mp4")
        if video is None:
            raise RuntimeError("final video missing")
        report = self.media.probe(video, self.settings.final_duration_seconds)
        self._write(
            run_id,
            "validate_media",
            "validation-report.json",
            report.to_json(),
            "application/json",
        )
        self.runs.set_terminal(run_id, report.warnings)

    def mapping(self) -> dict[str, Callable[[str], None]]:
        return {
            "prepare_input": self.prepare_input,
            "generate_creative_plan": self.generate_creative_plan,
            "compile_board_prompt": self.compile_board_prompt,
            "generate_board": self.generate_board,
            "generate_storyboard": self.generate_storyboard,
            "compile_seedance_prompt": self.compile_seedance_prompt,
            "submit_seedance": self.submit_seedance,
            "poll_seedance": self.poll_seedance,
            "download_video": self.download_video,
            "validate_media": self.validate_media,
        }
