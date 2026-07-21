from pathlib import Path

import pytest
from pydantic import SecretStr

from video_director.batch_budget import BatchBudgetService
from video_director.batch_repos import BatchRepository
from video_director.batches import NormalizedBrief
from video_director.config import Settings
from video_director.db import Database


def settings(tmp_path: Path, **overrides: object) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        openai_api_key=SecretStr("x"),
        ark_api_key=SecretStr("y"),
        _env_file=None,
        **overrides,
    )


def ready_item(
    database: Database,
    batches: BatchRepository,
    batch_id: str,
    *,
    status: str = "ready",
    confirmed: bool = True,
    image_count: int = 1,
    has_sku: bool = True,
) -> str:
    item_id = batches.add_item(
        batch_id,
        NormalizedBrief(
            source_locator=f"row:{len(batches.list_items(batch_id)) + 2}",
            source_excerpt="brief",
            raw_fields={},
        ),
    )
    suffix = item_id[:8]
    with database.transaction() as connection:
        connection.execute(
            """INSERT INTO product_families(
               id,name,name_normalized,created_at,updated_at
               ) VALUES(?,?,?,?,?)""",
            (f"family-{suffix}", "Product", f"PRODUCT-{suffix}", "now", "now"),
        )
        connection.execute(
            """INSERT INTO products(
               id,family_id,name,sku,sku_normalized,dimension_length,
               dimension_width,dimension_height,dimension_unit,analysis_status,
               confirmed_at,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                f"product-{suffix}",
                f"family-{suffix}",
                "Product",
                f"SKU-{suffix}" if has_sku else None,
                f"SKU-{suffix}" if has_sku else None,
                25,
                8,
                10,
                "cm",
                "confirmed" if confirmed else "analyzed",
                "now" if confirmed else None,
                "now",
                "now",
            ),
        )
        for index in range(image_count):
            connection.execute(
                """INSERT INTO product_images(
                   id,product_id,relative_path,sort_order,mime_type,width,height,
                   size_bytes,sha256,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (
                    f"image-{suffix}-{index}",
                    f"product-{suffix}",
                    f"products/{suffix}/{index}.png",
                    index,
                    "image/png",
                    64,
                    64,
                    10,
                    f"sha-{suffix}-{index}",
                    "now",
                ),
            )
        connection.execute(
            "UPDATE batch_items SET match_status=?,product_id=? WHERE id=?",
            (status, f"product-{suffix}", item_id),
        )
    return item_id


@pytest.mark.parametrize(
    ("item_options", "message"),
    [
        ({"image_count": 0}, "image"),
        ({"confirmed": False}, "confirmed"),
        ({"status": "review_required"}, "match"),
        ({"has_sku": False}, "SKU"),
    ],
)
def test_preview_rejects_ineligible_items(
    tmp_path: Path,
    item_options: dict[str, object],
    message: str,
) -> None:
    database = Database(tmp_path / "app.db")
    database.migrate()
    batches = BatchRepository(database)
    batch_id = batches.create("brief.csv", "hash", "csv")
    item_id = ready_item(database, batches, batch_id, **item_options)

    with pytest.raises(ValueError, match=message):
        BatchBudgetService(database, batches, settings(tmp_path)).preview(
            batch_id, [item_id]
        )


def test_preview_requires_a_nonempty_selection(tmp_path: Path) -> None:
    database = Database(tmp_path / "app.db")
    database.migrate()
    batches = BatchRepository(database)
    batch_id = batches.create("brief.csv", "hash", "csv")

    with pytest.raises(ValueError, match="selected"):
        BatchBudgetService(database, batches, settings(tmp_path)).preview(batch_id, [])


def test_manual_match_without_sku_is_eligible_and_previewable(tmp_path: Path) -> None:
    database = Database(tmp_path / "app.db")
    database.migrate()
    batches = BatchRepository(database)
    batch_id = batches.create("manual repair", "hash", "product_selection")
    item_id = ready_item(
        database,
        batches,
        batch_id,
        status="matched_manual",
        has_sku=False,
    )
    service = BatchBudgetService(database, batches, settings(tmp_path))

    assert service.eligible_item_ids(batch_id) == [item_id]
    assert service.preview(batch_id, [item_id]).selected_count == 1


def test_manual_match_without_sku_is_rejected_for_file_batch(tmp_path: Path) -> None:
    database = Database(tmp_path / "app.db")
    database.migrate()
    batches = BatchRepository(database)
    batch_id = batches.create("manual repair", "hash", "csv")
    item_id = ready_item(
        database,
        batches,
        batch_id,
        status="matched_manual",
        has_sku=False,
    )
    service = BatchBudgetService(database, batches, settings(tmp_path))

    assert service.eligible_item_ids(batch_id) == []
    with pytest.raises(ValueError, match="concrete SKU"):
        service.preview(batch_id, [item_id])


def test_confirm_calculates_exact_current_total_and_rejects_low_budget(
    tmp_path: Path,
) -> None:
    database = Database(tmp_path / "app.db")
    database.migrate()
    batches = BatchRepository(database)
    batch_id = batches.create("brief.csv", "hash", "csv")
    item_ids = [
        ready_item(database, batches, batch_id),
        ready_item(database, batches, batch_id),
    ]
    app_settings = settings(tmp_path)
    service = BatchBudgetService(database, batches, app_settings)

    preview = service.preview(batch_id, item_ids)
    assert preview.selected_count == 2
    assert preview.estimated_cost_per_item == app_settings.estimated_run_cost_cny
    assert preview.estimated_total_cost == round(
        2 * app_settings.estimated_run_cost_cny, 2
    )
    with pytest.raises(ValueError, match="budget"):
        service.confirm(batch_id, item_ids, preview.estimated_total_cost - 0.01)

    confirmed = service.confirm(batch_id, item_ids, preview.estimated_total_cost)
    assert confirmed == preview
    batch = batches.get(batch_id)
    assert batch["budget_limit"] == preview.estimated_total_cost
    assert all(item["selected"] == 1 for item in batches.list_items(batch_id))


def test_preview_enforces_the_locked_per_run_budget_profile(tmp_path: Path) -> None:
    database = Database(tmp_path / "app.db")
    database.migrate()
    batches = BatchRepository(database)
    batch_id = batches.create("brief.csv", "hash", "csv")
    item_id = ready_item(database, batches, batch_id)
    service = BatchBudgetService(
        database,
        batches,
        settings(tmp_path, seedance_resolution="1080p"),
    )

    with pytest.raises(ValueError, match="预算策略"):
        service.preview(batch_id, [item_id])
