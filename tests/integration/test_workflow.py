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


def test_submission_unknown_is_terminal_for_automatic_retry(tmp_path: Path) -> None:
    runs = make_repo(tmp_path)
    run_id = runs.create("p1", {"name": "P", "analysis": {}}, "")
    runs.mark_submission_unknown(run_id)
    assert runs.get(run_id)["status"] == "submission_unknown"
    assert runs.pending_stage_names(run_id) == []
