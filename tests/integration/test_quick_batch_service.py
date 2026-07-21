import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from video_director.batches import NormalizedBrief
from video_director.catalog import ProductDimensions
from video_director.models import ProductAnalysis
from video_director.quick_batch import QuickBatchService


def quick_service(local_system) -> QuickBatchService:
    services = local_system.services
    return QuickBatchService(
        services.db,
        services.settings,
        services.products,
        services.runs,
    )


def create_confirmed_product(
    local_system,
    *,
    sku: str | None,
    name: str,
) -> str:
    services = local_system.services
    with services.db.connect() as connection:
        source = connection.execute(
            """SELECT analysis_json FROM products
               WHERE analysis_status='confirmed' ORDER BY rowid LIMIT 1"""
        ).fetchone()
    assert source is not None
    analysis = ProductAnalysis.model_validate_json(str(source["analysis_json"]))
    product_id = services.products.create(name, "", sku=sku, family_name=name)
    services.products.add_image(
        product_id,
        Path("products") / product_id / "0.png",
        "image/png",
        64,
        64,
        1,
        f"sha-{product_id}",
        0,
    )
    services.products.set_dimensions(
        product_id,
        ProductDimensions(length=25, width=8, height=10, unit="cm"),
    )
    services.products.save_analysis(product_id, analysis)
    services.products.confirm(product_id)
    return product_id


def test_start_creates_bound_runs_with_resolved_preferences(local_system):
    first = local_system.create_confirmed_product()
    second = create_confirmed_product(local_system, sku="TEST-CUP-2", name="Cup 2")
    service = quick_service(local_system)
    total = round(2 * local_system.services.settings.estimated_run_cost_cny, 2)

    batch_id = service.start(
        [first, second],
        " 统一偏好 ",
        {first: " 第一条专属偏好 ", second: "   "},
        total,
        2,
        start_key="resolved-preferences",
    )

    batch = local_system.services.batches.get(batch_id)
    items = local_system.services.batches.list_items(batch_id)
    assert batch["import_type"] == "product_selection"
    assert batch["status"] == "running"
    assert batch["estimated_total_cost"] == total
    assert batch["budget_limit"] == total
    assert batch["concurrency_limit"] == 2
    assert [item["match_status"] for item in items] == [
        "matched_manual",
        "matched_manual",
    ]
    requests = [
        NormalizedBrief.model_validate_json(
            str(item["normalized_json"])
        ).creative_request
        for item in items
    ]
    assert requests[0].startswith("第一条专属偏好\n")
    assert requests[1].startswith("统一偏好\n")
    assert all("变体 1/1" in request for request in requests)
    assert all(item["selected"] == 1 and item["run_id"] for item in items)
    assert [
        str(local_system.services.runs.get(str(item["run_id"]))["creative_request"])
        for item in items
    ] == requests
    runs = [
        local_system.services.runs.get(str(item["run_id"])) for item in items
    ]
    assert [run["product_id"] for run in runs] == [first, second]
    assert [run["status"] for run in runs] == ["waiting", "waiting"]
    assert local_system.services.runs.claim_next("worker-before-tick", 60) is None
    assert [
        json.loads(str(run["product_snapshot_json"]))["id"] for run in runs
    ] == [first, second]
    assert all(
        len(local_system.services.runs.list_stages(str(item["run_id"]))) == 10
        for item in items
    )


def test_start_expands_product_quantities_into_independent_runs(local_system):
    product_id = local_system.create_confirmed_product()
    service = quick_service(local_system)
    estimate = local_system.services.settings.estimated_run_cost_cny

    batch_id = service.start(
        [product_id],
        "",
        {},
        3 * estimate,
        2,
        default_variant_count=3,
        per_product_variant_counts={},
        global_character_prompt=" 穆斯林卡通女性 ",
        global_fixed_scene_prompt=" 明亮客厅 ",
        per_product_character_prompts={},
        per_product_fixed_scene_prompts={},
        start_key="three-variants",
    )

    batch = local_system.services.batches.get(batch_id)
    items = local_system.services.batches.list_items(batch_id)
    assert batch["estimated_total_cost"] == round(3 * estimate, 2)
    assert len(items) == 3
    briefs = [
        NormalizedBrief.model_validate_json(str(item["normalized_json"]))
        for item in items
    ]
    assert [brief.raw_fields["variant_index"] for brief in briefs] == [1, 2, 3]
    assert all(brief.raw_fields["variant_count"] == 3 for brief in briefs)
    assert [brief.specifications for brief in briefs] == [
        {"variant_index": "1", "variant_count": "3"},
        {"variant_index": "2", "variant_count": "3"},
        {"variant_index": "3", "variant_count": "3"},
    ]
    assert [brief.source_locator.rsplit(" · ", 1)[1] for brief in briefs] == [
        "变体 1/3",
        "变体 2/3",
        "变体 3/3",
    ]
    assert all("保持主要环境" in brief.creative_request for brief in briefs)
    assert all("子区域、构图、动作和机位" in brief.creative_request for brief in briefs)
    runs = [local_system.services.runs.get(str(item["run_id"])) for item in items]
    assert len({str(item["run_id"]) for item in items}) == 3
    assert [run["status"] for run in runs] == ["waiting", "waiting", "waiting"]
    assert [run["character_prompt"] for run in runs] == ["穆斯林卡通女性"] * 3
    assert [run["fixed_scene_prompt"] for run in runs] == ["明亮客厅"] * 3


