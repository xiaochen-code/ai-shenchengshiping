import re

import pytest
from fastapi.testclient import TestClient

from video_director.web import create_app


def quick_batch_counts(services) -> tuple[int, int]:
    with services.db.connect() as connection:
        batches = connection.execute(
            "SELECT COUNT(*) FROM batches WHERE import_type='product_selection'"
        ).fetchone()[0]
        runs = connection.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
    return int(batches), int(runs)


def test_file_batch_page_is_preserved_as_advanced_import(local_system):
    client = TestClient(create_app(local_system.services))

    page = client.get("/batches/new")
    products = client.get("/products?workspace=1")

    assert page.status_code == 200
    assert "高级文件导入" in page.text
    assert "CSV" in page.text and "XLSX" in page.text and "DOCX" in page.text
    assert "外部准备的视频需求简报" in page.text
    assert "SKU 匹配与人工审核" in page.text
    assert "/batches/new" in products.text
    assert "高级文件导入" in products.text


def test_quick_confirm_get_redirects_and_post_renders_one_page(local_system):
    product_id = local_system.create_confirmed_product()
    services = local_system.services
    client = TestClient(create_app(services))

    redirected = client.get("/batches/quick/confirm", follow_redirects=False)
    page = client.post("/batches/quick/confirm", data={"product_ids": product_id})

    assert redirected.status_code == 303
    assert redirected.headers["location"] == "/products?workspace=1&select=1"
    assert page.status_code == 200
    assert "统一创意偏好" in page.text
    assert "单独创意偏好" in page.text
    assert "每个产品生成数量" in page.text
    assert "人物偏好" not in page.text
    assert 'name="global_character_prompt"' not in page.text
    assert "固定场景" not in page.text
    assert 'name="global_fixed_scene_prompt"' not in page.text
    assert f'name="variant_count__{product_id}"' in page.text
    assert f'name="character_prompt__{product_id}"' not in page.text
    assert f'name="fixed_scene_prompt__{product_id}"' not in page.text
    assert "已选产品 1 个" in page.text
    assert "将生成 1 条视频" in page.text
    assert "预算上限" in page.text
    assert "确认并开始生成 1 条" in page.text
    assert f'name="creative_request__{product_id}"' in page.text
    assert page.text.count('<form action="/batches/quick/start"') == 1
    assert page.text.count('type="submit"') == 1
    start_key = re.search(r'name="start_key" value="([^"]+)"', page.text)
    assert start_key is not None
    assert len(start_key.group(1)) >= 32
    assert "¥20.00" in page.text
    assert 'data-cost-per-item="20.0"' in page.text
    assert services.runs.list_recent() == []


@pytest.mark.parametrize("path", ["/batches/quick/confirm", "/batches/quick/start"])
def test_quick_posts_reject_empty_selection_without_creating_work(local_system, path):
    services = local_system.services
    client = TestClient(create_app(services))

    response = client.post(path, data={})

    assert response.status_code == 422
    assert "请至少选择一个可生成产品" in response.text
    assert '/products?workspace=1&select=1' in response.text
    assert quick_batch_counts(services) == (0, 0)


def test_quick_confirm_lists_every_invalid_product_issue(local_system):
    services = local_system.services
    client = TestClient(create_app(services))

    response = client.post(
        "/batches/quick/confirm",
        data={"product_ids": ["missing-one", "missing-two"]},
    )

    assert response.status_code == 422
    assert "missing-one" in response.text
    assert "missing-two" in response.text
    assert response.text.count("产品不存在") == 2
    assert quick_batch_counts(services) == (0, 0)


