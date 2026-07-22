import json
from pathlib import Path

import pytest

from video_director.catalog import CatalogRow, normalize_identifier
from video_director.db import Database
from video_director.dimension_profiles import parse_dimension_selection
from video_director.repos import ProductRepository


def repository(tmp_path: Path) -> ProductRepository:
    database = Database(tmp_path / "app.db")
    database.migrate()
    return ProductRepository(database, tmp_path)


def row(**changes) -> CatalogRow:
    values = {
        "source_row": 2,
        "sku": "HD-PINK-01",
        "product_name": "Portable Dryer Pink",
        "family_name": "Portable Dryer",
        "brand": "ORIGO",
        "model_number": "HD01",
        "color": "Pink",
        "variant_attributes": {"voltage": "220V"},
        "family_selling_points": ["便携"],
        "family_forbidden_claims": ["禁止编造功率"],
        "aliases": ["PINK DRYER 01"],
        "image_refs": [],
        "user_notes": "Do not invent wattage",
    }
    return CatalogRow.model_validate(values | changes)


def test_identifier_normalization_is_stable() -> None:
    assert normalize_identifier(" hd＿pink-01 ") == "HDPINK01"


def test_catalog_row_dimension_profile_defaults_are_backward_compatible() -> None:
    product = row()

    assert product.dimension_profile == "standard"
    assert product.dimension_labels == ["长", "宽", "高"]
    assert product.dimension_notes == ""


def test_database_has_dimension_profile_columns(tmp_path: Path) -> None:
    database = Database(tmp_path / "app.db")
    database.migrate()

    with database.connect() as connection:
        columns = {str(item["name"]) for item in connection.execute("PRAGMA table_info(products)")}
        defaults = connection.execute(
            "SELECT dimension_profile,dimension_labels_json,dimension_notes "
            "FROM products LIMIT 1"
        ).fetchone()

    assert {"dimension_profile", "dimension_labels_json", "dimension_notes"} <= columns
    assert defaults is None


def test_catalog_upsert_is_idempotent_and_snapshot_contains_sku(
    tmp_path: Path,
) -> None:
    products = repository(tmp_path)
    product_id, created = products.upsert_catalog_product(row())
    second_id, second_created = products.upsert_catalog_product(row(color="Rose Pink"))
    product = products.get(product_id)

    assert created is True
    assert second_created is False
    assert second_id == product_id
    assert product["color"] == "Rose Pink"
    assert json.loads(str(product["variant_attributes_json"])) == {"voltage": "220V"}


def test_alias_cannot_point_to_two_products(tmp_path: Path) -> None:
    products = repository(tmp_path)
    first, _ = products.upsert_catalog_product(row())
    second, _ = products.upsert_catalog_product(row(sku="HD-RED-01", color="Red", aliases=[]))
    products.replace_aliases(first, ["DRYER-ONE"])
    with pytest.raises(ValueError, match="alias already belongs"):
        products.replace_aliases(second, ["DRYER ONE"])


def test_alias_and_sku_share_one_identifier_namespace(tmp_path: Path) -> None:
    products = repository(tmp_path)
    first, _ = products.upsert_catalog_product(row())
    second, _ = products.upsert_catalog_product(row(sku="HD-RED-01", color="Red", aliases=[]))
    with pytest.raises(ValueError, match="identifier already belongs"):
        products.replace_aliases(second, ["HD-PINK-01"])
    with pytest.raises(ValueError, match="identifier already belongs"):
        products.upsert_catalog_product(row(sku="PINK-DRYER-01", aliases=["RED DRYER"]))


def test_confirmed_snapshot_contains_variant_and_family_identity(tmp_path: Path) -> None:
    products = repository(tmp_path)
    product_id, _ = products.upsert_catalog_product(row())
    with products.db.transaction() as connection:
        connection.execute(
            "UPDATE products SET analysis_json='{}',analysis_status='confirmed',"
            "confirmed_at='now',dimension_length=25,dimension_width=8,"
            "dimension_height=10,dimension_unit='cm' WHERE id=?",
            (product_id,),
        )

    snapshot = products.snapshot(product_id)

    assert snapshot["sku"] == "HD-PINK-01"
    assert snapshot["family"]["brand"] == "ORIGO"
    assert snapshot["variant_attributes"] == {"voltage": "220V"}


def test_snapshot_contains_dimension_semantics(tmp_path: Path) -> None:
    products = repository(tmp_path)
    product_id, _ = products.upsert_catalog_product(row())
    products.set_dimension_selection(
        product_id,
        parse_dimension_selection(
            {
                "dimension_profile": "round",
                "dimension_value_1": 10,
                "dimension_value_2": 5,
                "dimension_unit": "cm",
                "dimension_notes": "不包括把手",
            }
        ),
    )
    with products.db.transaction() as connection:
        connection.execute(
            "UPDATE products SET analysis_json='{}',analysis_status='confirmed',"
            "confirmed_at='now' WHERE id=?",
            (product_id,),
        )

    snapshot = products.snapshot(product_id)

    assert snapshot["dimension_profile"] == "round"
    assert snapshot["dimension_labels"] == ["直径", "直径", "高度"]
    assert snapshot["dimension_notes"] == "不包括把手"
    assert snapshot["dimension_summary"] == "圆形产品：直径 10 cm，高度 5 cm"


def test_family_fact_change_invalidates_confirmed_siblings(tmp_path: Path) -> None:
    products = repository(tmp_path)
    first_id, _ = products.upsert_catalog_product(row())
    with products.db.transaction() as connection:
        connection.execute(
            "UPDATE products SET analysis_json='{}',analysis_status='confirmed',"
            "confirmed_at='now' WHERE id=?",
            (first_id,),
        )

    products.upsert_catalog_product(
        row(
            sku="HD-RED-01",
            color="Red",
            aliases=[],
            family_selling_points=["便携", "低噪"],
        )
    )

    assert products.get(first_id)["confirmed_at"] is None


def test_identical_reimport_preserves_confirmation(tmp_path: Path) -> None:
    products = repository(tmp_path)
    product_id, _ = products.upsert_catalog_product(row())
    with products.db.transaction() as connection:
        connection.execute(
            "UPDATE products SET analysis_json='{}',analysis_status='confirmed',"
            "confirmed_at='now' WHERE id=?",
            (product_id,),
        )

    products.upsert_catalog_product(row())

    assert products.get(product_id)["confirmed_at"] == "now"
