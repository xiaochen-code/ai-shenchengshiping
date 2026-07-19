import hashlib
from pathlib import Path
from typing import Protocol

from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse

from video_director.batch_files import extract_brief_chunks, parse_standard_briefs
from video_director.batch_repos import BatchRepository
from video_director.batches import MatchDecision, NormalizedBrief
from video_director.brief_parser import BriefParser
from video_director.providers.errors import TransientProviderError


class Matcher(Protocol):
    def match(self, brief: NormalizedBrief) -> MatchDecision: ...


class BatchService:
    def __init__(
        self,
        batches: BatchRepository,
        matcher: Matcher,
        brief_parser: BriefParser | None,
        max_bytes: int,
        max_items: int,
    ) -> None:
        self.batches = batches
        self.matcher = matcher
        self.brief_parser = brief_parser
        self.max_bytes = max_bytes
        self.max_items = max_items

    def _parse(self, filename: str, payload: bytes):
        suffix = Path(filename).suffix.lower()
        if suffix == ".csv":
            return parse_standard_briefs(
                filename, payload, self.max_bytes, self.max_items
            )
        if suffix == ".xlsx":
            try:
                return parse_standard_briefs(
                    filename, payload, self.max_bytes, self.max_items
                )
            except ValueError as error:
                if "表头" not in str(error):
                    raise
        if self.brief_parser is None:
            raise ValueError("free-form brief parser is not configured")
        return self.brief_parser.parse(
            extract_brief_chunks(filename, payload, self.max_bytes)
        )

    def import_and_match(self, filename: str, payload: bytes) -> str:
        source_hash = hashlib.sha256(payload).hexdigest()
        suffix = Path(filename).suffix.lower().lstrip(".")
        batch_id = self.batches.create(filename, source_hash, suffix)
        briefs, issues = self._parse(filename, payload)
        if len(briefs) > self.max_items:
            raise ValueError(f"视频需求条目不能超过 {self.max_items} 条")
        for issue in issues:
            self.batches.add_issue(
                batch_id, issue.source_locator, issue.message
            )
        dependency_errors = (
            OSError,
            ValueError,
            TransientProviderError,
            UnexpectedResponse,
            ResponseHandlingException,
        )
        for brief in briefs:
            item_id = self.batches.add_item(batch_id, brief)
            try:
                decision = self.matcher.match(brief)
            except dependency_errors as error:
                decision = MatchDecision(
                    status="review_required",
                    product_id=None,
                    score=0.0,
                    reason=f"语义匹配暂不可用: {error}",
                    candidates=[],
                )
            self.batches.save_match(item_id, decision)
        self.batches.recompute_counts(batch_id)
        return batch_id

    def rematch_item(self, item_id: str) -> MatchDecision:
        item = self.batches.get_item(item_id)
        brief = NormalizedBrief.model_validate_json(str(item["normalized_json"]))
        decision = self.matcher.match(brief)
        self.batches.save_match(item_id, decision)
        self.batches.recompute_counts(str(item["batch_id"]))
        return decision