def test_quick_start_uses_only_exact_selected_override_keys(local_system, monkeypatch):
    product_id = local_system.create_confirmed_product()
    services = local_system.services
    client = TestClient(create_app(services))
    estimate = services.settings.estimated_run_cost_cny
    original_start = services.quick_batch.start
    captured_overrides = None

    def capture_start(*args, **kwargs):
        nonlocal captured_overrides
        captured_overrides = args[2]
        return original_start(*args, **kwargs)

    monkeypatch.setattr(services.quick_batch, "start", capture_start)

    response = client.post(
        "/batches/quick/start",
        data={
            "product_ids": product_id,
            "start_key": "exact-override-key",
            "global_creative_request": "统一偏好",
            f"creative_request__{product_id}": "专属偏好",
            f"creative_request__{product_id}__shadow": "错误覆盖",
            "creative_request__not-selected": "未知产品覆盖",
            "budget_limit": str(estimate),
            "concurrency_limit": "1",
        },
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"].endswith("/results")
    assert captured_overrides == {product_id: "专属偏好"}
    run = services.runs.list_recent()[0]
    assert str(run["creative_request"]) == "专属偏好"
    assert run["status"] == "queued"


def test_quick_start_ignores_removed_character_and_scene_controls(
    local_system, monkeypatch
):
    product_id = local_system.create_confirmed_product()
    services = local_system.services
    client = TestClient(create_app(services))
    estimate = services.settings.estimated_run_cost_cny
    original_start = services.quick_batch.start
    captured_kwargs = None

    def capture_start(*args, **kwargs):
        nonlocal captured_kwargs
        captured_kwargs = kwargs
        return original_start(*args, **kwargs)

    monkeypatch.setattr(services.quick_batch, "start", capture_start)

    response = client.post(
        "/batches/quick/start",
        data={
            "product_ids": product_id,
            "start_key": "new-controls",
            "global_creative_request": "统一偏好",
            "default_variant_count": "2",
            f"variant_count__{product_id}": "3",
            f"variant_count__{product_id}__shadow": "9",
            "variant_count__not-selected": "8",
            "global_character_prompt": "统一人物",
            f"character_prompt__{product_id}": "单品人物",
            f"character_prompt__{product_id}__shadow": "错误人物",
            "character_prompt__not-selected": "未选人物",
            "global_fixed_scene_prompt": "统一场景",
            f"fixed_scene_prompt__{product_id}": "单品场景",
            f"fixed_scene_prompt__{product_id}__shadow": "错误场景",
            "fixed_scene_prompt__not-selected": "未选场景",
            "budget_limit": str(3 * estimate),
            "concurrency_limit": "1",
        },
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert captured_kwargs == {
        "default_variant_count": 2,
        "per_product_variant_counts": {product_id: 3},
        "start_key": "new-controls",
    }
    items = services.batches.list_items(response.headers["location"].split("/")[-2])
    assert len(items) == 3
    detail = client.get(f"/runs/{items[0]['run_id']}")
    assert detail.status_code == 200
    assert "本次生成要求" in detail.text
    assert "统一偏好" in detail.text
    assert "人物偏好" not in detail.text
    assert "固定场景" not in detail.text
    assert "单品人物" not in detail.text
    assert "单品场景" not in detail.text


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("default_variant_count", "0", "每个产品生成数量"),
        ("default_variant_count", "abc", "每个产品生成数量必须是整数"),
        ("override", "11", "单个产品生成数量"),
        ("override", "1.5", "单个产品生成数量必须是整数"),
    ],
)
def test_quick_start_rejects_invalid_variant_controls_without_writes(
    local_system, field, value, message
):
    product_id = local_system.create_confirmed_product()
    services = local_system.services
    client = TestClient(create_app(services))
    form = {
        "product_ids": product_id,
        "start_key": "invalid-variant-controls",
        "default_variant_count": "1",
        "budget_limit": str(services.settings.estimated_run_cost_cny),
        "concurrency_limit": "1",
    }
    form[
        f"variant_count__{product_id}" if field == "override" else field
    ] = value

    response = client.post("/batches/quick/start", data=form)

    assert response.status_code == 422
    assert message in response.text
    assert quick_batch_counts(services) == (0, 0)


def test_quick_start_duplicate_submit_redirects_to_original_batch(local_system):
    product_id = local_system.create_confirmed_product()
    services = local_system.services
    client = TestClient(create_app(services))
    confirmation = client.post(
        "/batches/quick/confirm", data={"product_ids": product_id}
    )
    start_key = re.search(
        r'name="start_key" value="([^"]+)"', confirmation.text
    )
    assert start_key is not None
    form = {
        "start_key": start_key.group(1),
        "product_ids": product_id,
        "global_creative_request": "统一偏好",
        "budget_limit": str(services.settings.estimated_run_cost_cny),
        "concurrency_limit": "1",
    }

    first = client.post("/batches/quick/start", data=form, follow_redirects=False)
    duplicate = client.post(
        "/batches/quick/start", data=form, follow_redirects=False
    )

    assert first.status_code == 303
    assert duplicate.status_code == 303
    assert duplicate.headers["location"] == first.headers["location"]
    with services.db.connect() as connection:
        counts = tuple(
            int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            for table in ("batches", "batch_items", "runs", "stages")
        )
    assert counts == (1, 1, 1, 10)


@pytest.mark.parametrize("submitted_key", ["", "x" * 129])
def test_invalid_quick_start_key_is_replaced_on_retry_page(
    local_system,
    submitted_key,
):
    product_id = local_system.create_confirmed_product()
    services = local_system.services
    client = TestClient(create_app(services))
    form = {
        "start_key": submitted_key,
        "product_ids": product_id,
        "global_creative_request": "统一偏好",
        "budget_limit": str(services.settings.estimated_run_cost_cny),
        "concurrency_limit": "1",
    }

    rejected = client.post("/batches/quick/start", data=form)

    assert rejected.status_code == 422
    replacement = re.search(
        r'name="start_key" value="([^"]+)"', rejected.text
    )
    assert replacement is not None
    assert len(replacement.group(1)) >= 32
    assert replacement.group(1) != submitted_key

    form["start_key"] = replacement.group(1)
    retried = client.post(
        "/batches/quick/start",
        data=form,
        follow_redirects=False,
    )
    assert retried.status_code == 303


