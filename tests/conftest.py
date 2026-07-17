import time
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image
from pydantic import SecretStr

from video_director.config import Settings
from video_director.models import CreativePlan, ProductAnalysis, Shot, Storyboard
from video_director.providers.seedance import SeedanceTask
from video_director.web import build_services


def png() -> bytes:
    output = BytesIO()
    Image.new("RGB", (64, 64), "white").save(output, format="PNG")
    return output.getvalue()


def product_analysis() -> ProductAnalysis:
    return ProductAnalysis(
        category="drinkware",
        use_cases=["hydration"],
        shape_and_structure=["tall body"],
        colors_and_materials=["cream"],
        brand_text=[],
        identifying_parts=["handle"],
        allowed_selling_points=["easy to carry"],
        forbidden_claims=["leakproof"],
        appearance_lock="Preserve the visible body, handle, lid, colors and proportions.",
    )


def storyboard() -> Storyboard:
    return Storyboard(
        shots=[
            Shot(
                number=1,
                start_seconds=0,
                end_seconds=5,
                framing="wide",
                action="problem",
                camera_move="static",
                lighting="day",
                dialogue_ms_my="Aduh",
                sound="room",
                asset_aliases=["@画板"],
            ),
            Shot(
                number=2,
                start_seconds=5,
                end_seconds=10,
                framing="medium",
                action="search",
                camera_move="push",
                lighting="day",
                dialogue_ms_my="Mana ya?",
                sound="room",
                asset_aliases=["@画板"],
            ),
            Shot(
                number=3,
                start_seconds=10,
                end_seconds=15,
                framing="close",
                action="reveal",
                camera_move="orbit",
                lighting="soft",
                dialogue_ms_my="Senang dibawa!",
                sound="music",
                asset_aliases=["@画板", "@参考产品图"],
            ),
        ]
    )


class FakeOpenAI:
    def structured(self, schema_type, instructions, text, image_paths):
        if schema_type is ProductAnalysis:
            return product_analysis()
        if schema_type is CreativePlan:
            return CreativePlan(
                pain_points=["busy morning"],
                selling_points=["easy to carry"],
                theme="daily ease",
                plot="problem to reveal",
                protagonist="adult",
                locations=["home"],
                film_style="clean commercial",
            )
        return storyboard()

    def generate_board(self, prompt, image_paths):
        return png()


class FakeSeedance:
    def __init__(self) -> None:
        self.create_calls = 0

    def create_task(self, request):
        self.create_calls += 1
        return "fake-task"

    def get_task(self, task_id):
        return SeedanceTask(
            id=task_id,
            status="succeeded",
            video_url="https://example.test/final.mp4",
            error_code=None,
        )


class FakeDownload:
    status_code = 200

    def __init__(self, content: bytes) -> None:
        self.content = content

    def raise_for_status(self) -> None:
        return None


class LocalSystem:
    def __init__(self, services, seedance) -> None:
        self.services = services
        self.runs = services.runs
        self.artifacts = services.artifacts
        self.seedance = seedance

    @property
    def seedance_create_calls(self) -> int:
        return self.seedance.create_calls

    def create_confirmed_product(self) -> str:
        product_id = self.services.products.create("Cup", "No unsupported claims")
        payload = png()
        relative = Path("products") / product_id / "main.png"
        stored = self.services.store.atomic_write(relative, payload)
        self.services.products.add_image(
            product_id,
            relative,
            "image/png",
            64,
            64,
            stored.size_bytes,
            stored.sha256,
            0,
        )
        self.services.products.save_analysis(product_id, product_analysis())
        self.services.products.confirm(product_id)
        return product_id

    def create_run(self, product_id: str) -> str:
        return self.runs.create(
            product_id,
            self.services.products.snapshot(product_id),
            "",
        )

    def run_until_idle(self) -> None:
        for _ in range(20):
            if not self.services.worker.run_once():
                return
        raise AssertionError("worker did not become idle")


class RealSystem:
    def __init__(self, services) -> None:
        self.services = services
        self.runs = services.runs

    def create_run(self, product_id: str) -> str:
        return self.runs.create(
            product_id,
            self.services.products.snapshot(product_id),
            "paid smoke",
        )

    def run_until_terminal(self, run_id: str, timeout_seconds: int) -> None:
        deadline = time.monotonic() + timeout_seconds
        while time.monotonic() < deadline:
            self.services.worker.run_once()
            if self.runs.get(run_id)["status"] in {
                "completed",
                "completed_with_warnings",
                "failed",
                "submission_unknown",
            }:
                return
            time.sleep(1)
        raise TimeoutError(run_id)

    def seedance_create_count(self, run_id: str) -> int:
        return self.services.attempts.create_count(run_id)


@pytest.fixture
def local_system(tmp_path: Path, monkeypatch) -> LocalSystem:
    sample = Path("曼谷一杯到底-seedance2-15s.mp4").read_bytes()
    monkeypatch.setattr(
        "video_director.workflow.httpx.get",
        lambda *args, **kwargs: FakeDownload(sample),
    )
    settings = Settings(
        data_dir=tmp_path / "data",
        openai_api_key=SecretStr("x"),
        ark_api_key=SecretStr("y"),
        _env_file=None,
    )
    seedance = FakeSeedance()
    return LocalSystem(build_services(settings, FakeOpenAI(), seedance), seedance)


@pytest.fixture
def real_system() -> RealSystem:
    return RealSystem(build_services(Settings.load()))
