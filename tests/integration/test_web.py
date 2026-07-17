from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import SecretStr

from video_director.config import Settings
from video_director.models import CreativePlan, ProductAnalysis, Shot, Storyboard
from video_director.web import build_services, create_app


def png() -> bytes:
    output = BytesIO()
    Image.new("RGB", (64, 64), "white").save(output, format="PNG")
    return output.getvalue()


class FakeOpenAI:
    def structured(self, schema_type, instructions, text, image_paths):
        if schema_type is ProductAnalysis:
            return ProductAnalysis(
                category="drinkware",
                use_cases=["hydration"],
                shape_and_structure=["tall body"],
                colors_and_materials=["cream"],
                brand_text=[],
                identifying_parts=["handle"],
                allowed_selling_points=["easy to carry"],
                forbidden_claims=["leakproof"],
                appearance_lock="Preserve the body, handle, lid, colors and proportions.",
            )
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

    def generate_board(self, prompt, image_paths):
        return png()


class FakeSeedance:
    def create_task(self, request):
        return "fake-task"


@pytest.fixture
def app_services(tmp_path: Path):
    settings = Settings(
        data_dir=tmp_path / "data",
        openai_api_key=SecretStr("x"),
        ark_api_key=SecretStr("y"),
        _env_file=None,
    )
    services = build_services(settings, FakeOpenAI(), FakeSeedance())

    def create_confirmed_product(name: str, payloads: list[bytes]) -> str:
        product_id = services.products.create(name, "No unsupported claims")
        for index, payload in enumerate(payloads):
            relative = Path("products") / product_id / f"{index}.png"
            stored = services.store.atomic_write(relative, payload)
            services.products.add_image(
                product_id, relative, "image/png", 64, 64, stored.size_bytes, stored.sha256, index
            )
        services.products.save_analysis(
            product_id, FakeOpenAI().structured(ProductAnalysis, "", "", [])
        )
        services.products.confirm(product_id)
        return product_id

    services.create_confirmed_product = create_confirmed_product
    return services


def test_product_requires_a_decodable_image(app_services) -> None:
    client = TestClient(create_app(app_services))
    response = client.post(
        "/products",
        data={"name": "Broken", "user_notes": ""},
        files=[("images", ("bad.png", b"bad", "image/png"))],
    )
    assert response.status_code == 422


def test_confirmed_product_can_create_fixed_15_second_run(app_services) -> None:
    client = TestClient(create_app(app_services))
    product_id = app_services.create_confirmed_product("Cup", [png()])
    response = client.post("/runs/new", data={"product_id": product_id}, follow_redirects=False)
    assert response.status_code == 303
    run = app_services.runs.get(response.headers["location"].rsplit("/", 1)[-1])
    assert run["current_stage"] == "prepare_input"


def test_redesigned_dashboard_pages_and_thumbnail_render(app_services) -> None:
    client = TestClient(create_app(app_services))
    product_id = app_services.create_confirmed_product("Cup", [png()])
    run_id = app_services.runs.create(
        product_id,
        app_services.products.snapshot(product_id),
        "",
    )

    products = client.get("/products")
    runs = client.get("/runs")
    detail = client.get(f"/runs/{run_id}")
    thumbnail = client.get(f"/products/{product_id}/thumbnail")

    assert products.status_code == 200
    assert "产品资产库" in products.text
    assert runs.status_code == 200
    assert "生成任务" in runs.text
    assert detail.status_code == 200
    assert detail.text.count('class="stage-item') == 10
    assert thumbnail.status_code == 200
    assert thumbnail.headers["content-type"] == "image/png"
