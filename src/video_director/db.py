import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path

    def _open(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=30000")
        return connection

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        connection = self._open()
        try:
            yield connection
        finally:
            connection.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        connection = self._open()
        try:
            connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _columns(self, connection: sqlite3.Connection, table: str) -> set[str]:
        return {
            str(row[1]) for row in connection.execute(f"PRAGMA table_info({table})")
        }

    def _migrate_product_catalog(self, connection: sqlite3.Connection) -> None:
        additions = {
            "family_id": "TEXT REFERENCES product_families(id)",
            "sku": "TEXT",
            "sku_normalized": "TEXT",
            "model_number": "TEXT NOT NULL DEFAULT ''",
            "color": "TEXT NOT NULL DEFAULT ''",
            "variant_attributes_json": "TEXT NOT NULL DEFAULT '{}'",
            "index_status": "TEXT NOT NULL DEFAULT 'pending'",
            "dimension_length": "REAL",
            "dimension_width": "REAL",
            "dimension_height": "REAL",
            "dimension_unit": "TEXT",
            "dimension_profile": "TEXT NOT NULL DEFAULT 'standard'",
            "dimension_labels_json": "TEXT NOT NULL DEFAULT '[\"\u957f\",\"\u5bbd\",\"\u9ad8\"]'",
            "dimension_notes": "TEXT NOT NULL DEFAULT ''",
            "archived_at": "TEXT",
        }
        columns = self._columns(connection, "products")
        for name, declaration in additions.items():
            if name not in columns:
                connection.execute(
                    f"ALTER TABLE products ADD COLUMN {name} {declaration}"
                )

        rows = connection.execute(
            "SELECT id,name,created_at,updated_at FROM products "
            "WHERE family_id IS NULL"
        ).fetchall()
        for row in rows:
            normalized = " ".join(str(row["name"]).strip().upper().split())
            family = connection.execute(
                "SELECT id FROM product_families "
                "WHERE name_normalized=? AND brand_normalized=''",
                (normalized,),
            ).fetchone()
            if family is None:
                family_id = f"legacy-{row['id']}"
                connection.execute(
                    """INSERT INTO product_families(
                       id,name,name_normalized,brand,brand_normalized,
                       created_at,updated_at
                       ) VALUES(?,?,?,?,?,?,?)""",
                    (
                        family_id,
                        row["name"],
                        normalized,
                        "",
                        "",
                        row["created_at"],
                        row["updated_at"],
                    ),
                )
            else:
                family_id = str(family["id"])
            connection.execute(
                "UPDATE products SET family_id=? WHERE id=?",
                (family_id, row["id"]),
            )

        connection.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS ux_products_sku_normalized "
            "ON products(sku_normalized) WHERE sku_normalized IS NOT NULL"
        )
        connection.execute(
            """DELETE FROM product_images WHERE rowid NOT IN (
               SELECT MIN(rowid) FROM product_images GROUP BY product_id,sha256
               )"""
        )
        connection.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS ux_product_images_product_sha "
            "ON product_images(product_id,sha256)"
        )

    def _migrate_batch_orchestration(self, connection: sqlite3.Connection) -> None:
        batch_additions = {
            "estimated_cost_per_item": "REAL NOT NULL DEFAULT 0",
            "estimated_total_cost": "REAL NOT NULL DEFAULT 0",
            "budget_limit": "REAL",
            "concurrency_limit": "INTEGER NOT NULL DEFAULT 2",
            "quick_start_key": "TEXT",
            "quick_request_sha256": "TEXT",
            "last_scheduled_at": "TEXT",
            "started_at": "TEXT",
            "paused_at": "TEXT",
            "completed_at": "TEXT",
        }
        item_additions = {
            "selected": "INTEGER NOT NULL DEFAULT 0",
            "generation_status": "TEXT NOT NULL DEFAULT 'not_started'",
            "run_id": "TEXT REFERENCES runs(id)",
            "generation_error_code": "TEXT",
            "generation_error_message": "TEXT",
        }
        for name, declaration in batch_additions.items():
            if name not in self._columns(connection, "batches"):
                connection.execute(f"ALTER TABLE batches ADD COLUMN {name} {declaration}")
        for name, declaration in item_additions.items():
            if name not in self._columns(connection, "batch_items"):
                connection.execute(f"ALTER TABLE batch_items ADD COLUMN {name} {declaration}")
        connection.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS ux_batch_items_run_id "
            "ON batch_items(run_id) WHERE run_id IS NOT NULL"
        )
        connection.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS ux_batches_quick_start_key "
            "ON batches(quick_start_key) WHERE quick_start_key IS NOT NULL"
        )

    def _migrate_generation_controls(self, connection: sqlite3.Connection) -> None:
        additions = {
            "runs": {
                "character_prompt": "TEXT NOT NULL DEFAULT ''",
                "fixed_scene_prompt": "TEXT NOT NULL DEFAULT ''",
                "edit_later_at": "TEXT",
            },
            "batches": {
                "consecutive_failure_count": "INTEGER NOT NULL DEFAULT 0",
                "auto_paused_at": "TEXT",
                "auto_pause_reason": "TEXT",
            },
            "batch_items": {
                "terminal_counted_at": "TEXT",
            },
        }
        for table, columns in additions.items():
            for name, declaration in columns.items():
                if name not in self._columns(connection, table):
                    connection.execute(
                        f"ALTER TABLE {table} ADD COLUMN {name} {declaration}"
                    )

    def migrate(self) -> None:
        with self.connect() as connection:
            connection.executescript(
                Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
            )
            self._migrate_product_catalog(connection)
            self._migrate_batch_orchestration(connection)
            self._migrate_generation_controls(connection)
            connection.commit()
