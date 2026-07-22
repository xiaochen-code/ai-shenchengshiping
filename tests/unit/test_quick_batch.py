from pathlib import Path

import pytest
from pydantic import SecretStr

from video_director.config import Settings
from video_director.db import Database
from video_director.quick_batch import QuickBatchService, QuickBatchValidationError


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        openai_api_key=SecretStr("x"),
        ark_api_key=SecretStr("y"),
        _env_file=None,
    )


@pytest.fixture
def database(tmp_path: Path) -> Database:
    value = Database(tmp_path / "app.db")
    value.migrate()
    return value


@pytest.fixture
def product_factory(database: Database):
    created = 0

    def create(mutation: str = "confirmed") -> str:
        nonlocal created
        created += 1
        product_id = f"product-{created}"
        with database.transaction() as connection:
            connection.execute(
                """INSERT INTO product_families(
                   id,name,name_normalized,created_at,updated_at
                   ) VALUES(?,?,?,?,?)""",
                (f"family-{created}", f"Product {created}", f"PRODUCT {created}", "now", "now"),
            )
            connection.execute(
                """INSERT INTO products(
                   id,family_id,name,sku,sku_normalized,dimension_length,
                   dimension_width,dimension_height,dimension_unit,analysis_status,
                   confirmed_at,archived_at,created_at,updated_at
                   ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    product_id,
                    f"family-{created}",
                    f"Product {created}",
                    f"SKU-{created}",
                    f"SKU-{created}",
                    25,
                    8,
                    10,
                    "cm",
                    "confirmed",
                    "now",
                    "now" if mutation == "archive" else None,
                    "now",
                    "now",
                ),
            )
            connection.execute(
                """INSERT INTO product_images(
                   id,product_id,relative_path,sort_order,mime_type,width,height,
                   size_bytes,sha256,created_at
                   ) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (
                    f"image-{created}",
                    product_id,
                    f"products/{created}/0.png",
                    0,
                    "image/png",
                    64,
                    64,
                    10,
                    f"sha-{created}",
                    "now",
                ),
            )
            if mutation == "draft":
                connection.execute(
                    "UPDATE products SET analysis_status='draft',confirmed_at=NULL WHERE id=?",
                    (product_id,),
                )
            elif mutation == "analyzed":
                connection.execute(
                    "UPDATE products SET analysis_status='analyzed',confirmed_at=NULL WHERE id=?",
                    (product_id,),
                )
            elif mutation == "remove_dimensions":
                connection.execute(
                    """UPDATE products SET dimension_length=NULL,dimension_width=NULL,
                       dimension_height=NULL,dimension_unit=NULL WHERE id=?""",
                    (product_id,),
                )
            elif mutation == "remove_images":
                connection.execute("DELETE FROM product_images WHERE product_id=?", (product_id,))
            elif mutation.startswith("invalid_dimension_"):
                column, value = {
                    "invalid_dimension_zero": ("dimension_length", 0),
                    "invalid_dimension_negative": ("dimension_width", -1),
                    "invalid_dimension_nan": ("dimension_height", float("nan")),
                    "invalid_dimension_infinity": ("dimension_height", float("inf")),
                    "invalid_dimension_empty_unit": ("dimension_unit", ""),
                    "invalid_dimension_unit": ("dimension_unit", "m"),
                }[mutation]
                connection.execute(
                    f"UPDATE products SET {column}=? WHERE id=?", (value, product_id)
                )
        return product_id

    return create


@pytest.fixture
def quick_service(database: Database, settings: Settings) -> QuickBatchService:
    return QuickBatchService(database, settings)


@pytest.fixture
def confirmed_products(product_factory) -> tuple[str, str]:
    return product_factory(), product_factory()


def test_preview_deduplicates_in_first_seen_order(quick_service, confirmed_products):
    first, second = confirmed_products

    preview = quick_service.preview([second, first, second])

    assert [product.id for product in preview.products] == [second, first]
    assert preview.selected_count == 2
    assert preview.estimated_cost_per_item == quick_service.settings.estimated_run_cost_cny
    assert preview.estimated_total_cost == round(
        2 * quick_service.settings.estimated_run_cost_cny, 2
    )
    assert preview.concurrency_limit == quick_service.settings.default_batch_concurrency


