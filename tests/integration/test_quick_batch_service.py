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
    assert [
        NormalizedBrief.model_validate_json(
            str(item["normalized_json"])
        ).creative_request
        for item in items
    ] == ["第一条专属偏好", "统一偏好"]
    assert all(item["selected"] == 1 and item["run_id"] for item in items)
    assert [
        local_system.services.runs.get(str(item["run_id"]))["creative_request"]
        for item in items
    ] == ["第一条专属偏好", "统一偏好"]
    runs = [
        local_system.services.runs.get(str(item["run_id"])) for item in items
    ]
    assert [run["product_id"] for run in runs] == [first, second]
    assert [
        json.loads(str(run["product_snapshot_json"]))["id"] for run in runs
    ] == [first, second]
    assert all(
        len(local_system.services.runs.list_stages(str(item["run_id"]))) == 10
        for item in items
    )


def test_start_recalculates_budget_and_checks_concurrency(local_system):
    product_id = local_system.create_confirmed_product()
    service = quick_service(local_system)
    estimate = local_system.services.settings.estimated_run_cost_cny

    with pytest.raises(ValueError, match="低于当前预估"):
        service.start([product_id], "", {}, estimate - 0.01, 1)
    with pytest.raises(ValueError, match="并发"):
        service.start([product_id], "", {}, estimate, 0)
    with pytest.raises(ValueError, match="并发"):
        service.start(
            [product_id],
            "",
            {},
            estimate,
            local_system.services.settings.global_batch_concurrency + 1,
        )
    with pytest.raises(ValueError, match="并发"):
        service.start([product_id], "", {}, estimate, 1.5)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="并发"):
        service.start([product_id], "", {}, estimate, True)


def test_start_accepts_same_named_products_without_skus(local_system):
    local_system.create_confirmed_product()
    first = create_confirmed_product(local_system, sku=None, name="Unlabeled Cup")
    second = create_confirmed_product(local_system, sku=None, name="Unlabeled Cup")
    service = quick_service(local_system)
    total = round(2 * local_system.services.settings.estimated_run_cost_cny, 2)

    batch_id = service.start([first, second], "same request", {}, total, 1)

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
        )

    with local_system.services.db.connect() as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM batches WHERE import_type='product_selection'"
        ).fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM batch_items").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM stages").fetchone()[0] == 0