def test_start_uses_per_product_variant_and_prompt_overrides(local_system):
    first = local_system.create_confirmed_product()
    second = create_confirmed_product(local_system, sku="SECOND", name="Second")
    service = quick_service(local_system)
    estimate = service.settings.estimated_run_cost_cny

    batch_id = service.start(
        [first, second],
        "统一偏好",
        {},
        3 * estimate,
        1,
        default_variant_count=1,
        per_product_variant_counts={second: 2},
        global_character_prompt="统一人物",
        global_fixed_scene_prompt="统一场景",
        per_product_character_prompts={second: " 单品人物 "},
        per_product_fixed_scene_prompts={second: " 单品场景 "},
        start_key="product-overrides",
    )

    items = local_system.services.batches.list_items(batch_id)
    runs = [local_system.services.runs.get(str(item["run_id"])) for item in items]
    assert [item["product_id"] for item in items] == [first, second, second]
    assert [run["character_prompt"] for run in runs] == [
        "统一人物",
        "单品人物",
        "单品人物",
    ]
    assert [run["fixed_scene_prompt"] for run in runs] == [
        "统一场景",
        "单品场景",
        "单品场景",
    ]


def test_start_recalculates_budget_and_checks_concurrency(local_system):
    product_id = local_system.create_confirmed_product()
    service = quick_service(local_system)
    estimate = local_system.services.settings.estimated_run_cost_cny

    with pytest.raises(ValueError, match="低于当前预估"):
        service.start(
            [product_id], "", {}, estimate - 0.01, 1, start_key="low-budget"
        )
    with pytest.raises(ValueError, match="并发"):
        service.start([product_id], "", {}, estimate, 0, start_key="zero-slots")
    with pytest.raises(ValueError, match="并发"):
        service.start(
            [product_id],
            "",
            {},
            estimate,
            local_system.services.settings.global_batch_concurrency + 1,
            start_key="too-many-slots",
        )
    with pytest.raises(ValueError, match="并发"):
        service.start(  # type: ignore[arg-type]
            [product_id], "", {}, estimate, 1.5, start_key="float-slots"
        )
    with pytest.raises(ValueError, match="并发"):
        service.start([product_id], "", {}, estimate, True, start_key="bool-slots")


def test_start_rejects_unsupported_budget_profile_without_writes(local_system):
    product_id = local_system.create_confirmed_product()
    service = quick_service(local_system)
    service.settings = service.settings.model_copy(
        update={"openai_reasoning_effort": "high"}
    )
    with local_system.services.db.connect() as connection:
        before = tuple(
            int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            for table in ("batches", "batch_items", "runs", "stages")
        )

    with pytest.raises(ValueError, match="不满足 5 元预算策略"):
        service.start(
            [product_id],
            "",
            {},
            local_system.services.settings.estimated_run_cost_cny,
            1,
            start_key="unsupported-profile",
        )

    with local_system.services.db.connect() as connection:
        after = tuple(
            int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            for table in ("batches", "batch_items", "runs", "stages")
        )
    assert after == before


def test_start_same_key_and_request_returns_original_batch(local_system):
    product_id = local_system.create_confirmed_product()
    service = quick_service(local_system)
    estimate = local_system.services.settings.estimated_run_cost_cny

    first = service.start(
        [product_id],
        "  统一偏好  ",
        {product_id: "  专属偏好  "},
        estimate,
        1,
        start_key="one-time-start-key",
    )
    duplicate = service.start(
        [product_id, product_id],
        "统一偏好",
        {product_id: "专属偏好"},
        estimate,
        1,
        start_key="one-time-start-key",
    )

    assert duplicate == first
    with local_system.services.db.connect() as connection:
        counts = tuple(
            int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            for table in ("batches", "batch_items", "runs", "stages")
        )
        stored = connection.execute(
            """SELECT quick_start_key,quick_request_sha256 FROM batches
               WHERE id=?""",
            (first,),
        ).fetchone()
    assert counts == (1, 1, 1, 10)
    assert tuple(stored)[0] == "one-time-start-key"
    assert len(str(tuple(stored)[1])) == 64


