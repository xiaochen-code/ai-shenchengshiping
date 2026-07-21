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
        created: list[str] = []
        with self.db.transaction() as connection:
            active_global = int(
                connection.execute(
                    "SELECT COUNT(*) FROM runs WHERE status IN ('queued','running')"
                ).fetchone()[0]
            )
            global_slots = self.global_limit - active_global
            if global_slots <= 0:
                return created
            batches = connection.execute(
                """SELECT id,concurrency_limit FROM batches
                   WHERE status='running' ORDER BY created_at,id"""
            ).fetchall()
            for batch in batches:
                if global_slots <= 0:
                    break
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
                slots = min(global_slots, batch_slots)
                if slots <= 0:
                    continue
                items = connection.execute(
                    """SELECT bi.id,bi.product_id,bi.normalized_json
                       FROM batch_items bi
                       JOIN products p ON p.id=bi.product_id
                       WHERE bi.batch_id=? AND bi.selected=1 AND bi.run_id IS NULL
                         AND bi.match_status IN ('ready','matched_auto','matched_manual')
                         AND p.analysis_status='confirmed'
                         AND p.confirmed_at IS NOT NULL
                         AND (
                             bi.match_status='matched_manual'
                             OR p.sku_normalized IS NOT NULL
                         )
                         AND EXISTS(
                             SELECT 1 FROM product_images pi
                             WHERE pi.product_id=p.id
                         )
                       ORDER BY bi.rowid LIMIT ?""",
                    (batch["id"], slots),
                ).fetchall()
                for item in items:
                    product_id = str(item["product_id"])
                    brief = NormalizedBrief.model_validate_json(
                        str(item["normalized_json"])
                    )
                    snapshot = self.products.snapshot_in_transaction(
                        connection, product_id
                    )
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
                    created.append(run_id)
                    global_slots -= 1
        return created

    def reconcile(self) -> int:
        mapped_status = {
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
                """SELECT bi.id,r.status,r.error_code,r.error_message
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
