from concurrent.futures import ThreadPoolExecutor
import json

import pytest

from video_director.batch_budget import BatchBudgetService
from video_director.batch_scheduler import BatchScheduler
from video_director.batches import MatchDecision, NormalizedBrief


def prepare_batch(
    local_system,
    item_count: int,
    *,
    product_id: str | None = None,
) -> str:
    services = local_system.services
    product_id = product_id or local_system.create_confirmed_product()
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


def prepare_waiting_quick_batch(
    local_system,
    item_count: int,
    concurrency_limit: int,
    *,
    product_id: str | None = None,
) -> tuple[str, list[str]]:
    services = local_system.services
    product_id = product_id or local_system.create_confirmed_product()
    estimate = services.settings.estimated_run_cost_cny
    with services.db.transaction() as connection:
        batch_id = services.batches.create_quick_in_transaction(
            connection,
            "waiting quick batch",
            estimate,
            round(item_count * estimate, 2),
            round(item_count * estimate, 2),
            concurrency_limit,
            "scheduler-test-key",
            "scheduler-test-request-hash",
        )
        run_ids = []
        for index in range(item_count):
            brief = NormalizedBrief(
                source_locator=f"quick:{index + 1}",
                source_excerpt=f"quick brief {index + 1}",
                raw_fields={"index": index},
                creative_request=f"quick creative {index + 1}",
            )
            item_id = services.batches.add_quick_item_in_transaction(
                connection,
                batch_id,
                product_id,
                brief,
            )
            run_id = services.runs.create_in_transaction(
                connection,
                product_id,
                services.products.snapshot_in_transaction(connection, product_id),
                brief.creative_request,
                initial_status="waiting",
            )
            services.batches.bind_quick_run_in_transaction(
                connection,
                item_id,
                run_id,
            )
            run_ids.append(run_id)
    return batch_id, run_ids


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