def test_start_same_key_with_changed_request_is_rejected_without_writes(
    local_system,
):
    product_id = local_system.create_confirmed_product()
    service = quick_service(local_system)
    estimate = local_system.services.settings.estimated_run_cost_cny
    service.start(
        [product_id],
        "原始偏好",
        {},
        estimate,
        1,
        start_key="reused-start-key",
    )
    with local_system.services.db.connect() as connection:
        before = tuple(
            int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            for table in ("batches", "batch_items", "runs", "stages")
        )

    with pytest.raises(ValueError, match="已用于不同请求"):
        service.start(
            [product_id],
            "被修改的偏好",
            {},
            estimate,
            1,
            start_key="reused-start-key",
        )

    with local_system.services.db.connect() as connection:
        after = tuple(
            int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            for table in ("batches", "batch_items", "runs", "stages")
        )
    assert after == before


@pytest.mark.parametrize(
    "changed",
    [
        {"default_variant_count": 2},
        {"global_character_prompt": "修改后人物"},
        {"global_fixed_scene_prompt": "修改后场景"},
        {"per_product_variant_count": 2},
        {"per_product_character_prompt": "单品人物"},
        {"per_product_fixed_scene_prompt": "单品场景"},
    ],
)
def test_start_same_key_with_changed_variant_control_is_rejected_without_writes(
    local_system, changed
):
    product_id = local_system.create_confirmed_product()
    service = quick_service(local_system)
    estimate = service.settings.estimated_run_cost_cny
    common = {
        "default_variant_count": 1,
        "per_product_variant_counts": {},
        "global_character_prompt": "原始人物",
        "global_fixed_scene_prompt": "原始场景",
        "per_product_character_prompts": {},
        "per_product_fixed_scene_prompts": {},
    }
    budget = (
        2 * estimate if changed == {"default_variant_count": 2} else estimate
    )
    service.start(
        [product_id],
        "",
        {},
        budget,
        1,
        **common,
        start_key="variant-controls-key",
    )
    with local_system.services.db.connect() as connection:
        before = tuple(
            int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            for table in ("batches", "batch_items", "runs", "stages")
        )

    retried = dict(common)
    if "per_product_variant_count" in changed:
        retried["per_product_variant_counts"] = {
            product_id: changed["per_product_variant_count"]
        }
    elif "per_product_character_prompt" in changed:
        retried["per_product_character_prompts"] = {
            product_id: changed["per_product_character_prompt"]
        }
    elif "per_product_fixed_scene_prompt" in changed:
        retried["per_product_fixed_scene_prompts"] = {
            product_id: changed["per_product_fixed_scene_prompt"]
        }
    else:
        retried.update(changed)

    with pytest.raises(ValueError, match="已用于不同请求"):
        service.start(
            [product_id],
            "",
            {},
            budget,
            1,
            **retried,
            start_key="variant-controls-key",
        )

    with local_system.services.db.connect() as connection:
        after = tuple(
            int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            for table in ("batches", "batch_items", "runs", "stages")
        )
    assert after == before


def test_start_duplicate_returns_original_after_runtime_limits_change(local_system):
    first_product = local_system.create_confirmed_product()
    second_product = create_confirmed_product(
        local_system,
        sku="SECOND-PRODUCT",
        name="Second Product",
    )
    service = quick_service(local_system)
    total = round(2 * service.settings.estimated_run_cost_cny, 2)
    batch_id = service.start(
        [first_product, second_product],
        "统一偏好",
        {},
        total,
        2,
        start_key="limits-changed-after-start",
    )
    service.settings = service.settings.model_copy(
        update={"batch_max_items": 1, "global_batch_concurrency": 1}
    )

    duplicate = service.start(
        [first_product, second_product],
        "统一偏好",
        {},
        total,
        2,
        start_key="limits-changed-after-start",
    )

    assert duplicate == batch_id


def test_start_accepts_same_named_products_without_skus(local_system):
    local_system.create_confirmed_product()
    first = create_confirmed_product(local_system, sku=None, name="Unlabeled Cup")
    second = create_confirmed_product(local_system, sku=None, name="Unlabeled Cup")
    service = quick_service(local_system)
    total = round(2 * local_system.services.settings.estimated_run_cost_cny, 2)

    batch_id = service.start(
        [first, second],
        "same request",
        {},
        total,
        1,
        start_key="same-name-no-sku",
    )

    items = local_system.services.batches.list_items(batch_id)
    assert [item["product_id"] for item in items] == [first, second]


def test_start_rolls_back_batch_items_runs_and_stages_on_binding_failure(
    local_system, monkeypatch
):
    product_id = local_system.create_confirmed_product()
    service = quick_service(local_system)
    original_create = service.runs.create_in_transaction

    def create_then_fail(*args, **kwargs):
        original_create(*args, **kwargs)
        raise RuntimeError("boom")

    monkeypatch.setattr(
        service.runs,
        "create_in_transaction",
        Mock(side_effect=create_then_fail),
    )

    with pytest.raises(RuntimeError, match="boom"):
        service.start(
            [product_id],
            "",
            {},
            local_system.services.settings.estimated_run_cost_cny,
            1,
            start_key="rollback-binding",
        )

    with local_system.services.db.connect() as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM batches WHERE import_type='product_selection'"
        ).fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM batch_items").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM stages").fetchone()[0] == 0
