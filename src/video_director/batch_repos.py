import hashlib
import json
import sqlite3
import uuid

from video_director.batches import MatchDecision, NormalizedBrief
from video_director.db import Database
from video_director.repos import now


class BatchRepository:
    TRANSITIONS = {
        "draft": {"parsing", "review_required", "ready"},
        "parsing": {"review_required", "ready", "failed"},
        "review_required": {"ready", "running"},
        "ready": {"running"},
        "running": {"paused", "completed", "partially_failed", "failed"},
        "paused": {"running", "completed", "partially_failed", "failed"},
        "completed": set(),
        "partially_failed": {"running"},
        "failed": {"running"},
    }

    def __init__(self, db: Database) -> None:
        self.db = db

    def create(self, source_name: str, source_sha256: str, import_type: str) -> str:
        batch_id = str(uuid.uuid4())
        timestamp = now()
        with self.db.transaction() as connection:
            connection.execute(
                """INSERT INTO batches(
                   id,source_name,source_sha256,import_type,status,created_at,updated_at
                   ) VALUES(?,?,?,?,?,?,?)""",
                (batch_id, source_name, source_sha256, import_type, "draft", timestamp, timestamp),
            )
        return batch_id

    def create_quick_in_transaction(
        self,
        connection: sqlite3.Connection,
        source_name: str,
        estimated_cost_per_item: float,
        estimated_total_cost: float,
        budget_limit: float,
        concurrency_limit: int,
        quick_start_key: str,
        quick_request_sha256: str,
    ) -> str:
        batch_id = str(uuid.uuid4())
        timestamp = now()
        source_sha256 = hashlib.sha256(source_name.encode("utf-8")).hexdigest()
        connection.execute(
            """INSERT INTO batches(
               id,source_name,source_sha256,import_type,status,total_items,
               estimated_cost_per_item,estimated_total_cost,budget_limit,
               concurrency_limit,quick_start_key,quick_request_sha256,
               started_at,created_at,updated_at
               ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                batch_id,
                source_name,
                source_sha256,
                "product_selection",
                "running",
                0,
                estimated_cost_per_item,
                estimated_total_cost,
                budget_limit,
                concurrency_limit,
                quick_start_key,
                quick_request_sha256,
                timestamp,
                timestamp,
                timestamp,
            ),
        )
        return batch_id

    def add_item(self, batch_id: str, brief: NormalizedBrief) -> str:
        item_id = str(uuid.uuid4())
        timestamp = now()
        normalized_json = brief.model_dump_json()
        content_sha256 = hashlib.sha256(normalized_json.encode("utf-8")).hexdigest()
        with self.db.transaction() as connection:
            connection.execute(
                """INSERT INTO batch_items(
                   id,batch_id,source_locator,source_excerpt,raw_fields_json,
                   normalized_json,content_sha256,parse_status,match_status,
                   created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    item_id,
                    batch_id,
                    brief.source_locator,
                    brief.source_excerpt,
                    json.dumps(brief.raw_fields, ensure_ascii=False, sort_keys=True),
                    normalized_json,
                    content_sha256,
                    "parsed",
                    "pending",
                    timestamp,
                    timestamp,
                ),
            )
            connection.execute(
                "UPDATE batches SET total_items=total_items+1,updated_at=? WHERE id=?",
                (timestamp, batch_id),
            )
        return item_id

    def add_quick_item_in_transaction(
        self,
        connection: sqlite3.Connection,
        batch_id: str,
        product_id: str,
        brief: NormalizedBrief,
    ) -> str:
        item_id = str(uuid.uuid4())
        timestamp = now()
        normalized_json = brief.model_dump_json()
        content_sha256 = hashlib.sha256(normalized_json.encode("utf-8")).hexdigest()
        connection.execute(
            """INSERT INTO batch_items(
               id,batch_id,source_locator,source_excerpt,raw_fields_json,
               normalized_json,content_sha256,parse_status,match_status,
               product_id,selected,created_at,updated_at
               ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                item_id,
                batch_id,
                brief.source_locator,
                brief.source_excerpt,
                json.dumps(brief.raw_fields, ensure_ascii=False, sort_keys=True),
                normalized_json,
                content_sha256,
                "parsed",
                "matched_manual",
                product_id,
                1,
                timestamp,
                timestamp,
            ),
        )
        connection.execute(
            "UPDATE batches SET total_items=total_items+1,updated_at=? WHERE id=?",
            (timestamp, batch_id),
        )
        return item_id

    def bind_quick_run_in_transaction(
        self,
        connection: sqlite3.Connection,
        item_id: str,
        run_id: str,
    ) -> None:
        changed = connection.execute(
            """UPDATE batch_items SET run_id=?,generation_status='queued',updated_at=?
               WHERE id=? AND run_id IS NULL""",
            (run_id, now(), item_id),
        ).rowcount
        if changed != 1:
            raise RuntimeError("batch item run binding was lost")

    def save_match(self, item_id: str, decision: MatchDecision) -> None:
        with self.db.transaction() as connection:
            changed = connection.execute(
                """UPDATE batch_items SET match_status=?,product_id=?,candidates_json=?,
                   match_score=?,match_reason=?,updated_at=? WHERE id=?""",
                (
                    decision.status,
                    decision.product_id,
                    json.dumps(
                        [candidate.model_dump() for candidate in decision.candidates],
                        ensure_ascii=False,
                        sort_keys=True,
                    ),
                    decision.score,
                    decision.reason,
                    now(),
                    item_id,
                ),
            ).rowcount
        if changed != 1:
            raise ValueError("batch item not found")

    def review(self, item_id: str, product_id: str, reviewer: str, reason: str) -> None:
        if not reviewer.strip() or not reason.strip():
            raise ValueError("reviewer and reason are required")
        with self.db.transaction() as connection:
            product = connection.execute(
                """SELECT 1 FROM products WHERE id=? AND analysis_status='confirmed'
                   AND sku_normalized IS NOT NULL""",
                (product_id,),
            ).fetchone()
            if product is None:
                raise ValueError("confirmed SKU product not found")
            changed = connection.execute(
                """UPDATE batch_items SET match_status='ready',product_id=?,reviewed_by=?,
                   review_reason=?,reviewed_at=?,updated_at=? WHERE id=?""",
                (product_id, reviewer.strip(), reason.strip(), now(), now(), item_id),
            ).rowcount
        if changed != 1:
            raise ValueError("batch item not found")

    def get_item(self, item_id: str) -> dict[str, object]:
        with self.db.connect() as connection:
            row = connection.execute("SELECT * FROM batch_items WHERE id=?", (item_id,)).fetchone()
        if row is None:
            raise ValueError("batch item not found")
        return dict(row)

    def get(self, batch_id: str) -> dict[str, object]:
        with self.db.connect() as connection:
            row = connection.execute("SELECT * FROM batches WHERE id=?", (batch_id,)).fetchone()
        if row is None:
            raise ValueError("batch not found")
        return dict(row)

    def list_items(self, batch_id: str) -> list[dict[str, object]]:
        with self.db.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM batch_items WHERE batch_id=? ORDER BY rowid", (batch_id,)
            ).fetchall()
        return [dict(row) for row in rows]

    def add_issue(self, batch_id: str, source_locator: str, message: str) -> str:
        item_id = str(uuid.uuid4())
        timestamp = now()
        content_hash = hashlib.sha256(message.encode("utf-8")).hexdigest()
        with self.db.transaction() as connection:
            connection.execute(
                """INSERT INTO batch_items(
                   id,batch_id,source_locator,source_excerpt,raw_fields_json,
                   normalized_json,content_sha256,parse_status,match_status,
                   match_reason,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    item_id, batch_id, source_locator, message, "{}", "{}", content_hash,
                    "invalid", "invalid", message, timestamp, timestamp,
                ),
            )
        return item_id

    def recompute_counts(self, batch_id: str) -> None:
        with self.db.transaction() as connection:
            counts = connection.execute(
                """SELECT COUNT(*) AS total,
                   SUM(match_status='matched_auto') AS automatic,
                   SUM(match_status IN ('review_required','ready')) AS review_count,
                   SUM(match_status='unmatched') AS unmatched,
                   SUM(match_status='invalid') AS invalid
                   FROM batch_items WHERE batch_id=?""",
                (batch_id,),
            ).fetchone()
            review_count = int(counts["review_count"] or 0)
            unmatched = int(counts["unmatched"] or 0)
            invalid = int(counts["invalid"] or 0)
            status = "review_required" if review_count or unmatched or invalid else "ready"
            connection.execute(
                """UPDATE batches SET status=?,total_items=?,matched_auto_count=?,
                   review_required_count=?,unmatched_count=?,invalid_count=?,updated_at=?
                   WHERE id=?""",
                (
                    status,
                    int(counts["total"] or 0),
                    int(counts["automatic"] or 0),
                    review_count,
                    unmatched,
                    invalid,
                    now(),
                    batch_id,
                ),
            )

    def select_items(self, batch_id: str, item_ids: list[str]) -> None:
        if not item_ids:
            raise ValueError("at least one batch item must be selected")
        placeholders = ",".join("?" for _ in item_ids)
        with self.db.transaction() as connection:
            rows = connection.execute(
                f"""SELECT id FROM batch_items WHERE batch_id=? AND id IN ({placeholders})
                    AND match_status IN ('ready','matched_auto','matched_manual')""",
                (batch_id, *item_ids),
            ).fetchall()
            if {str(row["id"]) for row in rows} != set(item_ids):
                raise ValueError("selection contains an ineligible batch item")
            connection.execute(
                "UPDATE batch_items SET selected=0 WHERE batch_id=? AND run_id IS NULL",
                (batch_id,),
            )
            connection.execute(
                f"UPDATE batch_items SET selected=1 WHERE batch_id=? AND id IN ({placeholders})",
                (batch_id, *item_ids),
            )

    def bind_run(self, item_id: str, run_id: str) -> bool:
        with self.db.transaction() as connection:
            existing = connection.execute(
                "SELECT run_id FROM batch_items WHERE id=?", (item_id,)
            ).fetchone()
            if existing is None:
                raise ValueError("batch item not found")
            if existing["run_id"] is not None:
                return False
            changed = connection.execute(
                """UPDATE batch_items SET run_id=?,generation_status='queued',updated_at=?
                   WHERE id=? AND run_id IS NULL""",
                (run_id, now(), item_id),
            ).rowcount
        return changed == 1

    def set_batch_state(self, batch_id: str, state: str) -> None:
        with self.db.transaction() as connection:
            self.set_batch_state_in_transaction(connection, batch_id, state)

    def set_batch_state_in_transaction(
        self,
        connection: sqlite3.Connection,
        batch_id: str,
        state: str,
    ) -> None:
        row = connection.execute(
            "SELECT status FROM batches WHERE id=?", (batch_id,)
        ).fetchone()
        if row is None:
            raise ValueError("batch not found")
        current = str(row["status"])
        if state == current:
            return
        if state not in self.TRANSITIONS.get(current, set()):
            raise ValueError(f"illegal batch state transition: {current} -> {state}")
        timestamp = now()
        connection.execute(
            """UPDATE batches SET status=?,
               started_at=CASE WHEN ?='running' AND started_at IS NULL THEN ? ELSE started_at END,
               paused_at=CASE WHEN ?='paused' THEN ? WHEN ?='running' THEN NULL ELSE paused_at END,
               completed_at=CASE WHEN ? IN ('completed','partially_failed','failed') THEN ? ELSE completed_at END,
               updated_at=? WHERE id=?""",
            (
                state, state, timestamp, state, timestamp, state,
                state, timestamp, timestamp, batch_id,
            ),
        )
