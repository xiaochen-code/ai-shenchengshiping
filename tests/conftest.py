import time
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image
from pydantic import SecretStr

from video_director.config import Settings
from video_director.catalog import ProductDimensions
from video_director.models import CreativePlan, ProductAnalysis, Shot, ShotOutline, Storyboard
from video_director.providers.seedance import SeedanceTask
from video_director.web import build_services

FIXTURE_VIDEO = Path(__file__).parent / "fixtures" / "seedance-sample.mp4"


def png(color: str = "white") -> bytes:
    output = BytesIO()
    Image.new("RGB", (64, 64), color).save(output, format="PNG")
    return output.getvalue()


def product_analysis() -> ProductAnalysis:
    return ProductAnalysis(
        dimensions={"length": 25, "width": 8, "height": 10, "unit": "cm"},
        scale_constraints=["人物手持时保持约25厘米长度的真实比例"],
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


def creative_plan() -> CreativePlan:
    return CreativePlan(
        hook="A rushed commuter realizes her usual routine has failed",
        usage_scenario="humid morning commute in Kuala Lumpur",
        pain_points=["busy morning"],
        selling_points=["easy to carry"],
        theme="daily ease",
        plot="problem to reveal",
        protagonist="young Malaysian commuter",
        locations=["apartment lobby", "covered walkway"],
        film_style="clean commercial",
        camera_language="fast handheld hook, then controlled close-ups",
        lighting="soft tropical morning light",
        color_palette="warm cream and fresh green",
        composition="vertical-safe centered action with clean negative space",
        shot_count=8,
        output_format="16:9 Chinese production board",
        shot_outline=[
            ShotOutline(
                number=number,
                visual=f"visual {number}",
                dialogue_ms_my="Aduh" if number == 1 else "",
                selling_point="easy to carry" if number >= 3 else "problem hook",
            )
            for number in range(1, 9)
        ],
    )


def storyboard() -> Storyboard:
    boundaries = [0, 1.5, 3, 5, 7, 9, 11, 13, 15]
    return Storyboard(
        total_duration=15,
        shots=[
            Shot(
                number=number,
                start_seconds=boundaries[number - 1],
                end_seconds=boundaries[number],
                scene="covered walkway",
                framing="close" if number >= 3 else "medium",
                action="product demonstration" if number >= 3 else "problem hook",
                camera_move="push" if number >= 3 else "handheld",
                camera_rhythm="quick" if number <= 2 else "steady",
                lighting="soft tropical daylight",
                dialogue_ms_my="Senang dibawa!" if number == 5 else "",
                dialogue_zh="方便携带" if number == 5 else "",
                sound="city ambience and light music",
                selling_point="easy to carry" if number >= 3 else "problem hook",
                transition="match cut",
                asset_aliases=["@画板", "@产品图"] if number >= 3 else ["@画板"],
            )
            for number in range(1, 9)
        ],
    )


class FakeOpenAI:
    def __init__(self) -> None:
        self.structured_calls = []
        self.board_image_paths = []

    def structured(self, schema_type, instructions, text, image_paths):
        self.structured_calls.append((schema_type, instructions, text, image_paths))
        if schema_type is ProductAnalysis:
            return product_analysis()
        if schema_type is CreativePlan:
            return creative_plan()
        return storyboard()

    def generate_board(self, prompt, image_paths):
        self.board_image_paths = list(image_paths)
        return png("blue")


class FakeSeedance:
    def __init__(self) -> None:
        self.create_calls = 0
        self.last_request = None

    def create_task(self, request):
        self.create_calls += 1
        self.last_request = request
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
    def __init__(self, services, openai, seedance) -> None:
        self.services = services
        self.runs = services.runs
        self.artifacts = services.artifacts
        self.openai = openai
        self.seedance = seedance

    @property
    def seedance_create_calls(self) -> int:
        return self.seedance.create_calls

    @property
    def seedance_request(self):
        return self.seedance.last_request

    def create_confirmed_product(self, image_count: int = 1) -> str:
        product_id = self.services.products.create(
            "Cup",
            "No unsupported claims",
            sku="TEST-CUP",
            family_name="Cup",
        )
        payload = png()
        for index in range(image_count):
            relative = Path("products") / product_id / f"{index}.png"
            stored = self.services.store.atomic_write(relative, payload)
            self.services.products.add_image(
                product_id,
                relative,
                "image/png",
                64,
                64,
                stored.size_bytes,
                stored.sha256,
                index,
            )
        self.services.products.set_dimensions(
            product_id, ProductDimensions(length=25, width=8, height=10, unit="cm")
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
    sample = FIXTURE_VIDEO.read_bytes()
    monkeypatch.setattr(
        "video_director.workflow.httpx.get",
        lambda *args, **kwargs: FakeDownload(sample),
    )
    settings = Settings(
        data_dir=tmp_path / "data",
        openai_api_key=SecretStr("x"),
        ark_api_key=SecretStr("y"),
        seedance_character_asset_id="asset-test-character-1",
        _env_file=None,
    )
    openai = FakeOpenAI()
    seedance = FakeSeedance()
    return LocalSystem(build_services(settings, openai, seedance), openai, seedance)


@pytest.fixture
def real_system() -> RealSystem:
    return RealSystem(build_services(Settings.load()))
