from dataclasses import dataclass
from math import isfinite
import sqlite3

from video_director.batch_repos import BatchRepository
from video_director.config import Settings
from video_director.db import Database
from video_director.repos import now


@dataclass(frozen=True, slots=True)
class BatchStartPreview:
    selected_count: int
    estimated_cost_per_item: float
    estimated_total_cost: float
    concurrency_limit: int


class BatchBudgetService:
    def __init__(
        self,
        db: Database,
        batches: BatchRepository,
        settings: Settings,
    ) -> None:
        self.db = db
        self.batches = batches
        self.settings = settings

    @staticmethod
    def _unique_ids(item_ids: list[str]) -> list[str]:
        unique = list(dict.fromkeys(item_ids))
        if not unique:
            raise ValueError("at least one batch item must be selected")
        return unique

    def _preview(
        self,
        connection: sqlite3.Connection,
        batch_id: str,
        item_ids: list[str],
    ) -> BatchStartPreview:
        unique_ids = self._unique_ids(item_ids)
        self.settings.assert_budget_profile()
        placeholders = ",".join("?" for _ in unique_ids)
        rows = connection.execute(
            f"""SELECT bi.id,bi.match_status,b.import_type,p.sku_normalized,
               p.analysis_status,
               p.confirmed_at,COUNT(pi.id) AS image_count
               FROM batch_items bi
               JOIN batches b ON b.id=bi.batch_id
               LEFT JOIN products p ON p.id=bi.product_id
               LEFT JOIN product_images pi ON pi.product_id=p.id
               WHERE bi.batch_id=? AND bi.id IN ({placeholders})
               GROUP BY bi.id""",
            (batch_id, *unique_ids),
        ).fetchall()
        if len(rows) != len(unique_ids):
            raise ValueError("selected batch item was not found")
        for row in rows:
            if row["match_status"] not in {"ready", "matched_auto", "matched_manual"}:
                raise ValueError("selected item match is not ready")
            quick_manual = (
                row["import_type"] == "product_selection"
                and row["match_status"] == "matched_manual"
            )
            if not quick_manual and row["sku_normalized"] is None:
                raise ValueError("selected item has no concrete SKU")
            if row["analysis_status"] != "confirmed" or row["confirmed_at"] is None:
                raise ValueError("selected item product is not confirmed")
            if int(row["image_count"] or 0) < 1:
                raise ValueError("selected item product has no image")
        per_item = self.settings.estimated_run_cost_cny
        total = round(len(unique_ids) * per_item, 2)
        return BatchStartPreview(
            selected_count=len(unique_ids),
            estimated_cost_per_item=per_item,
            estimated_total_cost=total,
            concurrency_limit=self.settings.default_batch_concurrency,
        )

    def preview(self, batch_id: str, item_ids: list[str]) -> BatchStartPreview:
        with self.db.connect() as connection:
            return self._preview(connection, batch_id, item_ids)

    def eligible_item_ids(self, batch_id: str) -> list[str]:
        with self.db.connect() as connection:
            rows = connection.execute(
                """SELECT bi.id FROM batch_items bi
                   JOIN batches b ON b.id=bi.batch_id
                   JOIN products p ON p.id=bi.product_id
                   WHERE bi.batch_id=?
                     AND bi.match_status IN ('ready','matched_auto','matched_manual')
                     AND p.analysis_status='confirmed'
                     AND p.confirmed_at IS NOT NULL
                     AND (
                         p.sku_normalized IS NOT NULL
                         OR (
                             b.import_type='product_selection'
                             AND bi.match_status='matched_manual'
                         )
                     )
                     AND EXISTS(
                         SELECT 1 FROM product_images pi WHERE pi.product_id=p.id
                     )
                   ORDER BY bi.rowid""",
                (batch_id,),
            ).fetchall()
        return [str(row["id"]) for row in rows]

    def confirm(
        self,
        batch_id: str,
        item_ids: list[str],
        budget_limit: float,
    ) -> BatchStartPreview:
        if not isfinite(budget_limit) or budget_limit <= 0:
            raise ValueError("batch budget must be a positive number")
        unique_ids = self._unique_ids(item_ids)
        with self.db.transaction() as connection:
            preview = self._preview(connection, batch_id, unique_ids)
            if budget_limit < preview.estimated_total_cost:
                raise ValueError("batch budget is below the current estimate")
            batch = connection.execute(
                "SELECT status FROM batches WHERE id=?", (batch_id,)
            ).fetchone()
            if batch is None:
                raise ValueError("batch not found")
            if batch["status"] in {
                "running",
                "paused",
                "completed",
                "partially_failed",
                "failed",
            }:
                selected = connection.execute(
                    "SELECT id FROM batch_items WHERE batch_id=? AND selected=1",
                    (batch_id,),
                ).fetchall()
                if {str(row["id"]) for row in selected} != set(unique_ids):
                    raise ValueError("batch selection cannot change after start")
            placeholders = ",".join("?" for _ in unique_ids)
            connection.execute(
                "UPDATE batch_items SET selected=0 WHERE batch_id=? AND run_id IS NULL",
                (batch_id,),
            )
            connection.execute(
                f"""UPDATE batch_items SET selected=1,updated_at=?
                    WHERE batch_id=? AND id IN ({placeholders})""",
                (now(), batch_id, *unique_ids),
            )
            changed = connection.execute(
                """UPDATE batches SET estimated_cost_per_item=?,estimated_total_cost=?,
                   budget_limit=?,concurrency_limit=?,updated_at=? WHERE id=?""",
                (
                    preview.estimated_cost_per_item,
                    preview.estimated_total_cost,
                    budget_limit,
                    preview.concurrency_limit,
                    now(),
                    batch_id,
                ),
            ).rowcount
            if changed != 1:
                raise ValueError("batch not found")
        return preview
