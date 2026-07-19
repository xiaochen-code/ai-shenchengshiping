from pathlib import Path
from typing import Protocol, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from video_director.batches import (
    BatchParseIssue,
    NormalizedBrief,
    SourceChunk,
)

SchemaT = TypeVar("SchemaT", bound=BaseModel)


class StructuredProvider(Protocol):
    def structured(
        self,
        schema_type: type[SchemaT],
        instructions: str,
        text: str,
        image_paths: list[Path],
    ) -> SchemaT: ...


class ParsedBriefItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_locator: str
    source_excerpt: str = Field(min_length=1)
    sku: str = ""
    product_name: str = ""
    brand: str = ""
    model_number: str = ""
    color: str = ""
    specifications: dict[str, str] = Field(default_factory=dict)
    creative_request: str = ""


class BriefParseResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ParsedBriefItem]


class BriefParser:
    def __init__(
        self, provider: StructuredProvider, max_retries: int, max_items: int
    ) -> None:
        self.provider = provider
        self.max_retries = max_retries
        self.max_items = max_items

    def parse(
        self, chunks: list[SourceChunk]
    ) -> tuple[list[NormalizedBrief], list[BatchParseIssue]]:
        briefs: list[NormalizedBrief] = []
        issues: list[BatchParseIssue] = []
        for chunk in chunks:
            error: ValueError | None = None
            for _ in range(self.max_retries + 1):
                try:
                    result = self.provider.structured(
                        BriefParseResult,
                        "只抽取输入中的视频需求；保留给定 source_locator，不补充产品事实。",
                        f"{chunk.source_locator}\n{chunk.text}",
                        [],
                    )
                    if any(
                        item.source_locator != chunk.source_locator
                        for item in result.items
                    ):
                        raise ValueError("structured output changed source locator")
                    for item in result.items:
                        briefs.append(
                            NormalizedBrief(
                                source_locator=item.source_locator,
                                source_excerpt=item.source_excerpt,
                                raw_fields={"source_text": chunk.text},
                                sku=item.sku,
                                product_name=item.product_name,
                                brand=item.brand,
                                model_number=item.model_number,
                                color=item.color,
                                specifications=item.specifications,
                                creative_request=item.creative_request,
                            )
                        )
                    break
                except ValueError as caught:
                    error = caught
            else:
                issues.append(
                    BatchParseIssue(
                        source_locator=chunk.source_locator,
                        code="structured_parse_failed",
                        message=str(error),
                    )
                )
        if len(briefs) > self.max_items:
            raise ValueError(f"视频需求条目不能超过 {self.max_items} 条")
        return briefs, issues
