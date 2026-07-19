import json
import unicodedata
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from video_director.batches import MatchCandidate, MatchDecision, NormalizedBrief
from video_director.product_index import ProductVectorIndex, VectorHit
from video_director.repos import ProductRepository


class EvidenceScore(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: str
    score: float = Field(ge=0, le=1)
    evidence: list[str]
    reason: str


class EvidenceReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scores: list[EvidenceScore] = Field(max_length=5)


class EvidenceReviewer(Protocol):
    def review(
        self, brief: NormalizedBrief, candidates: list[dict[str, object]]
    ) -> EvidenceReview: ...


class StructuredProvider(Protocol):
    def structured(
        self,
        schema_type: type[BaseModel],
        instructions: str,
        text: str,
        image_paths: list[Path],
    ) -> BaseModel: ...


class LlmEvidenceReviewer:
    def __init__(self, provider: StructuredProvider) -> None:
        self.provider = provider

    def review(
        self, brief: NormalizedBrief, candidates: list[dict[str, object]]
    ) -> EvidenceReview:
        candidate_evidence = [
            {
                "product_id": candidate["id"],
                "sku": candidate["sku"],
                "name": candidate["name"],
                "brand": candidate["family_brand"],
                "model_number": candidate["model_number"],
                "color": candidate["color"],
                "variant_attributes": json.loads(
                    str(candidate["variant_attributes_json"])
                ),
            }
            for candidate in candidates[:5]
        ]
        result = self.provider.structured(
            EvidenceReview,
            "只比较给定候选与原始证据。不得返回候选外产品，score 必须在 0 到 1。",
            json.dumps(
                {"brief": brief.model_dump(), "candidates": candidate_evidence},
                ensure_ascii=False,
                sort_keys=True,
            ),
            [],
        )
        if not isinstance(result, EvidenceReview):
            raise ValueError("evidence reviewer returned an invalid schema")
        return result


class SearchIndex(Protocol):
    def search(self, text: str, limit: int = 5) -> list[VectorHit]: ...


def _norm(value: object) -> str:
    return " ".join(unicodedata.normalize("NFKC", str(value)).strip().casefold().split())


class ProductMatcher:
    def __init__(
        self,
        products: ProductRepository,
        index: SearchIndex | ProductVectorIndex,
        reviewer: EvidenceReviewer,
        auto_threshold: float = 0.90,
        review_threshold: float = 0.65,
    ) -> None:
        self.products = products
        self.index = index
        self.reviewer = reviewer
        self.auto_threshold = auto_threshold
        self.review_threshold = review_threshold

    @staticmethod
    def _conflicts(brief: NormalizedBrief, record: dict[str, object]) -> list[str]:
        conflicts: list[str] = []
        comparisons = (
            ("品牌", brief.brand, record["family_brand"]),
            ("型号", brief.model_number, record["model_number"]),
            ("颜色", brief.color, record["color"]),
        )
        for label, requested, actual in comparisons:
            if requested and actual and _norm(requested) != _norm(actual):
                conflicts.append(f"{label}冲突")
        attributes = json.loads(str(record["variant_attributes_json"]))
        for key, value in brief.specifications.items():
            if key in attributes and _norm(value) != _norm(attributes[key]):
                conflicts.append(f"规格冲突:{key}")
        return conflicts

    @staticmethod
    def _attribute_score(brief: NormalizedBrief, record: dict[str, object]) -> float:
        comparisons: list[bool] = []
        for requested, actual in (
            (brief.brand, record["family_brand"]),
            (brief.model_number, record["model_number"]),
            (brief.color, record["color"]),
        ):
            if requested:
                comparisons.append(bool(actual) and _norm(requested) == _norm(actual))
        attributes = json.loads(str(record["variant_attributes_json"]))
        comparisons.extend(
            key in attributes and _norm(value) == _norm(attributes[key])
            for key, value in brief.specifications.items()
        )
        return sum(comparisons) / len(comparisons) if comparisons else 0.0

    @staticmethod
    def _query(brief: NormalizedBrief) -> str:
        values = [
            brief.product_name, brief.brand, brief.model_number, brief.color,
            *[f"{key}:{value}" for key, value in sorted(brief.specifications.items())],
            brief.source_excerpt,
        ]
        return " | ".join(value for value in values if value)

    def _record(self, product_id: str) -> dict[str, object] | None:
        return self.products.index_record(product_id)

    def match(self, brief: NormalizedBrief) -> MatchDecision:
        if brief.sku:
            exact = self.products.find_by_identifier(brief.sku)
            record = self._record(str(exact["id"])) if exact is not None else None
            if record is not None:
                conflicts = self._conflicts(brief, record)
                candidate = MatchCandidate(
                    product_id=str(record["id"]), sku=str(record["sku"]), score=1.0,
                    conflicts=conflicts, evidence=["SQL SKU/别名精确命中"],
                )
                return MatchDecision(
                    status="review_required" if conflicts else "matched_auto",
                    product_id=str(record["id"]), score=1.0,
                    reason="；".join(conflicts) if conflicts else "SQL SKU/别名精确命中",
                    candidates=[candidate],
                )

        hits = self.index.search(self._query(brief), limit=5)
        hydrated: list[tuple[VectorHit, dict[str, object], list[str]]] = []
        conflict_candidates: list[MatchCandidate] = []
        for hit in hits[:5]:
            record = self._record(hit.product_id)
            if record is None:
                continue
            conflicts = self._conflicts(brief, record)
            if conflicts:
                conflict_candidates.append(MatchCandidate(
                    product_id=hit.product_id, sku=str(record["sku"]), score=hit.score,
                    conflicts=conflicts, evidence=[],
                ))
            else:
                hydrated.append((hit, record, conflicts))
        if not hydrated:
            return MatchDecision(
                status="unmatched", product_id=None, score=0.0,
                reason="没有无硬冲突的候选", candidates=conflict_candidates[:5],
            )

        review = self.reviewer.review(brief, [record for _, record, _ in hydrated])
        allowed = {str(record["id"]) for _, record, _ in hydrated}
        if any(score.product_id not in allowed for score in review.scores):
            raise ValueError("evidence reviewer returned an unknown product")
        evidence_by_id = {score.product_id: score for score in review.scores}
        candidates: list[MatchCandidate] = []
        for hit, record, _ in hydrated:
            evidence = evidence_by_id.get(hit.product_id)
            evidence_score = evidence.score if evidence is not None else 0.0
            score = round(
                hit.score * 0.45
                + self._attribute_score(brief, record) * 0.35
                + evidence_score * 0.20,
                6,
            )
            candidates.append(MatchCandidate(
                product_id=hit.product_id, sku=str(record["sku"]), score=score,
                conflicts=[], evidence=evidence.evidence if evidence is not None else [],
            ))
        candidates.sort(key=lambda candidate: candidate.score, reverse=True)
        best = candidates[0]
        if best.score >= self.auto_threshold:
            status = "matched_auto"
        elif best.score >= self.review_threshold:
            status = "review_required"
        else:
            status = "unmatched"
        return MatchDecision(
            status=status,
            product_id=best.product_id if status != "unmatched" else None,
            score=best.score,
            reason=evidence_by_id.get(best.product_id).reason if best.product_id in evidence_by_id else "候选证据不足",
            candidates=(candidates + conflict_candidates)[:5],
        )
