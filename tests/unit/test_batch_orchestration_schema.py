import sqlite3
from pathlib import Path

import pytest

from video_director.batch_repos import BatchRepository
from video_director.batches import NormalizedBrief
from video_director.db import Database
from video_director.repos import RunRepository


def test_variant_prompt_and_circuit_columns_exist(local_system) -> None:
    with local_system.services.db.connect() as connection:
        run_columns = {row[1] for row in connection.execute("PRAGMA table_info(runs)")}
        batch_columns = {row[1] for row in connection.execute("PRAGMA table_info(batches)")}
        item_columns = {row[1] for row in connection.execute("PRAGMA table_info(batch_items)")}
    assert {"character_prompt", "fixed_scene_prompt"} <= run_columns
    assert {"consecutive_failure_count", "auto_paused_at", "auto_pause_reason"} <= batch_columns
    assert "terminal_counted_at" in item_columns


def test_run_edit_later_column_exists(local_system) -> None:
    with local_system.services.db.connect() as connection:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(runs)")}
    assert "edit_later_at" in columns


def test_run_creation_trims_prompt_snapshots(tmp_path: Path) -> None:
    database = Database(tmp_path / "app.db")
    database.migrate()
    with database.transaction() as connection:
        connection.execute(
            """INSERT INTO products(id,name,user_notes,analysis_status,created_at,updated_at)
               VALUES('p1','P','','confirmed','now','now')"""
        )

    run_id = RunRepository(database).create(
        "p1",
        {"name": "P"},
        "",
        character_prompt="  Hero  ",
        fixed_scene_prompt="  Studio  ",
    )

    with database.connect() as connection:
        row = connection.execute(
            "SELECT character_prompt,fixed_scene_prompt FROM runs WHERE id=?", (run_id,)
        ).fetchone()
    assert tuple(row) == ("Hero", "Studio")


def test_batch_run_binding_is_unique_and_idempotent(tmp_path: Path) -> None:
    database = Database(tmp_path / "app.db")
    database.migrate()
    database.migrate()
    batches = BatchRepository(database)
    batch_id = batches.create("brief.csv", "hash", "csv")
    first = batches.add_item(batch_id, NormalizedBrief(source_locator="row:2", source_excerpt="one", raw_fields={}))
    second = batches.add_item(batch_id, NormalizedBrief(source_locator="row:3", source_excerpt="two", raw_fields={}))
    with database.transaction() as connection:
        connection.execute("UPDATE batch_items SET match_status='ready' WHERE batch_id=?", (batch_id,))
        connection.execute("INSERT INTO product_families(id,name,name_normalized,created_at,updated_at) VALUES('family','Product','PRODUCT','now','now')")
        connection.execute("INSERT INTO products(id,family_id,name,created_at,updated_at) VALUES('product','family','Product','now','now')")
        connection.execute("INSERT INTO runs(id,product_id,product_snapshot_json,status,current_stage,created_at) VALUES('run-1','product','{}','queued','prepare_input','now')")
    batches.select_items(batch_id, [first, second])
    assert batches.bind_run(first, "run-1") is True
    assert batches.bind_run(first, "run-1") is False
    with pytest.raises(sqlite3.IntegrityError):
        batches.bind_run(second, "run-1")
    assert batches.get_item(first)["generation_status"] == "queued"


def test_batch_state_rejects_illegal_transition(tmp_path: Path) -> None:
    database = Database(tmp_path / "app.db")
    database.migrate()
    batches = BatchRepository(database)
    batch_id = batches.create("brief.csv", "hash", "csv")
    with pytest.raises(ValueError, match="illegal batch state"):
        batches.set_batch_state(batch_id, "completed")


def test_migrate_adds_unique_quick_start_key_to_existing_batches(tmp_path: Path) -> None:
    path = tmp_path / "legacy.db"
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        CREATE TABLE batches (
            id TEXT PRIMARY KEY,
            source_name TEXT NOT NULL,
            source_sha256 TEXT NOT NULL,
            import_type TEXT NOT NULL,
            status TEXT NOT NULL,
            total_items INTEGER NOT NULL DEFAULT 0,
            matched_auto_count INTEGER NOT NULL DEFAULT 0,
            review_required_count INTEGER NOT NULL DEFAULT 0,
            unmatched_count INTEGER NOT NULL DEFAULT 0,
            invalid_count INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        INSERT INTO batches(
            id,source_name,source_sha256,import_type,status,created_at,updated_at
        ) VALUES('legacy','legacy.csv','legacy-hash','csv','draft','now','now');
        """
    )
    connection.commit()
    connection.close()
    database = Database(path)

    database.migrate()
    database.migrate()

    with database.connect() as connection:
        legacy = connection.execute(
            """SELECT quick_start_key,quick_request_sha256,last_scheduled_at
               FROM batches WHERE id='legacy'"""
        ).fetchone()
    assert tuple(legacy) == (None, None, None)
    with database.transaction() as connection:
        connection.execute(
            """INSERT INTO batches(
               id,source_name,source_sha256,import_type,status,quick_start_key,
               quick_request_sha256,created_at,updated_at
               ) VALUES(?,?,?,?,?,?,?,?,?)""",
            (
                "quick-one",
                "quick",
                "source-one",
                "product_selection",
                "running",
                "one-time-key",
                "request-one",
                "now",
                "now",
            ),
        )
    with pytest.raises(sqlite3.IntegrityError):
        with database.transaction() as connection:
            connection.execute(
                """INSERT INTO batches(
                   id,source_name,source_sha256,import_type,status,quick_start_key,
                   quick_request_sha256,created_at,updated_at
                   ) VALUES(?,?,?,?,?,?,?,?,?)""",
                (
                    "quick-two",
                    "quick",
                    "source-two",
                    "product_selection",
                    "running",
                    "one-time-key",
                    "request-two",
                    "now",
                    "now",
                ),
            )
