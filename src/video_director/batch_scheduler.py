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
                         AND bi.match_status IN ('ready','matched_auto')
                         AND p.analysis_status='confirmed'
                         AND p.confirmed_at IS NOT NULL
                         AND p.sku_normalized IS NOT NULL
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