def test_preview_resolves_variant_counts_and_cost_from_video_total(
    quick_service, confirmed_products
):
    first, second = confirmed_products

    preview = quick_service.preview(
        [second, first],
        default_variant_count=2,
        per_product_variant_counts={first: 3},
    )

    assert preview.product_count == 2
    assert preview.video_count == 5
    assert preview.selected_count == 2
    assert preview.variant_counts == {second: 2, first: 3}
    assert preview.resolved_variant_counts == {second: 2, first: 3}
    assert preview.estimated_total_cost == round(
        5 * quick_service.settings.estimated_run_cost_cny, 2
    )


def test_preview_variant_counts_cannot_be_mutated(
    quick_service, confirmed_products
):
    first, second = confirmed_products
    preview = quick_service.preview(
        [first, second],
        default_variant_count=2,
        per_product_variant_counts={first: 3},
    )

    with pytest.raises(TypeError):
        preview.variant_counts[first] = 9  # type: ignore[index]
    assert preview.resolved_variant_counts == {first: 3, second: 2}


@pytest.mark.parametrize("count", [0, 11, 1.5, True])
def test_preview_rejects_invalid_default_variant_count(
    quick_service, confirmed_products, count
):
    with pytest.raises(ValueError, match="每个产品生成数量"):
        quick_service.preview(  # type: ignore[arg-type]
            [confirmed_products[0]],
            default_variant_count=count,
            per_product_variant_counts={},
        )


@pytest.mark.parametrize("count", [0, 11, 1.5, True])
def test_preview_rejects_invalid_product_variant_count(
    quick_service, confirmed_products, count
):
    product_id = confirmed_products[0]

    with pytest.raises(ValueError, match="单个产品生成数量"):
        quick_service.preview(  # type: ignore[arg-type]
            [product_id],
            default_variant_count=1,
            per_product_variant_counts={product_id: count},
        )


def test_preview_rejects_expanded_video_total_above_batch_limit(
    quick_service, product_factory
):
    product_ids = [product_factory() for _ in range(21)]

    with pytest.raises(ValueError, match="视频任务.*不能超过 200"):
        quick_service.preview(
            product_ids,
            default_variant_count=10,
            per_product_variant_counts={},
        )


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        ("archive", "已归档"),
        ("draft", "待 AI 分析"),
        ("analyzed", "待人工确认"),
        ("remove_dimensions", "待补尺寸"),
        ("remove_images", "缺少图片"),
    ],
)
def test_preview_reports_each_ineligible_product(
    quick_service, product_factory, mutation, message
):
    product_id = product_factory(mutation)

    with pytest.raises(QuickBatchValidationError) as captured:
        quick_service.preview([product_id])

    assert captured.value.issues[0].product_id == product_id
    assert message in captured.value.issues[0].reason


def test_preview_rejects_empty_and_over_limit(quick_service, confirmed_products):
    with pytest.raises(ValueError, match="请至少选择一个可生成产品"):
        quick_service.preview([])
    quick_service.settings = quick_service.settings.model_copy(
        update={"batch_max_items": 1}
    )
    with pytest.raises(ValueError, match="不能超过 1"):
        quick_service.preview(confirmed_products)


def test_preview_reports_missing_product(product_factory, quick_service):
    existing_id = product_factory()

    with pytest.raises(QuickBatchValidationError) as captured:
        quick_service.preview(["missing", existing_id])

    assert [(issue.product_id, issue.reason) for issue in captured.value.issues] == [
        ("missing", "产品不存在")
    ]


@pytest.mark.parametrize(
    "mutation",
    [
        "invalid_dimension_zero",
        "invalid_dimension_negative",
        "invalid_dimension_nan",
        "invalid_dimension_infinity",
        "invalid_dimension_empty_unit",
        "invalid_dimension_unit",
    ],
)
def test_preview_rejects_invalid_dimension_values(
    quick_service, product_factory, mutation
):
    product_id = product_factory(mutation)

    with pytest.raises(QuickBatchValidationError) as captured:
        quick_service.preview([product_id])

    assert "待补尺寸" in captured.value.issues[0].reason


def test_preview_rejects_default_concurrency_above_global(
    quick_service, confirmed_products
):
    quick_service.settings = quick_service.settings.model_copy(
        update={"global_batch_concurrency": 1, "default_batch_concurrency": 2}
    )

    with pytest.raises(ValueError, match="默认并发不能超过全局并发"):
        quick_service.preview([confirmed_products[0]])


def test_preview_rejects_unsupported_budget_profile(
    quick_service, confirmed_products
):
    quick_service.settings = quick_service.settings.model_copy(
        update={"openai_reasoning_effort": "high"}
    )

    with pytest.raises(ValueError, match="不满足 5 元预算策略"):
        quick_service.preview([confirmed_products[0]])
