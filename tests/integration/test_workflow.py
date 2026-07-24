from pathlib import Path

from video_director.db import Database
from video_director.repos import RunRepository


def make_repo(tmp_path: Path) -> RunRepository:
    db = Database(tmp_path / "app.db")
    db.migrate()
    with db.transaction() as connection:
        connection.execute(
            """INSERT INTO products(
               id,name,user_notes,analysis_status,created_at,updated_at
               ) VALUES('p1','P','','confirmed','now','now')"""
        )
    return RunRepository(db)


def test_only_one_worker_claims_a_stage(tmp_path: Path) -> None:
    runs = make_repo(tmp_path)
    run_id = runs.create("p1", {"name": "P", "analysis": {}}, "")
    first = runs.claim_next("worker-a", 60)
    second = runs.claim_next("worker-b", 60)
    assert first["run_id"] == run_id
    assert second is None


def test_separate_single_runs_can_be_claimed_without_waiting(tmp_path: Path) -> None:
    runs = make_repo(tmp_path)
    first_run = runs.create("p1", {"name": "First", "analysis": {}}, "")
    second_run = runs.create("p1", {"name": "Second", "analysis": {}}, "")

    first = runs.claim_next("worker-a", 60)
    second = runs.claim_next("worker-b", 60)

    assert first["run_id"] == first_run
    assert second["run_id"] == second_run


def test_later_run_progresses_while_oldest_run_is_deferred(tmp_path: Path) -> None:
    runs = make_repo(tmp_path)
    first_run = runs.create("p1", {"name": "First", "analysis": {}}, "")
    second_run = runs.create("p1", {"name": "Second", "analysis": {}}, "")

    first_stage = runs.claim_next("worker-a", 60)
    assert first_stage["run_id"] == first_run
    runs.complete_stage(first_run, str(first_stage["stage_name"]))
    deferred_stage = runs.claim_next("worker-a", 60)
    assert deferred_stage["run_id"] == first_run
    runs.defer_stage(str(deferred_stage["id"]), 3600)

    next_stage = runs.claim_next("worker-b", 60)
    assert next_stage["run_id"] == second_run
    assert runs.get(second_run)["status"] == "running"


def test_submission_unknown_is_terminal_for_automatic_retry(tmp_path: Path) -> None:
    runs = make_repo(tmp_path)
    run_id = runs.create("p1", {"name": "P", "analysis": {}}, "")
    runs.mark_submission_unknown(run_id)
    assert runs.get(run_id)["status"] == "submission_unknown"
    assert runs.pending_stage_names(run_id) == []


def test_successful_terminal_run_remembers_prompt_snapshots_once(local_system) -> None:
    product_id = local_system.create_confirmed_product()
    run_id = local_system.runs.create(
        product_id, local_system.services.products.snapshot(product_id), "",
        character_prompt=" 穆斯林卡通女性 ",
        fixed_scene_prompt=" 明亮客厅 ",
    )

    local_system.runs.set_terminal(run_id, [])
    local_system.runs.set_terminal(run_id, [])

    assert [item["value"] for item in local_system.services.prompt_presets.list_active("character")] == ["穆斯林卡通女性"]
    assert [item["value"] for item in local_system.services.prompt_presets.list_active("scene")] == ["明亮客厅"]


def test_unsuccessful_run_does_not_remember_prompt_snapshots(local_system) -> None:
    product_id = local_system.create_confirmed_product()
    run_id = local_system.runs.create(
        product_id, local_system.services.products.snapshot(product_id), "",
        character_prompt="失败人物", fixed_scene_prompt="失败场景",
    )

    local_system.runs.mark_submission_unknown(run_id)

    assert local_system.services.prompt_presets.list_active("character") == []
    assert local_system.services.prompt_presets.list_active("scene") == []
