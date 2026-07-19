import pytest

from video_director.batches import MatchDecision, NormalizedBrief


def prepare_batch(local_system, item_count: int) -> tuple[str, list[str]]:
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


def set_run_status(services, run_id: str, status: str) -> None:
    with services.db.transaction() as connection:
        if status == "failed":
            connection.execute(
                """UPDATE stages SET status='failed',error_code='provider_error',
                   error_message='boom' WHERE run_id=? AND stage_name='prepare_input'""",
                (run_id,),
            )
            connection.execute(
                """UPDATE runs SET status='failed',error_code='provider_error',
                   error_message='boom',current_stage='prepare_input' WHERE id=?""",
                (run_id,),
            )
        elif status == "submission_unknown":
            connection.execute(
                """UPDATE stages SET status='failed',error_code='submission_unknown'
                   WHERE run_id=? AND stage_name='prepare_input'""",
                (run_id,),
            )
            connection.execute(
                """UPDATE runs SET status='submission_unknown',
                   error_code='submission_unknown' WHERE id=?""",
                (run_id,),
            )
        else:
            connection.execute(
                "UPDATE runs SET status=?,completed_at='now' WHERE id=?",
                (status, run_id),
            )


def test_reconcile_maps_item_progress_and_partial_failure(local_system) -> None:
    services = local_system.services
    batch_id, _ = prepare_batch(local_system, 2)
    services.batch_scheduler.tick()
    items = services.batches.list_items(batch_id)
    success_run = str(items[0]["run_id"])
    failed_run = str(items[1]["run_id"])
    set_run_status(services, success_run, "completed_with_warnings")
    set_run_status(services, failed_run, "failed")

    services.batch_scheduler.reconcile()

    reconciled = services.batches.list_items(batch_id)
    assert [item["generation_status"] for item in reconciled] == [
        "completed",
        "failed",
    ]
    assert reconciled[1]["generation_error_code"] == "provider_error"
    assert services.batches.get(batch_id)["status"] == "partially_failed"


def test_pause_stops_new_runs_and_resume_fills_slots(local_system) -> None:
    services = local_system.services
    batch_id, _ = prepare_batch(local_system, 3)

    services.batch_scheduler.pause(batch_id)
    assert services.batch_scheduler.tick() == []
    assert services.batch_scheduler.resume(batch_id) == 2
    assert sum(
        item["run_id"] is not None for item in services.batches.list_items(batch_id)
    ) == 2


def test_failed_item_retry_reuses_the_same_run(local_system) -> None:
    services = local_system.services
    batch_id, item_ids = prepare_batch(local_system, 1)
    services.batch_scheduler.tick()
    run_id = str(services.batches.get_item(item_ids[0])["run_id"])
    set_run_status(services, run_id, "failed")
    services.batch_scheduler.reconcile()
    assert services.batches.get(batch_id)["status"] == "failed"

    services.batch_scheduler.retry_failed_item(item_ids[0])

    item = services.batches.get_item(item_ids[0])
    assert item["run_id"] == run_id
    assert item["generation_status"] == "running"
    assert services.runs.get(run_id)["status"] == "running"
    assert services.batches.get(batch_id)["status"] == "running"


def test_submission_unknown_is_never_retried_automatically(local_system) -> None:
    services = local_system.services
    batch_id, item_ids = prepare_batch(local_system, 1)
    services.batch_scheduler.tick()
    run_id = str(services.batches.get_item(item_ids[0])["run_id"])
    set_run_status(services, run_id, "submission_unknown")

    services.batch_scheduler.reconcile()
    services.batch_scheduler.tick()

    assert services.batches.get_item(item_ids[0])["generation_status"] == (
        "submission_unknown"
    )
    assert services.batches.get(batch_id)["status"] == "failed"
    with pytest.raises(ValueError, match="safely retryable"):
        services.batch_scheduler.retry_failed_item(item_ids[0])
    assert services.runs.get(run_id)["status"] == "submission_unknown"
