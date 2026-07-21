from pathlib import Path

from video_director.batch_repos import BatchRepository
from video_director.batch_service import BatchService
from video_director.catalog import ProductDimensions
from video_director.batches import MatchDecision
from video_director.db import Database
from video_director.models import ProductAnalysis
from video_director.repos import ProductRepository

HEADERS = "任务编号,SKU,产品名称,品牌,型号,颜色,规格JSON,场景,钩子,卖点,镜头或对白要求,图片,备注\n"


class ExactOnlyMatcher:
    def __init__(self, product_id: str) -> None:
        self.product_id = product_id

    def match(self, brief):
        if brief.sku == "FAIL":
            raise OSError("qdrant unavailable")
        return MatchDecision(
            status="matched_auto",
            product_id=self.product_id,
            score=1.0,
            reason="SQL SKU精确命中",
            candidates=[],
        )


def analysis() -> ProductAnalysis:
    return ProductAnalysis(
        dimensions={"length": 25, "width": 8, "height": 10, "unit": "cm"},
        scale_constraints=["人物手持时保持约25厘米长度的真实比例"],
        category="dryer",
        use_cases=["travel"],
        shape_and_structure=["compact"],
        colors_and_materials=["pink"],
        brand_text=[],
        identifying_parts=["handle"],
        allowed_selling_points=["portable"],
        forbidden_claims=[],
        appearance_lock="Preserve the visible product identity and proportions.",
    )


def test_batch_service_isolates_match_failure_and_never_creates_runs(tmp_path: Path) -> None:
    database = Database(tmp_path / "app.db")
    database.migrate()
    products = ProductRepository(database)
    product_id = products.create("Pink Dryer", "", sku="HD-PINK-01", family_name="Dryer")
    products.set_dimensions(product_id, ProductDimensions(length=25, width=8, height=10, unit="cm"))
    products.save_analysis(product_id, analysis())
    products.confirm(product_id)
    batches = BatchRepository(database)
    service = BatchService(
        batches=batches,
        matcher=ExactOnlyMatcher(product_id),
        brief_parser=None,
        max_bytes=20_000_000,
        max_items=200,
    )
    payload = (
        HEADERS + "1,HD-PINK-01,Pink Dryer,,,,{},户外,,,,,\n" + "2,FAIL,Unknown,,,,{},室内,,,,,\n"
    ).encode("utf-8-sig")

    batch_id = service.import_and_match("brief.csv", payload)

    batch = batches.get(batch_id)
    items = batches.list_items(batch_id)
    assert batch["total_items"] == 2
    assert batch["matched_auto_count"] == 1
    assert batch["review_required_count"] == 1
    assert [item["match_status"] for item in items] == ["matched_auto", "review_required"]
    with database.connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0
