from pathlib import Path

from video_director.batches import NormalizedBrief
from video_director.db import Database
from video_director.catalog import ProductDimensions
from video_director.models import ProductAnalysis
from video_director.product_index import VectorHit
from video_director.product_matcher import EvidenceReview, EvidenceScore, ProductMatcher
from video_director.repos import ProductRepository


class FakeIndex:
    def __init__(self, hits: list[VectorHit]) -> None:
        self.hits = hits
        self.calls = 0

    def search(self, text: str, limit: int = 5) -> list[VectorHit]:
        self.calls += 1
        return self.hits[:limit]


class FakeReviewer:
    def __init__(self, score: float) -> None:
        self.score = score
        self.calls = 0

    def review(self, brief, candidates):
        self.calls += 1
        return EvidenceReview(
            scores=[
                EvidenceScore(
                    product_id=str(candidate["id"]),
                    score=self.score,
                    evidence=["字段一致"],
                    reason="证据支持",
                )
                for candidate in candidates
            ]
        )


def analysis() -> ProductAnalysis:
    return ProductAnalysis(
        dimensions={"length": 25, "width": 8, "height": 10, "unit": "cm"},
        scale_constraints=["人物手持时保持约25厘米长度的真实比例"],
        category="dryer",
        use_cases=["travel"],
        shape_and_structure=["compact"],
        colors_and_materials=["pink"],
        brand_text=["ORIGO"],
        identifying_parts=["handle"],
        allowed_selling_points=["portable"],
        forbidden_claims=[],
        appearance_lock="Preserve the visible product identity and proportions.",
    )


def setup_product(tmp_path: Path) -> tuple[ProductRepository, str]:
    database = Database(tmp_path / "app.db")
    database.migrate()
    products = ProductRepository(database)
    product_id = products.create(
        "Pink Dryer",
        "",
        sku="HD-PINK-01",
        family_name="Dryer",
        brand="ORIGO",
        model_number="HD01",
        color="Pink",
        variant_attributes={"voltage": "220V"},
    )
    products.replace_aliases(product_id, ["PINK-DRYER"])
    products.set_dimensions(product_id, ProductDimensions(length=25, width=8, height=10, unit="cm"))
    products.save_analysis(product_id, analysis())
    products.confirm(product_id)
    return products, product_id


def brief(**changes) -> NormalizedBrief:
    values = dict(
        source_locator="row:2",
        source_excerpt="dryer",
        raw_fields={},
        sku="HD-PINK-01",
        product_name="Pink Dryer",
        brand="ORIGO",
        model_number="HD01",
        color="Pink",
        specifications={"voltage": "220V"},
        creative_request="户外",
    )
    return NormalizedBrief.model_validate(values | changes)


def test_exact_sku_and_alias_bypass_vector_and_reviewer(tmp_path: Path) -> None:
    products, product_id = setup_product(tmp_path)
    index = FakeIndex([])
    reviewer = FakeReviewer(0.0)
    matcher = ProductMatcher(products, index, reviewer)
    sku = matcher.match(brief())
    alias = matcher.match(brief(sku="PINK DRYER"))
    assert sku.product_id == alias.product_id == product_id
    assert sku.status == "matched_auto" and sku.score == 1.0
    assert index.calls == reviewer.calls == 0


def test_exact_identifier_hard_conflict_cannot_auto_match(tmp_path: Path) -> None:
    products, _ = setup_product(tmp_path)
    decision = ProductMatcher(products, FakeIndex([]), FakeReviewer(1.0)).match(brief(color="Blue"))
    assert decision.status == "review_required"
    assert "颜色冲突" in decision.candidates[0].conflicts


def test_semantic_score_boundaries_are_exact(tmp_path: Path) -> None:
    products, product_id = setup_product(tmp_path)
    auto = ProductMatcher(
        products, FakeIndex([VectorHit(product_id, 1.0)]), FakeReviewer(0.5)
    ).match(brief(sku=""))
    review = ProductMatcher(
        products, FakeIndex([VectorHit(product_id, 0.6)]), FakeReviewer(0.5)
    ).match(brief(sku=""))
    unmatched = ProductMatcher(
        products, FakeIndex([VectorHit(product_id, 0.1)]), FakeReviewer(0.0)
    ).match(brief(sku="", brand="", model_number="", color="", specifications={}))
    assert auto.score == 0.9 and auto.status == "matched_auto"
    assert 0.65 <= review.score < 0.9 and review.status == "review_required"
    assert unmatched.score < 0.65 and unmatched.status == "unmatched"