def test_conflicting_quick_start_key_is_replaced_on_retry_page(local_system):
    product_id = local_system.create_confirmed_product()
    services = local_system.services
    client = TestClient(create_app(services))
    start_key = "conflicting-request-key"
    form = {
        "start_key": start_key,
        "product_ids": product_id,
        "global_creative_request": "原始偏好",
        "budget_limit": str(services.settings.estimated_run_cost_cny),
        "concurrency_limit": "1",
    }
    created = client.post(
        "/batches/quick/start",
        data=form,
        follow_redirects=False,
    )
    assert created.status_code == 303

    form["global_creative_request"] = "修改后的偏好"
    rejected = client.post("/batches/quick/start", data=form)

    assert rejected.status_code == 422
    replacement = re.search(
        r'name="start_key" value="([^"]+)"', rejected.text
    )
    assert replacement is not None
    assert replacement.group(1) != start_key

    form["start_key"] = replacement.group(1)
    retried = client.post(
        "/batches/quick/start",
        data=form,
        follow_redirects=False,
    )
    assert retried.status_code == 303
    assert quick_batch_counts(services) == (2, 2)


def test_waiting_quick_run_is_rendered_as_pending_active_work(local_system):
    product_id = local_system.create_confirmed_product()
    services = local_system.services
    batch_id = services.quick_batch.start(
        [product_id],
        "",
        {},
        services.settings.estimated_run_cost_cny,
        1,
        start_key="waiting-ui",
    )
    run_id = str(services.batches.list_items(batch_id)[0]["run_id"])
    client = TestClient(create_app(services))

    runs_page = client.get("/runs")
    detail_page = client.get(f"/runs/{run_id}")

    assert "等待调度" in runs_page.text
    assert re.search(r"<strong>0</strong><span>正在生成</span>", runs_page.text)
    assert "等待调度" in detail_page.text
    assert '<meta http-equiv="refresh" content="3">' in detail_page.text


@pytest.mark.parametrize(
    ("budget_delta", "concurrency"),
    [
        (-0.01, 1),
        (0, 0),
        (0, "above_global"),
    ],
)
def test_quick_start_rechecks_budget_and_concurrency_without_partial_writes(
    local_system, budget_delta, concurrency
):
    product_id = local_system.create_confirmed_product()
    services = local_system.services
    client = TestClient(create_app(services))
    estimate = services.settings.estimated_run_cost_cny
    submitted_concurrency = (
        services.settings.global_batch_concurrency + 1
        if concurrency == "above_global"
        else concurrency
    )

    response = client.post(
        "/batches/quick/start",
        data={
            "product_ids": product_id,
            "start_key": "invalid-budget-or-concurrency",
            "global_creative_request": "统一偏好",
            "budget_limit": str(estimate + budget_delta),
            "concurrency_limit": str(submitted_concurrency),
        },
    )

    assert response.status_code == 422
    assert "统一创意偏好" in response.text
    assert "预算上限低于当前预估" in response.text or "并发必须为" in response.text
    retained_key = re.search(
        r'name="start_key" value="([^"]+)"', response.text
    )
    assert retained_key is not None
    assert retained_key.group(1) == "invalid-budget-or-concurrency"
    assert quick_batch_counts(services) == (0, 0)


def test_quick_start_revalidates_product_state_before_writing(local_system):
    product_id = local_system.create_confirmed_product()
    services = local_system.services
    client = TestClient(create_app(services))
    estimate = services.settings.estimated_run_cost_cny
    confirmed = client.post(
        "/batches/quick/confirm", data={"product_ids": product_id}
    )
    services.products.remove(product_id)

    response = client.post(
        "/batches/quick/start",
        data={
            "product_ids": product_id,
            "start_key": "stale-product",
            "global_creative_request": "",
            "budget_limit": str(estimate),
            "concurrency_limit": "1",
        },
    )

    assert confirmed.status_code == 200
    assert response.status_code == 422
    assert "产品不存在" in response.text or "已归档" in response.text
    assert quick_batch_counts(services) == (0, 0)


def test_quick_confirmation_styles_include_desktop_and_mobile_layout(local_system):
    css = TestClient(create_app(local_system.services)).get("/static/app.css").text

    assert ".quick-confirm-layout" in css
    assert "position: sticky" in css
    assert "@media (max-width: 900px)" in css
