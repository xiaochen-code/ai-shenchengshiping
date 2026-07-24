from io import BytesIO
from pathlib import Path
import re
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import SecretStr

from video_director.config import Settings
from video_director.catalog import ProductDimensions
from video_director.models import CreativePlan, ProductAnalysis, Shot, ShotOutline, Storyboard
from video_director.product_review import format_product_analysis_json
from video_director.web import build_services, create_app


def png(color: str = "white") -> bytes:
    output = BytesIO()
    Image.new("RGB", (64, 64), color).save(output, format="PNG")
    return output.getvalue()


def create_completed_run_for_editing(app_services, *, with_video: bool = True) -> str:
    product_id = app_services.create_confirmed_product("Edit Cup", [png()])
    run_id = app_services.runs.create(
        product_id, app_services.products.snapshot(product_id), ""
    )
    with app_services.db.transaction() as connection:
        connection.execute("UPDATE runs SET status='completed' WHERE id=?", (run_id,))
    if with_video:
        stored = app_services.store.atomic_write(
            Path("runs") / run_id / "final.mp4", b"video"
        )
        app_services.artifacts.add(
            run_id, "validate_media", "final.mp4", stored, "video/mp4"
        )
    return run_id


class FakeOpenAI:
    def embed(self, texts):
        return [[0.1, 0.2, 0.3] for _ in texts]

    def structured(self, schema_type, instructions, text, image_paths):
        if schema_type is ProductAnalysis:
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
                appearance_lock="Preserve the body, handle, lid, colors and proportions.",
            )
        if schema_type is CreativePlan:
            return CreativePlan(
                hook="commuter problem",
                usage_scenario="Kuala Lumpur commute",
                pain_points=["busy morning"],
                selling_points=["easy to carry"],
                theme="daily ease",
                plot="problem to reveal",
                protagonist="adult",
                locations=["home"],
                film_style="clean commercial",
                camera_language="quick hook then steady close-ups",
                lighting="soft morning light",
                color_palette="warm cream",
                composition="vertical-safe centered action",
                shot_count=8,
                output_format="16:9 Chinese production board",
                shot_outline=[
                    ShotOutline(
                        number=number,
                        visual=f"visual {number}",
                        dialogue_ms_my="",
                        selling_point="easy to carry",
                    )
                    for number in range(1, 9)
                ],
            )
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
                    camera_move="push",
                    camera_rhythm="quick" if number <= 2 else "steady",
                    lighting="soft morning light",
                    dialogue_ms_my="Senang dibawa!" if number == 5 else "",
                    dialogue_zh="方便携带" if number == 5 else "",
                    sound="city ambience",
                    selling_point="easy to carry" if number >= 3 else "problem hook",
                    transition="match cut",
                    asset_aliases=(["@画板", "@参考产品图"] if number >= 3 else ["@画板"]),
                )
                for number in range(1, 9)
            ],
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
        product_id = services.products.create(
            name,
            "No unsupported claims",
            sku=f"TEST-{name.upper().replace(' ', '-')}",
            family_name=name,
        )
        for index, payload in enumerate(payloads):
            relative = Path("products") / product_id / f"{index}.png"
            stored = services.store.atomic_write(relative, payload)
            services.products.add_image(
                product_id, relative, "image/png", 64, 64, stored.size_bytes, stored.sha256, index
            )
        services.products.set_dimensions(
            product_id, ProductDimensions(length=25, width=8, height=10, unit="cm")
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


def test_dimension_route_saves_values_and_resets_analysis(app_services) -> None:
    client = TestClient(create_app(app_services))
    product_id = app_services.create_confirmed_product("Cup", [png()])

    response = client.post(
        f"/products/{product_id}/dimensions",
        data={"length": "30", "width": "9", "height": "11", "unit": "cm"},
        follow_redirects=False,
    )

    assert response.status_code == 303
    product = app_services.products.get(product_id)
    assert product["dimension_length"] == 30
    assert product["analysis_status"] == "draft"


def test_chinese_json_review_updates_analysis(app_services) -> None:
    client = TestClient(create_app(app_services))
    product_id = app_services.create_confirmed_product("Old name", [png()])
    product = app_services.products.get(product_id)
    analysis = ProductAnalysis.model_validate_json(str(product["analysis_json"]))
    analysis = analysis.model_copy(
        update={
            "category": "不锈钢食品容器",
            "allowed_selling_points": ["分离式上盖"],
        }
    )
    response = client.post(
        f"/products/{product_id}/confirm",
        data={"analysis_json": format_product_analysis_json(analysis.model_dump_json())},
        follow_redirects=False,
    )

    assert response.status_code == 303
    product = app_services.products.get(product_id)
    assert product["name"] == "Old name"
    assert product["analysis_status"] == "confirmed"
    analysis = ProductAnalysis.model_validate_json(str(product["analysis_json"]))
    assert analysis.allowed_selling_points == ["分离式上盖"]


def test_invalid_review_does_not_partially_update(app_services) -> None:
    client = TestClient(create_app(app_services))
    product_id = app_services.create_confirmed_product("Original", [png()])
    before = app_services.products.get(product_id)

    response = client.post(
        f"/products/{product_id}/confirm",
        data={"analysis_json": '{"产品类别": "不完整"}'},
    )

    assert response.status_code == 422
    after = app_services.products.get(product_id)
    assert after["name"] == before["name"]
    assert after["dimension_length"] == before["dimension_length"]
    assert after["analysis_json"] == before["analysis_json"]


def test_products_page_uses_editable_chinese_json_review(app_services) -> None:
    client = TestClient(create_app(app_services))
    app_services.create_confirmed_product("Cup", [png()])

    html = client.get("/products?workspace=1").text

    assert "产品分析 JSON" in html
    assert "人工核对后可直接编辑" in html
    assert "产品类别" in html
    assert "允许使用的卖点" in html
    assert 'name="analysis_json"' in html
    assert "高级 JSON（仅读）" not in html


def test_user_handbook_is_available_as_a_closable_global_dialog(app_services) -> None:
    client = TestClient(create_app(app_services))

    marketing = client.get("/products")
    workspace = client.get("/products?workspace=1")

    for page in (marketing.text, workspace.text):
        assert 'data-handbook-open' in page
        assert 'id="user-handbook-dialog"' in page
        assert 'data-handbook-close' in page
        assert "用户使用必读手册" in page
        assert "第一次使用，照着这 6 步做" in page


def test_run_pages_display_creation_time_in_beijing_timezone(app_services) -> None:
    client = TestClient(create_app(app_services))
    product_id = app_services.create_confirmed_product("Time Cup", [png()])
    run_id = app_services.runs.create(
        product_id, app_services.products.snapshot(product_id), ""
    )
    with app_services.db.transaction() as connection:
        connection.execute(
            "UPDATE runs SET created_at='2026-07-22T18:30:00+00:00' WHERE id=?",
            (run_id,),
        )

    assert "2026-07-23 02:30" in client.get("/runs").text
    assert "2026-07-23 02:30" in client.get(f"/runs/{run_id}").text


def test_completed_run_can_be_marked_for_editing_and_shows_in_list(app_services) -> None:
    client = TestClient(create_app(app_services))
    run_id = create_completed_run_for_editing(app_services)

    response = client.post(f"/runs/{run_id}/edit-later", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == f"/runs/{run_id}"
    assert app_services.runs.get(run_id)["edit_later_at"] is not None
    assert "已标记待剪辑" in client.get(f"/runs/{run_id}").text
    assert "待剪辑" in client.get("/runs").text


def test_edit_later_marker_can_be_cleared_manually(app_services) -> None:
    client = TestClient(create_app(app_services))
    run_id = create_completed_run_for_editing(app_services)
    app_services.runs.mark_edit_later(run_id)

    response = client.post(
        f"/runs/{run_id}/edit-later/clear", follow_redirects=False
    )

    assert response.status_code == 303
    assert app_services.runs.get(run_id)["edit_later_at"] is None
    assert "待会下载剪辑" in client.get(f"/runs/{run_id}").text


def test_non_completed_run_cannot_be_marked_for_editing(app_services) -> None:
    client = TestClient(create_app(app_services))
    product_id = app_services.create_confirmed_product("Queued Cup", [png()])
    run_id = app_services.runs.create(
        product_id, app_services.products.snapshot(product_id), ""
    )

    response = client.post(f"/runs/{run_id}/edit-later")

    assert response.status_code == 409
    assert app_services.runs.get(run_id)["edit_later_at"] is None


def test_preview_keeps_edit_later_but_download_clears_it(app_services) -> None:
    client = TestClient(create_app(app_services))
    run_id = create_completed_run_for_editing(app_services)
    app_services.runs.mark_edit_later(run_id)

    preview = client.get(f"/runs/{run_id}/video")

    assert preview.status_code == 200
    assert app_services.runs.get(run_id)["edit_later_at"] is not None

    download = client.get(f"/runs/{run_id}/video/download")

    assert download.status_code == 200
    assert "attachment" in download.headers["content-disposition"]
    assert app_services.runs.get(run_id)["edit_later_at"] is None


def test_missing_download_keeps_edit_later_marker(app_services) -> None:
    client = TestClient(create_app(app_services))
    run_id = create_completed_run_for_editing(app_services, with_video=False)
    app_services.runs.mark_edit_later(run_id)

    response = client.get(f"/runs/{run_id}/video/download")

    assert response.status_code == 404
    assert app_services.runs.get(run_id)["edit_later_at"] is not None


def test_completed_history_runs_can_be_downloaded_as_zip(app_services) -> None:
    client = TestClient(create_app(app_services))
    first_run = create_completed_run_for_editing(app_services)
    first = app_services.runs.get(first_run)
    product_id = str(first["product_id"])
    second_run = app_services.runs.create(
        product_id, app_services.products.snapshot(product_id), ""
    )
    with app_services.db.transaction() as connection:
        connection.execute("UPDATE runs SET status='completed' WHERE id=?", (second_run,))
    stored = app_services.store.atomic_write(
        Path("runs") / second_run / "final.mp4", b"video"
    )
    app_services.artifacts.add(
        second_run, "validate_media", "final.mp4", stored, "video/mp4"
    )

    page = client.get("/runs")
    response = client.post(
        "/runs/download",
        data={"run_ids": [first_run, second_run]},
    )

    assert page.status_code == 200
    assert "下载选中成片 ZIP" in page.text
    assert f'value="{first_run}"' in page.text
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    with ZipFile(BytesIO(response.content)) as archive:
        names = archive.namelist()
        assert len(names) == 2
        assert all(name.endswith(".mp4") for name in names)
        assert [archive.read(name) for name in names] == [b"video", b"video"]


def test_history_zip_requires_a_downloadable_completed_run(app_services) -> None:
    client = TestClient(create_app(app_services))
    product_id = app_services.create_confirmed_product("Pending Cup", [png()])
    pending_run = app_services.runs.create(
        product_id, app_services.products.snapshot(product_id), ""
    )

    response = client.post("/runs/download", data={"run_ids": pending_run})

    assert response.status_code == 422
    assert "没有可下载的已完成成片" in response.text


def test_create_product_accepts_round_dimensions(app_services) -> None:
    client = TestClient(create_app(app_services))
    response = client.post(
        "/products",
        data={
            "name": "圆盒",
            "sku": "ROUND-BOX-1",
            "family_name": "圆盒",
            "dimension_profile": "round",
            "dimension_value_1": "10",
            "dimension_value_2": "5",
            "dimension_unit": "cm",
        },
        files=[("images", ("box.png", png(), "image/png"))],
        follow_redirects=False,
    )

    assert response.status_code == 303
    product = app_services.products.find_by_identifier("ROUND-BOX-1")
    assert product is not None
    assert product["dimension_profile"] == "round"
    assert product["dimension_length"] == 10
    assert product["dimension_width"] == 10
    assert product["dimension_height"] == 5


def test_create_product_updates_existing_sku_and_appends_images(app_services) -> None:
    client = TestClient(create_app(app_services))
    common = {
        "sku": "EXISTING-1",
        "family_name": "Tray",
        "dimension_profile": "standard",
        "dimension_value_1": "25",
        "dimension_value_2": "20",
        "dimension_value_3": "5",
        "dimension_unit": "cm",
    }
    first = client.post(
        "/products",
        data={**common, "name": "Old tray"},
        files=[("images", ("white.png", png("white"), "image/png"))],
        follow_redirects=False,
    )
    second = client.post(
        "/products",
        data={**common, "name": "Updated tray"},
        files=[("images", ("black.png", png("black"), "image/png"))],
        follow_redirects=False,
    )

    assert first.status_code == 303
    assert second.status_code == 303
    product = app_services.products.find_by_identifier("EXISTING-1")
    assert product is not None
    assert product["name"] == "Updated tray"
    assert len(app_services.products.image_paths(str(product["id"]))) == 2


def test_product_without_dimensions_cannot_be_analyzed(app_services) -> None:
    client = TestClient(create_app(app_services))
    product_id = app_services.products.create("Cup", "", sku="NO-SIZE", family_name="Cup")
    response = client.post(f"/products/{product_id}/analyze")
    assert response.status_code == 422
    assert "请先填写产品长、宽、高和单位" in response.text


def test_replace_images_replaces_whole_set_and_resets_analysis(app_services) -> None:
    client = TestClient(create_app(app_services))
    product_id = app_services.create_confirmed_product("Cup", [png(), png()])
    before_page = client.get("/products?workspace=1")
    before_url = re.search(
        rf'/products/{product_id}/thumbnail\?v=([^"&]+)', before_page.text
    )
    replacement = png("black")

    response = client.post(
        f"/products/{product_id}/images/replace",
        files=[("images", ("replacement.png", replacement, "image/png"))],
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert len(app_services.products.image_paths(product_id)) == 1
    assert app_services.products.image_paths(product_id)[0].read_bytes() == replacement
    assert app_services.products.get(product_id)["analysis_status"] == "draft"
    after_page = client.get("/products?workspace=1")
    after_url = re.search(
        rf'/products/{product_id}/thumbnail\?v=([^"&]+)', after_page.text
    )
    assert before_url is not None
    assert after_url is not None
    assert before_url.group(1) != after_url.group(1)


def test_remove_referenced_product_and_run_from_web(app_services) -> None:
    client = TestClient(create_app(app_services))
    product_id = app_services.create_confirmed_product("Cup", [png()])
    run_id = app_services.runs.create(
        product_id, app_services.products.snapshot(product_id), ""
    )

    removed = client.post(f"/products/{product_id}/remove", follow_redirects=False)
    assert removed.status_code == 303
    assert "result=deleted" in removed.headers["location"]
    assert product_id not in {row["id"] for row in app_services.products.list_all()}
    with pytest.raises(ValueError, match="run not found"):
        app_services.runs.get(run_id)


def test_product_management_is_collapsed_unless_dimensions_are_missing(app_services) -> None:
    client = TestClient(create_app(app_services))
    complete_id = app_services.create_confirmed_product("Complete", [png()])
    missing_id = app_services.products.create(
        "Missing", "", sku="MISSING-SIZE", family_name="Missing"
    )

    page = client.get("/products?workspace=1")

    assert f'id="management-{complete_id}" class="product-management"' in page.text
    assert f'id="management-{missing_id}" class="product-management" open' in page.text
    assert "管理产品资料" in page.text
    assert "请先补充尺寸" in page.text
    assert "替换全部图片" in page.text
    assert 'class="danger-zone"' in page.text


def test_product_management_styles_are_served(app_services) -> None:
    css = TestClient(create_app(app_services)).get("/static/app.css").text
    for selector in (
        ".product-management",
        ".dimension-editor",
        ".compact-upload-zone",
        ".danger-zone",
    ):
        assert selector in css


def test_product_library_selection_mode_marks_eligible_and_ineligible_products(
    app_services,
) -> None:
    eligible = app_services.create_confirmed_product("Ready", [png()])
    missing_dimensions = app_services.products.create(
        "No Size", "", sku="NO-SIZE", family_name="Test"
    )
    client = TestClient(create_app(app_services))

    library = client.get("/products?workspace=1")
    page = client.get("/products?workspace=1&select=1")

    assert 'href="/products?workspace=1&select=1"' in library.text
    assert page.status_code == 200
    assert 'action="/batches/quick/confirm"' in page.text
    assert f'value="{eligible}"' in page.text
    assert f'value="{missing_dimensions}"' in page.text
    assert "待补尺寸" in page.text
    assert "批量制作视频" in page.text
    assert "取消选择" in page.text

    eligible_card = page.text.split(f'id="product-{eligible}"', 1)[1].split(
        "</article>", 1
    )[0]
    ineligible_card = page.text.split(
        f'id="product-{missing_dimensions}"', 1
    )[1].split("</article>", 1)[0]
    assert " disabled" not in eligible_card
    assert " disabled" in ineligible_card
    assert "<form" not in eligible_card
    assert "<details" not in eligible_card


def test_product_library_selection_assets_are_served(app_services) -> None:
    client = TestClient(create_app(app_services))

    page = client.get("/products?workspace=1&select=1").text
    css = client.get("/static/app.css").text
    javascript = client.get("/static/app.js").text

    assert 'class="quick-batch-selection-form"' in page
    selection_bar = page.split('class="quick-batch-selection-bar"', 1)[1].split(
        "</footer>", 1
    )[0]
    submit_button = selection_bar.split('type="submit"', 1)[1].split(">", 1)[0]
    assert " disabled" not in submit_button
    assert css.count(".landing-page > .quick-batch-selection-form") == 2
    assert ".quick-batch-selection-form > .product-grid" in css
    for selector in (
        ".selection-product-card",
        ".product-selection-control",
        ".selection-ineligible-reason",
        ".quick-batch-selection-bar",
    ):
        assert selector in css
    assert "[data-quick-batch-selection]" in javascript
    assert "data-selection-total" in javascript
    assert "submit.disabled = selected === 0;" in javascript
    assert 'box.addEventListener("change", refresh)' in javascript
    assert "refresh();" in javascript


def one_row_catalog(sku: str) -> bytes:
    return (
        "SKU,产品名称,系列,品牌,型号,颜色,规格JSON,系列共用卖点,系列禁用声明,别名,图片,产品备注\n"
        f"{sku},粉色吹风机,便携吹风机,ORIGO,HD01,粉色,{{}},便携,禁止编造功率,PINK-DRYER,,\n"
    ).encode("utf-8-sig")


def test_catalog_import_page_and_template(app_services) -> None:
    client = TestClient(create_app(app_services))
    page = client.get("/products/import")
    template = client.get("/products/import/template.xlsx")
    assert page.status_code == 200
    assert "批量导入产品" in page.text
    assert 'accept=".xlsx,.csv"' in page.text
    assert 'accept=".zip"' in page.text
    assert template.status_code == 200
    assert template.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )


def test_product_import_page_offers_simple_and_full_templates(
    app_services,
) -> None:
    client = TestClient(create_app(app_services))

    page = client.get("/products/import")
    simple = client.get("/products/import/simple-template.xlsx")
    full = client.get("/products/import/template.xlsx")

    assert page.status_code == 200
    assert "下载简版模板" in page.text
    assert "下载完整模板" in page.text
    assert simple.status_code == 200
    assert full.status_code == 200
    assert simple.content.startswith(b"PK")
    assert full.content.startswith(b"PK")


def test_manual_product_requires_sku(app_services) -> None:
    client = TestClient(create_app(app_services))
    response = client.post(
        "/products",
        data={"name": "Pink Dryer", "family_name": "Portable Dryer", "sku": ""},
        files=[("images", ("product.png", png(), "image/png"))],
    )
    assert response.status_code == 422


def test_catalog_post_renders_import_summary(app_services) -> None:
    client = TestClient(create_app(app_services))
    response = client.post(
        "/products/import",
        files={
            "catalog_file": (
                "catalog.csv",
                one_row_catalog("HD-PINK-01"),
                "text/csv",
            )
        },
    )
    assert response.status_code == 200
    assert "缺少图片 1" in response.text
    assert "HD-PINK-01" in response.text


def test_confirmed_product_can_create_fixed_15_second_run(app_services) -> None:
    client = TestClient(create_app(app_services))
    product_id = app_services.create_confirmed_product("Cup", [png()])
    response = client.post("/runs/new", data={"product_id": product_id}, follow_redirects=False)
    assert response.status_code == 303
    run = app_services.runs.get(response.headers["location"].rsplit("/", 1)[-1])
    assert run["current_stage"] == "prepare_input"


def test_single_run_removes_and_ignores_character_and_scene_controls(app_services) -> None:
    client = TestClient(create_app(app_services))
    product_id = app_services.create_confirmed_product("Cup", [png()])

    page = client.get(f"/runs/new?product_id={product_id}")
    response = client.post(
        "/runs/new",
        data={
            "product_id": product_id,
            "creative_request": "突出便携",
            "character_prompt": " 穆斯林卡通女性 ",
            "fixed_scene_prompt": " 明亮客厅 ",
        },
        follow_redirects=False,
    )

    assert 'name="character_prompt"' not in page.text
    assert "人物偏好" not in page.text
    assert 'name="fixed_scene_prompt"' not in page.text
    assert "固定场景" not in page.text
    run = app_services.runs.get(response.headers["location"].rsplit("/", 1)[-1])
    assert run["character_prompt"] == ""
    assert run["fixed_scene_prompt"] == ""
    detail = client.get(response.headers["location"])
    assert detail.status_code == 200
    assert "本次生成要求" in detail.text
    assert "突出便携" in detail.text
    assert "人物偏好" not in detail.text
    assert "固定场景" not in detail.text
    assert "穆斯林卡通女性" not in detail.text
    assert "明亮客厅" not in detail.text


def test_prompt_preset_can_be_soft_deleted_from_single_run_page(app_services) -> None:
    client = TestClient(create_app(app_services))
    preset_id = app_services.prompt_presets.remember("scene", "客厅", "明亮客厅")

    response = client.post(
        f"/prompt-presets/{preset_id}/delete",
        data={"return_to": "/runs/new"},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"] == "/runs/new"
    assert app_services.prompt_presets.list_active("scene") == []


def test_redesigned_dashboard_pages_and_thumbnail_render(app_services) -> None:
    client = TestClient(create_app(app_services))
    product_id = app_services.create_confirmed_product("Cup", [png()])
    run_id = app_services.runs.create(
        product_id,
        app_services.products.snapshot(product_id),
        "",
    )

    products = client.get("/products")
    workspace = client.get("/products?workspace=1")
    new_run = client.get(f"/runs/new?product_id={product_id}")
    runs = client.get("/runs")
    detail = client.get(f"/runs/{run_id}")
    thumbnail = client.get(f"/products/{product_id}/thumbnail")
    app_css = client.get("/static/app.css")
    app_js = client.get("/static/app.js")

    assert products.status_code == 200
    assert 'class="cosmic-shell"' in products.text
    assert 'class="cosmic-nav"' in products.text
    assert 'class="cosmic-hero"' in products.text
    assert "把重复的视频生产" in products.text
    assert "欧智批量视频工作空间" in products.text
    assert 'href="/products?workspace=1"' in products.text
    assert 'href="/products/import"' in products.text
    assert 'href="/batches/new"' in products.text
    assert 'href="/runs"' in products.text
    assert "登录" not in products.text
    assert 'class="sidebar"' not in products.text
    assert "添加新产品" not in products.text
    assert workspace.status_code == 200
    assert "产品资产库" in workspace.text
    assert 'data-submit-label="正在分析…"' in workspace.text
    assert "¥20.00" in workspace.text
    assert "data-confirm-paid" not in workspace.text
    assert "把重复的视频生产" not in workspace.text
    assert new_run.status_code == 200
    assert 'class="cosmic-shell"' in new_run.text
    assert 'class="cosmic-nav"' in new_run.text
    assert "data-product-picker" in new_run.text
    assert f'src="/products/{product_id}/thumbnail?v=' in new_run.text
    assert 'placeholder="搜索产品名或 SKU"' in new_run.text
    assert 'data-submit-label="正在生成…"' in new_run.text
    assert "data-confirm-paid" not in new_run.text
    assert new_run.text.count("价格 ¥20.00/条") == 1
    assert "前端统一展示价格" in new_run.text
    assert "全链路费用拆分" not in new_run.text
    assert "Seedance 2.0 Mini 480P" not in new_run.text
    assert "预算上限" not in new_run.text
    assert "¥3.83" not in new_run.text
    assert runs.status_code == 200
    assert 'class="cosmic-shell"' in runs.text
    assert 'class="cosmic-nav"' in runs.text
    assert "生成任务" in runs.text
    assert detail.status_code == 200
    assert 'class="cosmic-shell"' in detail.text
    assert 'class="cosmic-nav"' in detail.text
    assert detail.text.count('class="stage-item') == 10
    assert detail.text.count("价格 ¥20.00/条") == 1
    assert "前端统一展示价格" in detail.text
    assert "全链路费用拆分" not in detail.text
    assert "预算上限" not in detail.text
    assert "GPT 文本/视觉 · 预估" not in detail.text
    assert "Seedance 15 秒 · 预估" not in detail.text
    assert thumbnail.status_code == 200
    assert thumbnail.headers["content-type"] == "image/png"
    assert thumbnail.headers["cache-control"] == "no-store, max-age=0"
    assert app_css.status_code == 200
    assert "color-scheme: light;" in app_css.text
    assert "欧智白色官网界面" in app_css.text
    assert app_js.status_code == 200
    assert "window.confirm" not in app_js.text
    assert "data-submit-label" in app_js.text


def test_active_run_can_be_stopped_from_detail_page(app_services) -> None:
    client = TestClient(create_app(app_services))
    product_id = app_services.create_confirmed_product("Stop Cup", [png()])
    run_id = app_services.runs.create(
        product_id,
        app_services.products.snapshot(product_id),
        "",
    )

    page = client.get(f"/runs/{run_id}")
    assert f'action="/runs/{run_id}/cancel"' in page.text
    assert "停止生成" in page.text
    assert "已提交到 Seedance 的任务可能仍继续运行和计费" in page.text

    response = client.post(f"/runs/{run_id}/cancel", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == f"/runs/{run_id}"
    assert app_services.runs.get(run_id)["status"] == "cancelled"
    assert {stage["status"] for stage in app_services.runs.list_stages(run_id)} == {
        "cancelled"
    }


def test_cancelled_run_page_stops_refreshing_and_shows_stopped_state(app_services) -> None:
    client = TestClient(create_app(app_services))
    product_id = app_services.create_confirmed_product("Stopped Cup", [png()])
    run_id = app_services.runs.create(
        product_id,
        app_services.products.snapshot(product_id),
        "",
    )
    app_services.runs.cancel(run_id)

    page = client.get(f"/runs/{run_id}")

    assert page.status_code == 200
    assert "已停止" in page.text
    assert 'http-equiv="refresh"' not in page.text
    assert f'action="/runs/{run_id}/cancel"' not in page.text
    assert "本地生成链路已停止" in page.text
    assert "平台侧可能仍继续运行和计费" in page.text


def test_terminal_run_cancel_route_returns_conflict(app_services) -> None:
    client = TestClient(create_app(app_services))
    product_id = app_services.create_confirmed_product("Done Cup", [png()])
    run_id = app_services.runs.create(
        product_id,
        app_services.products.snapshot(product_id),
        "",
    )
    with app_services.db.transaction() as connection:
        connection.execute("UPDATE runs SET status='failed' WHERE id=?", (run_id,))

    response = client.post(f"/runs/{run_id}/cancel")

    assert response.status_code == 409