def test_scheduler_does_not_recover_archived_direct_match(local_system) -> None:
    services = local_system.services
    product_id = local_system.create_confirmed_product()
    batch_id = services.batches.create(
        "archived manual repair",
        "archived-manual-hash",
        "product_selection",
    )
    item_id = services.batches.add_item(
        batch_id,
        NormalizedBrief(
            source_locator="Archived Cup",
            source_excerpt="Archived Cup",
            raw_fields={},
            creative_request="must not run",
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
    with services.db.transaction() as connection:
        connection.execute(
            "UPDATE products SET archived_at='now' WHERE id=?", (product_id,)
        )

    assert services.batch_scheduler.tick() == []
    assert services.batches.get_item(item_id)["run_id"] is None


def test_scheduler_requires_sku_for_manual_match_in_file_batch(local_system) -> None:
    services = local_system.services
    product_id = local_system.create_confirmed_product()
    with services.db.transaction() as connection:
        connection.execute(
            "UPDATE products SET sku=NULL,sku_normalized=NULL WHERE id=?",
            (product_id,),
        )
    batch_id = services.batches.create(
        "file manual repair",
        "file-manual-hash",
        "csv",
    )
    item_id = services.batches.add_item(
        batch_id,
        NormalizedBrief(
            source_locator="row:2",
            source_excerpt="manual file match",
            raw_fields={},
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

    assert services.batch_scheduler.tick() == []
    assert services.batches.get_item(item_id)["run_id"] is None


@pytest.mark.parametrize(
    ("global_limit", "batch_limit", "expected_active"),
    [(1, 3, 1), (3, 1, 1)],
)
def test_scheduler_activates_waiting_runs_within_global_and_batch_limits(
    local_system,
    global_limit,
    batch_limit,
    expected_active,
) -> None:
    _, run_ids = prepare_waiting_quick_batch(local_system, 3, batch_limit)
    services = local_system.services
    scheduler = BatchScheduler(
        services.db,
        services.products,
        services.runs,
        global_limit,
    )

    activated = scheduler.tick()

    statuses = [services.runs.get(run_id)["status"] for run_id in run_ids]
    assert len(activated) == expected_active
    assert statuses.count("queued") == expected_active
    assert statuses.count("waiting") == 3 - expected_active


def test_three_consecutive_failures_auto_pause_without_double_count(local_system) -> None:
    batch_id, run_ids = prepare_waiting_quick_batch(local_system, 5, 1)
    services = local_system.services

    for expected, run_id in enumerate(run_ids[:3], 1):
        with services.db.transaction() as connection:
            connection.execute(
                """UPDATE runs SET status='failed',current_stage='generate_board',
                   error_code='provider_error',error_message='画板生成失败' WHERE id=?""",
                (run_id,),
            )
        services.batch_scheduler.reconcile()
        services.batch_scheduler.reconcile()
        assert services.batches.get(batch_id)["consecutive_failure_count"] == expected

    batch = services.batches.get(batch_id)
    assert batch["status"] == "paused"
    assert batch["auto_paused_at"]
    assert "连续失败 3 条" in str(batch["auto_pause_reason"])
    assert services.batch_scheduler.tick() == []


def test_success_resets_consecutive_failure_count(local_system) -> None:
    batch_id, run_ids = prepare_waiting_quick_batch(local_system, 3, 1)
    services = local_system.services
    with services.db.transaction() as connection:
        connection.execute("UPDATE runs SET status='failed' WHERE id=?", (run_ids[0],))
    services.batch_scheduler.reconcile()
    assert services.batches.get(batch_id)["consecutive_failure_count"] == 1

    with services.db.transaction() as connection:
        connection.execute("UPDATE runs SET status='completed' WHERE id=?", (run_ids[1],))
    services.batch_scheduler.reconcile()
    assert services.batches.get(batch_id)["consecutive_failure_count"] == 0


def test_continue_after_circuit_resets_and_schedules_waiting_run(local_system) -> None:
    batch_id, run_ids = prepare_waiting_quick_batch(local_system, 4, 1)
    services = local_system.services
    with services.db.transaction() as connection:
        for run_id in run_ids[:3]:
            connection.execute("UPDATE runs SET status='failed' WHERE id=?", (run_id,))
    services.batch_scheduler.reconcile()

    scheduled = services.batch_scheduler.resume_after_failures(batch_id)

    batch = services.batches.get(batch_id)
    assert scheduled == 1
    assert batch["status"] == "running"
    assert batch["consecutive_failure_count"] == 0
    assert batch["auto_paused_at"] is None
    assert services.runs.get(run_ids[3])["status"] == "queued"


def test_paused_quick_batch_activates_only_after_resume(local_system) -> None:
    batch_id, run_ids = prepare_waiting_quick_batch(local_system, 3, 2)
    services = local_system.services

    services.batch_scheduler.pause(batch_id)
    assert services.batch_scheduler.tick() == []
    assert [services.runs.get(run_id)["status"] for run_id in run_ids] == [
        "waiting",
        "waiting",
        "waiting",
    ]

    assert services.batch_scheduler.resume(batch_id) == 2
    statuses = [services.runs.get(run_id)["status"] for run_id in run_ids]
    assert statuses.count("queued") == 2
    assert statuses.count("waiting") == 1


def test_waiting_quick_runs_do_not_starve_an_eligible_file_batch(local_system) -> None:
    product_id = local_system.create_confirmed_product()
    quick_batch_id, _ = prepare_waiting_quick_batch(
        local_system,
        3,
        2,
        product_id=product_id,
    )
    file_batch_id = prepare_batch(
        local_system,
        2,
        product_id=product_id,
    )
    services = local_system.services

    assert len(services.batch_scheduler.tick()) == 2

    quick_active = sum(
        services.runs.get(str(item["run_id"]))["status"] == "queued"
        for item in services.batches.list_items(quick_batch_id)
    )
    file_bound = sum(
        item["run_id"] is not None
        for item in services.batches.list_items(file_batch_id)
    )
    assert (quick_active, file_bound) == (1, 1)


def test_scheduler_rotates_between_batches_across_ticks_with_one_global_slot(
    local_system,
) -> None:
    product_id = local_system.create_confirmed_product()
    _, quick_run_ids = prepare_waiting_quick_batch(
        local_system,
        3,
        1,
        product_id=product_id,
    )
    file_batch_id = prepare_batch(
        local_system,
        1,
        product_id=product_id,
    )
    services = local_system.services
    scheduler = BatchScheduler(
        services.db,
        services.products,
        services.runs,
        1,
    )

    first = scheduler.tick()
    assert first == [quick_run_ids[0]]
    with services.db.transaction() as connection:
        connection.execute(
            "UPDATE runs SET status='completed',completed_at='now' WHERE id=?",
            (first[0],),
        )

    second = scheduler.tick()

    file_items = bound_items(local_system, file_batch_id)
    assert len(file_items) == 1
    assert second == [file_items[0]["run_id"]]
    assert [services.runs.get(run_id)["status"] for run_id in quick_run_ids] == [
        "completed",
        "waiting",
        "waiting",
    ]


def test_reconcile_keeps_waiting_quick_runs_pending(local_system) -> None:
    batch_id, _ = prepare_waiting_quick_batch(local_system, 1, 1)
    services = local_system.services

    services.batch_scheduler.reconcile()

    item = services.batches.list_items(batch_id)[0]
    assert item["generation_status"] == "queued"
    assert services.batches.get(batch_id)["status"] == "running"
