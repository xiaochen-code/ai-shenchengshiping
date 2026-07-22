from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class NormalizedBrief(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_locator: str = Field(min_length=1)
    source_excerpt: str = Field(min_length=1)
    raw_fields: dict[str, object]
    sku: str = ""
    product_name: str = ""
    brand: str = ""
    model_number: str = ""
    color: str = ""
    specifications: dict[str, str] = Field(default_factory=dict)
    creative_request: str = ""
    character_prompt: str = ""
    fixed_scene_prompt: str = ""


class BatchParseIssue(BaseModel):
    source_locator: str
    code: str
    message: str


class SourceChunk(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_locator: str
    text: str = Field(min_length=1)


class MatchCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: str
    sku: str | None
    score: float = Field(ge=0, le=1)
    conflicts: list[str] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list)


class MatchDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["matched_auto", "review_required", "unmatched"]
    product_id: str | None
    score: float = Field(ge=0, le=1)
    reason: str
    candidates: list[MatchCandidate] = Field(max_length=5)
