from video_director.batch_repos import BatchRepository
from video_director.batches import NormalizedBrief
from video_director.db import Database
from video_director.repos import ProductRepository, RunRepository, now


class BatchScheduler:
    def __init__(
        self,
        db: Database,
        products: ProductRepository,
        runs: RunRepository,
        global_limit: int,
    ) -> None:
        if global_limit < 1:
            raise ValueError("global batch concurrency must be positive")
        self.db = db
        self.products = products
        self.runs = runs
        self.batches = BatchRepository(db)
        self.global_limit = global_limit

    def tick(self) -> list[str]:
        scheduled: list[str] = []
        with self.db.transaction() as connection:
            active_global = int(
                connection.execute(
                    "SELECT COUNT(*) FROM runs WHERE status IN ('queued','running')"
                ).fetchone()[0]
            )
            global_slots = self.global_limit - active_global
            if global_slots <= 0:
                return scheduled
            batches = connection.execute(
                """SELECT id,import_type,concurrency_limit FROM batches
                   WHERE status='running'
                   ORDER BY COALESCE(last_scheduled_at,created_at),created_at,id"""
            ).fetchall()
            batch_states: list[dict[str, object]] = []
            for batch in batches:
                active_batch = int(
                    connection.execute(
                        """SELECT COUNT(*) FROM batch_items bi
                           JOIN runs r ON r.id=bi.run_id
                           WHERE bi.batch_id=?
                             AND r.status IN ('queued','running')""",
                        (batch["id"],),
                    ).fetchone()[0]
                )
                batch_slots = max(0, int(batch["concurrency_limit"]) - active_batch)
                if batch_slots > 0:
                    batch_states.append({"batch": batch, "slots": batch_slots})
            while global_slots > 0:
                made_progress = False
                for state in batch_states:
                    if global_slots <= 0:
                        break
                    if int(state["slots"]) <= 0:
                        continue
                    run_id = self._schedule_one(connection, state["batch"])
                    if run_id is None:
                        state["slots"] = 0
                        continue
                    scheduled.append(run_id)
                    timestamp = now()
                    connection.execute(
                        """UPDATE batches SET last_scheduled_at=?,updated_at=?
                           WHERE id=?""",
                        (timestamp, timestamp, state["batch"]["id"]),
                    )
                    state["slots"] = int(state["slots"]) - 1
                    global_slots -= 1
                    made_progress = True
                if not made_progress:
                    break
        return scheduled

    def _schedule_one(self, connection, batch) -> str | None:
        waiting = connection.execute(
            """SELECT bi.id AS item_id,r.id AS run_id
               FROM batch_items bi JOIN runs r ON r.id=bi.run_id
               WHERE bi.batch_id=? AND bi.selected=1 AND r.status='waiting'
               ORDER BY bi.rowid LIMIT 1""",
            (batch["id"],),
        ).fetchone()
        if waiting is not None:
            changed = connection.execute(
                "UPDATE runs SET status='queued' WHERE id=? AND status='waiting'",
                (waiting["run_id"],),
            ).rowcount
            if changed != 1:
                raise RuntimeError("waiting run activation was lost")
            connection.execute(
                """UPDATE batch_items SET generation_status='queued',updated_at=?
                   WHERE id=?""",
                (now(), waiting["item_id"]),
            )
            return str(waiting["run_id"])

        item = connection.execute(
            """SELECT bi.id,bi.product_id,bi.normalized_json
               FROM batch_items bi
               JOIN products p ON p.id=bi.product_id
               WHERE bi.batch_id=? AND bi.selected=1 AND bi.run_id IS NULL
                 AND bi.match_status IN ('ready','matched_auto','matched_manual')
                 AND p.analysis_status='confirmed'
                 AND p.confirmed_at IS NOT NULL
                 AND p.archived_at IS NULL
                 AND (
                     p.sku_normalized IS NOT NULL
                     OR (
                         ?='product_selection'
                         AND bi.match_status='matched_manual'
                     )
                 )
                 AND EXISTS(
                     SELECT 1 FROM product_images pi
                     WHERE pi.product_id=p.id
                 )
               ORDER BY bi.rowid LIMIT 1""",
            (batch["id"], batch["import_type"]),
        ).fetchone()
        if item is None:
            return None
        product_id = str(item["product_id"])
        brief = NormalizedBrief.model_validate_json(str(item["normalized_json"]))
        snapshot = self.products.snapshot_in_transaction(connection, product_id)
        run_id = self.runs.create_in_transaction(
            connection,
            product_id,
            snapshot,
            brief.creative_request,
        )
        changed = connection.execute(
            """UPDATE batch_items SET run_id=?,generation_status='queued',
               updated_at=? WHERE id=? AND run_id IS NULL""",
            (run_id, now(), item["id"]),
        ).rowcount
        if changed != 1:
            raise RuntimeError("batch item run binding was lost")
        return run_id

    def reconcile(self) -> int:
        mapped_status = {
            "waiting": "queued",
            "queued": "queued",
            "running": "running",
            "completed": "completed",
            "completed_with_warnings": "completed",
            "failed": "failed",
            "submission_unknown": "submission_unknown",
        }
        updated = 0
        with self.db.transaction() as connection:
            rows = connection.execute(
                """SELECT bi.id,bi.batch_id,bi.terminal_counted_at,
                   r.status,r.current_stage,r.error_code,r.error_message
                   FROM batch_items bi JOIN runs r ON r.id=bi.run_id"""
            ).fetchall()
            for row in rows:
                generation_status = mapped_status.get(str(row["status"]), "running")
                updated += connection.execute(
                    """UPDATE batch_items SET generation_status=?,
                       generation_error_code=?,generation_error_message=?,updated_at=?
                       WHERE id=? AND (
                           generation_status<>?
                           OR COALESCE(generation_error_code,'')<>COALESCE(?,'')
                           OR COALESCE(generation_error_message,'')<>COALESCE(?,'')
                       )""",
                    (
                        generation_status,
                        row["error_code"],
                        row["error_message"],
                        now(),
                        row["id"],
                        generation_status,
                        row["error_code"],
                        row["error_message"],
                    ),
                ).rowcount
                if generation_status not in {
                    "completed", "failed", "submission_unknown"
                } or row["terminal_counted_at"] is not None:
                    continue
                timestamp = now()
                counted = connection.execute(
                    """UPDATE batch_items SET terminal_counted_at=?
                       WHERE id=? AND terminal_counted_at IS NULL""",
                    (timestamp, row["id"]),
                ).rowcount
                if counted != 1:
                    continue
                if generation_status == "completed":
                    connection.execute(
                        """UPDATE batches SET consecutive_failure_count=0,
                           updated_at=? WHERE id=?""",
                        (timestamp, row["batch_id"]),
                    )
                    continue
                connection.execute(
                    """UPDATE batches SET
                       consecutive_failure_count=consecutive_failure_count+1,
                       updated_at=? WHERE id=?""",
                    (timestamp, row["batch_id"]),
                )
                batch = connection.execute(
                    """SELECT consecutive_failure_count,status FROM batches
                       WHERE id=?""",
                    (row["batch_id"],),
                ).fetchone()
                if (
                    batch is not None
                    and int(batch["consecutive_failure_count"]) >= 3
                    and batch["status"] == "running"
                ):
                    reason = (
                        "连续失败 3 条，已自动暂停；最近失败阶段："
                        f"{row['current_stage'] or '未知阶段'}"
                    )
                    connection.execute(
                        """UPDATE batches SET status='paused',paused_at=?,
                           auto_paused_at=?,auto_pause_reason=?,updated_at=?
                           WHERE id=? AND status='running'""",
                        (
                            timestamp, timestamp, reason, timestamp,
                            row["batch_id"],
                        ),
                    )
            active_batches = connection.execute(
                "SELECT id FROM batches WHERE status IN ('running','paused')"
            ).fetchall()
            for batch in active_batches:
                summary = connection.execute(
                    """SELECT COUNT(*) AS selected_count,
                       SUM(run_id IS NOT NULL) AS bound_count,
                       SUM(generation_status='completed') AS completed_count,
                       SUM(generation_status IN ('failed','submission_unknown'))
                           AS failed_count
                       FROM batch_items WHERE batch_id=? AND selected=1""",
                    (batch["id"],),
                ).fetchone()
                selected = int(summary["selected_count"] or 0)
                completed = int(summary["completed_count"] or 0)
                failed = int(summary["failed_count"] or 0)
                if (
                    selected == 0
                    or int(summary["bound_count"] or 0) != selected
                    or completed + failed != selected
                ):
                    continue
                if completed == selected:
                    terminal = "completed"
                elif failed == selected:
                    terminal = "failed"
                else:
                    terminal = "partially_failed"
                self.batches.set_batch_state_in_transaction(
                    connection,
                    str(batch["id"]),
                    terminal,
                )
        return updated

    def pause(self, batch_id: str) -> None:
        self.batches.set_batch_state(batch_id, "paused")

    def resume(self, batch_id: str) -> int:
        self.batches.set_batch_state(batch_id, "running")
        return len(self.tick())

    def resume_after_failures(self, batch_id: str) -> int:
        with self.db.transaction() as connection:
            batch = connection.execute(
                """SELECT status,auto_paused_at FROM batches WHERE id=?""",
                (batch_id,),
            ).fetchone()
            if batch is None:
                raise ValueError("batch not found")
            if batch["status"] != "paused" or batch["auto_paused_at"] is None:
                raise ValueError("批次不是连续失败自动暂停状态")
            timestamp = now()
            connection.execute(
                """UPDATE batches SET status='running',paused_at=NULL,
                   consecutive_failure_count=0,auto_paused_at=NULL,
                   auto_pause_reason=NULL,updated_at=? WHERE id=?""",
                (timestamp, batch_id),
            )
        return len(self.tick())

    def retry_failed_item(self, item_id: str) -> None:
        item = self.batches.get_item(item_id)
        if item["run_id"] is None:
            raise ValueError("batch item has no run")
        self.runs.manual_retry(str(item["run_id"]))
        with self.db.transaction() as connection:
            connection.execute(
                """UPDATE batch_items SET generation_status='running',
                   generation_error_code=NULL,generation_error_message=NULL,updated_at=?
                   WHERE id=?""",
                (now(), item_id),
            )
            batch = connection.execute(
                "SELECT status FROM batches WHERE id=?", (item["batch_id"],)
            ).fetchone()
            if batch is not None and batch["status"] in {
                "failed",
                "partially_failed",
            }:
                self.batches.set_batch_state_in_transaction(
                    connection,
                    str(item["batch_id"]),
                    "running",
                )
