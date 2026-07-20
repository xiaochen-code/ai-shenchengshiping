from video_director.batches import MatchDecision, NormalizedBrief
from video_director.cli import parser
from video_director.web import build_services


def prepare_batch(
    local_system,
    product_id: str,
    count: int,
    source_hash: str,
) -> tuple[str, list[str]]:
    services = local_system.services
    batch_id = services.batches.create("brief.csv", source_hash, "csv")
    item_ids = []
    for index in range(count):
        item_id = services.batches.add_item(
            batch_id,
            NormalizedBrief(
                source_locator=f"row:{index + 2}",
                source_excerpt=f"brief {source_hash} {index}",
                raw_fields={},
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
    preview = services.batch_budget.preview(batch_id, item_ids)
    services.batch_budget.confirm(
        batch_id,
        item_ids,
        preview.estimated_total_cost,
    )
    services.batches.set_batch_state(batch_id, "running")
    return batch_id, item_ids


def fail_run(services, run_id: str) -> None:
    with services.db.transaction() as connection:
        connection.execute(
            """UPDATE stages SET status='failed',error_code='provider_error'
               WHERE run_id=? AND stage_name='prepare_input'""",
            (run_id,),
        )
        connection.execute(
            """UPDATE runs SET status='failed',current_stage='prepare_input',
               error_code='provider_error' WHERE id=?""",
            (run_id,),
        )


def test_worker_schedules_batch_before_claiming_a_stage(local_system) -> None:
    product_id = local_system.create_confirmed_product()
    batch_id, _ = prepare_batch(local_system, product_id, 1, "worker")

    assert local_system.services.worker.run_once() is True

    item = local_system.services.batches.list_items(batch_id)[0]
    assert item["run_id"] is not None
    stages = local_system.services.runs.list_stages(str(item["run_id"]))
    assert stages[0]["status"] == "succeeded"


def test_restart_recovers_bindings_and_fills_the_next_slot(local_system) -> None:
    product_id = local_system.create_confirmed_product()
    batch_id, _ = prepare_batch(local_system, product_id, 3, "restart")
    services = local_system.services
    services.batch_scheduler.tick()
    initially_bound = [
        str(item["run_id"])
        for item in services.batches.list_items(batch_id)
        if item["run_id"] is not None
    ]
    with services.db.transaction() as connection:
        connection.execute(
            """UPDATE runs SET status='completed',completed_at='now'
               WHERE id IN (?,?)""",
            tuple(initially_bound),
        )

    restarted = build_services(
        services.settings,
        local_system.openai,
        local_system.seedance,
    )
    restarted.batch_scheduler.reconcile()
    restarted.batch_scheduler.tick()

    items = restarted.batches.list_items(batch_id)
    assert sum(item["run_id"] is not None for item in items) == 3
    assert {str(item["run_id"]) for item in items}.issuperset(initially_bound)


def test_one_failed_item_does_not_block_unbound_siblings(local_system) -> None:
    product_id = local_system.create_confirmed_product()
    batch_id, _ = prepare_batch(local_system, product_id, 3, "sibling")
    services = local_system.services
    services.batch_scheduler.tick()
    items = services.batches.list_items(batch_id)
    fail_run(services, str(items[0]["run_id"]))

    services.batch_scheduler.reconcile()
    created = services.batch_scheduler.tick()

    assert len(created) == 1
    assert sum(
        item["run_id"] is not None for item in services.batches.list_items(batch_id)
    ) == 3


def test_global_limit_is_shared_across_batches(local_system) -> None:
    product_id = local_system.create_confirmed_product()
    first, _ = prepare_batch(local_system, product_id, 2, "first")
    second, _ = prepare_batch(local_system, product_id, 2, "second")
    services = local_system.services

    assert len(services.batch_scheduler.tick()) == 2
    bound = sum(
        item["run_id"] is not None
        for batch_id in (first, second)
        for item in services.batches.list_items(batch_id)
    )
    assert bound == 2


def test_cli_exposes_one_shot_scheduler_tick() -> None:
    assert parser().parse_args(["scheduler-tick"]).command == "scheduler-tick"


def test_cli_supports_explicit_lan_binding() -> None:
    arguments = parser().parse_args(["web", "--host", "0.0.0.0", "--port", "9000"])

    assert arguments.command == "web"
    assert arguments.host == "0.0.0.0"
    assert arguments.port == 9000
