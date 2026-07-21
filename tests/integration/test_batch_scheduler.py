from concurrent.futures import ThreadPoolExecutor
import json

from video_director.batch_budget import BatchBudgetService
from video_director.batch_scheduler import BatchScheduler
from video_director.batches import MatchDecision, NormalizedBrief


def prepare_batch(local_system, item_count: int) -> str:
    services = local_system.services
    product_id = local_system.create_confirmed_product()
    batch_id = services.batches.create("brief.csv", "hash", "csv")
    item_ids = []
    for index in range(item_count):
        item_id = services.batches.add_item(
            batch_id,
            NormalizedBrief(
                source_locator=f"row:{index + 2}",
                source_excerpt=f"brief {index}",
                raw_fields={},
                creative_request=f"creative {index}",
            ),
        )
        services.batches.save_match(
            item_id,
            MatchDecision(
                status="matched_auto",
                product_id=product_id,
                score=1,
                reason="exact",
                candidates=[],
            ),
        )
        item_ids.append(item_id)
    services.batches.recompute_counts(batch_id)
    budget = BatchBudgetService(services.db, services.batches, services.settings)
    preview = budget.preview(batch_id, item_ids)
    budget.confirm(batch_id, item_ids, preview.estimated_total_cost)
    services.batches.set_batch_state(batch_id, "running")
    return batch_id


def bound_items(local_system, batch_id: str) -> list[dict[str, object]]:
    return [
        item
        for item in local_system.services.batches.list_items(batch_id)
        if item["run_id"] is not None
    ]


def test_scheduler_honors_default_global_and_batch_limit(local_system) -> None:
    batch_id = prepare_batch(local_system, 5)
    services = local_system.services
    scheduler = BatchScheduler(
        services.db,
        services.products,
        services.runs,
        services.settings.global_batch_concurrency,
    )

    assert len(scheduler.tick()) == 2
    items = bound_items(local_system, batch_id)
    assert len(items) == 2
    run = services.runs.get(str(items[0]["run_id"]))
    assert json.loads(str(run["product_snapshot_json"]))["sku"] == "TEST-CUP"
    assert str(run["creative_request"]).startswith("creative ")
    assert scheduler.tick() == []

    first_run = str(bound_items(local_system, batch_id)[0]["run_id"])
    with services.db.transaction() as connection:
        connection.execute(
            "UPDATE runs SET status='completed',completed_at='now' WHERE id=?",
            (first_run,),
        )
    assert len(scheduler.tick()) == 1
    assert len(bound_items(local_system, batch_id)) == 3


def test_two_schedulers_racing_do_not_overfill_or_duplicate(local_system) -> None:
    batch_id = prepare_batch(local_system, 8)
    services = local_system.services

    def tick() -> list[str]:
        return BatchScheduler(
            services.db,
            services.products,
            services.runs,
            services.settings.global_batch_concurrency,
        ).tick()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: tick(), range(2)))

    created = [run_id for result in results for run_id in result]
    items = bound_items(local_system, batch_id)
    assert len(created) == 2
    assert len(items) == 2
    assert len({item["run_id"] for item in items}) == 2


def test_paused_batch_does_not_create_runs(local_system) -> None:
    batch_id = prepare_batch(local_system, 3)
    services = local_system.services
    services.batches.set_batch_state(batch_id, "paused")
    scheduler = BatchScheduler(
        services.db,
        services.products,
        services.runs,
        services.settings.global_batch_concurrency,
    )

    assert scheduler.tick() == []
    assert bound_items(local_system, batch_id) == []


def test_scheduler_restart_respects_existing_bindings(local_system) -> None:
    batch_id = prepare_batch(local_system, 4)
    services = local_system.services
    first = BatchScheduler(services.db, services.products, services.runs, 2)
    assert len(first.tick()) == 2

    restarted = BatchScheduler(services.db, services.products, services.runs, 2)
    assert restarted.tick() == []
    assert len(bound_items(local_system, batch_id)) == 2


def test_scheduler_creates_run_for_unbound_manual_match(local_system) -> None:
    services = local_system.services
    product_id = local_system.create_confirmed_product()
    with services.db.transaction() as connection:
        connection.execute(
            "UPDATE products SET sku=NULL,sku_normalized=NULL WHERE id=?",
            (product_id,),
        )
    batch_id = services.batches.create("manual repair", "hash", "product_selection")
    item_id = services.batches.add_item(
        batch_id,
        NormalizedBrief(
            source_locator="Cup",
            source_excerpt="Cup",
            raw_fields={},
            creative_request="manual creative",
        ),
    )
    with services.db.transaction() as connection:
        connection.execute(
            """UPDATE batch_items SET match_status='matched_manual',product_id=?,
               selected=1 WHERE id=?""",
            (product_id, item_id),
        )
        connection.execute(
            """UPDATE batches SET status='running',concurrency_limit=1,
               started_at='now' WHERE id=?""",
            (batch_id,),
        )

    created = services.batch_scheduler.tick()

    assert len(created) == 1
    item = services.batches.get_item(item_id)
    assert item["run_id"] == created[0]
    assert services.runs.get(created[0])["creative_request"] == "manual creative"
