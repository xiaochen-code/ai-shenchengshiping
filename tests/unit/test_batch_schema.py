import sqlite3
from pathlib import Path

import pytest

from video_director.batch_repos import BatchRepository
from video_director.batches import MatchDecision, NormalizedBrief
from video_director.db import Database
from video_director.repos import ProductRepository


def repositories(tmp_path: Path) -> tuple[BatchRepository, ProductRepository]:
    database = Database(tmp_path / "app.db")
    database.migrate()
    database.migrate()
    return BatchRepository(database), ProductRepository(database)


def brief() -> NormalizedBrief:
    return NormalizedBrief(
        source_locator="row:2",
        source_excerpt="SKU HD-PINK-01",
        raw_fields={"SKU": "HD-PINK-01"},
        sku="HD-PINK-01",
        creative_request="户外便携场景",
    )


def test_batch_item_content_identity_is_unique(tmp_path: Path) -> None:
    batches, _ = repositories(tmp_path)
    batch_id = batches.create("brief.csv", "source-hash", "standard_csv")
    item_id = batches.add_item(batch_id, brief())

    assert batches.get_item(item_id)["source_locator"] == "row:2"
    with pytest.raises(sqlite3.IntegrityError):
        batches.add_item(batch_id, brief())


def test_manual_review_records_actor_reason_and_product(tmp_path: Path) -> None:
    batches, products = repositories(tmp_path)
    product_id = products.create(
        "Pink Dryer", "", sku="HD-PINK-01", family_name="Dryer"
    )
    with products.db.transaction() as connection:
        connection.execute(
            "UPDATE products SET analysis_json='{}',analysis_status='confirmed',"
            "confirmed_at='now' WHERE id=?",
            (product_id,),
        )
    batch_id = batches.create("brief.csv", "source-hash", "standard_csv")
    item_id = batches.add_item(batch_id, brief())
    batches.save_match(
        item_id,
        MatchDecision(
            status="review_required",
            product_id=product_id,
            score=0.8,
            reason="候选需要人工确认",
            candidates=[],
        ),
    )

    batches.review(item_id, product_id, "小陈", "已核对型号和颜色")

    item = batches.get_item(item_id)
    assert item["match_status"] == "ready"
    assert item["reviewed_by"] == "小陈"
    assert item["review_reason"] == "已核对型号和颜色"
