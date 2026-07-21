import sqlite3
from pathlib import Path

from video_director.db import Database


def create_legacy_database(path: Path) -> None:
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        CREATE TABLE products (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            user_notes TEXT NOT NULL DEFAULT '',
            analysis_json TEXT,
            analysis_status TEXT NOT NULL DEFAULT 'draft',
            confirmed_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        INSERT INTO products(id,name,user_notes,created_at,updated_at)
        VALUES('legacy-product','Pink Dryer','', '2026-07-19', '2026-07-19');
        """
    )
    connection.commit()
    connection.close()


def test_migrate_backfills_family_without_inventing_sku(tmp_path: Path) -> None:
    path = tmp_path / "app.db"
    create_legacy_database(path)

    database = Database(path)
    database.migrate()
    database.migrate()

    with database.connect() as connection:
        product = connection.execute(
            "SELECT family_id,sku,sku_normalized,dimension_length,dimension_width,"
            "dimension_height,dimension_unit,archived_at FROM products "
            "WHERE id='legacy-product'"
        ).fetchone()
        family = connection.execute(
            "SELECT name FROM product_families WHERE id=?", (product["family_id"],)
        ).fetchone()
    assert product["sku"] is None
    assert product["sku_normalized"] is None
    assert product["dimension_length"] is None
    assert product["dimension_width"] is None
    assert product["dimension_height"] is None
    assert product["dimension_unit"] is None
    assert product["archived_at"] is None
    assert family["name"] == "Pink Dryer"


def test_catalog_indexes_reject_duplicate_normalized_sku(tmp_path: Path) -> None:
    database = Database(tmp_path / "app.db")
    database.migrate()
    with database.transaction() as connection:
        family_id = "family"
        connection.execute(
            "INSERT INTO product_families("
            "id,name,name_normalized,brand,brand_normalized,created_at,updated_at"
            ") VALUES(?,?,?,?,?,?,?)",
            (family_id, "Dryer", "DRYER", "", "", "now", "now"),
        )
        connection.execute(
            "INSERT INTO products("
            "id,family_id,name,sku,sku_normalized,user_notes,created_at,updated_at"
            ") VALUES(?,?,?,?,?,?,?,?)",
            ("one", family_id, "One", "HD-01", "HD01", "", "now", "now"),
        )
        try:
            connection.execute(
                "INSERT INTO products("
                "id,family_id,name,sku,sku_normalized,user_notes,created_at,updated_at"
                ") VALUES(?,?,?,?,?,?,?,?)",
                ("two", family_id, "Two", "HD 01", "HD01", "", "now", "now"),
            )
        except sqlite3.IntegrityError:
            pass
        else:
            raise AssertionError("duplicate normalized SKU was accepted")
