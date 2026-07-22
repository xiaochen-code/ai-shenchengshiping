from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from video_director.catalog import ProductDimensions


class ProductAnalysis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dimensions: ProductDimensions
    scale_constraints: list[str] = Field(min_length=1)
    category: str = Field(min_length=1)
    use_cases: list[str] = Field(min_length=1)
    shape_and_structure: list[str] = Field(min_length=1)
    colors_and_materials: list[str] = Field(min_length=1)
    brand_text: list[str]
    identifying_parts: list[str] = Field(min_length=1)
    allowed_selling_points: list[str] = Field(min_length=1)
    forbidden_claims: list[str]
    appearance_lock: str = Field(min_length=20)


class ShotOutline(BaseModel):
    model_config = ConfigDict(extra="forbid")

    number: int = Field(ge=1, le=8)
    visual: str = Field(min_length=1)
    dialogue_ms_my: str
    selling_point: str = Field(min_length=1)


class CreativePlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hook: str = Field(min_length=1)
    usage_scenario: str = Field(min_length=1)
    pain_points: list[str] = Field(min_length=1)
    selling_points: list[str] = Field(min_length=1)
    theme: str = Field(min_length=1)
    plot: str = Field(min_length=1)
    protagonist: str = Field(min_length=1)
    locations: list[str] = Field(min_length=1)
    film_style: str = Field(min_length=1)
    camera_language: str = Field(min_length=1)
    lighting: str = Field(min_length=1)
    color_palette: str = Field(min_length=1)
    composition: str = Field(min_length=1)
    shot_count: Literal[8]
    output_format: str = Field(min_length=1)
    shot_outline: list[ShotOutline] = Field(min_length=8, max_length=8)

    @model_validator(mode="after")
    def validate_outline(self) -> "CreativePlan":
        if [item.number for item in self.shot_outline] != list(range(1, 9)):
            raise ValueError("shot outline numbers must be 1 through 8")
        return self


class Shot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    number: int = Field(ge=1)
    start_seconds: float = Field(ge=0)
    end_seconds: float = Field(gt=0)
    scene: str
    framing: str
    action: str
    camera_move: str
    camera_rhythm: str
    lighting: str
    dialogue_ms_my: str
    dialogue_zh: str
    sound: str
    selling_point: str
    transition: str
    asset_aliases: list[str]


class StoryboardDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total_duration: Literal[15]
    shots: list[Shot] = Field(min_length=8, max_length=8)


class Storyboard(StoryboardDraft):
    @model_validator(mode="after")
    def validate_story(self) -> "Storyboard":
        ordered = sorted(self.shots, key=lambda shot: shot.number)
        if self.total_duration != 15:
            raise ValueError("storyboard must be 15 seconds")
        if [shot.number for shot in ordered] != list(range(1, len(ordered) + 1)):
            raise ValueError("shot numbers must be contiguous")
        if ordered[0].start_seconds != 0 or ordered[-1].end_seconds != 15:
            raise ValueError("storyboard must cover exactly 15 seconds")
        if any(
            first.end_seconds != second.start_seconds for first, second in zip(ordered, ordered[1:])
        ):
            raise ValueError("shots must be contiguous")
        product_shots = [shot.number for shot in ordered if "@产品图" in shot.asset_aliases]
        if not product_shots or min(product_shots) != 3:
            raise ValueError("product must first appear in shot 3")
        return self


def normalize_storyboard(draft: StoryboardDraft) -> Storyboard:
    """Turn provider output into a contiguous, policy-compliant storyboard locally."""

    ordered = sorted(draft.shots, key=lambda shot: (shot.start_seconds, shot.number))
    durations = [max(shot.end_seconds - shot.start_seconds, 0.1) for shot in ordered]
    duration_scale = 15 / sum(durations)
    cursor = 0.0
    normalized: list[Shot] = []
    for index, (shot, duration) in enumerate(zip(ordered, durations), 1):
        start = cursor
        end = 15.0 if index == len(ordered) else round(start + duration * duration_scale, 3)
        has_product = any(
            alias in {"@产品图", "@参考产品图"} for alias in shot.asset_aliases
        )
        aliases = [
            alias
            for alias in shot.asset_aliases
            if alias not in {"@产品图", "@参考产品图"}
        ]
        if index >= 3 and has_product:
            aliases.append("@产品图")
        if index == 3 and "@产品图" not in aliases:
            aliases.append("@产品图")
        normalized.append(
            Shot(
                **(
                    shot.model_dump()
                    | {
                        "number": index,
                        "start_seconds": start,
                        "end_seconds": end,
                        "asset_aliases": aliases,
                    }
                )
            )
        )
        cursor = end
    return Storyboard(total_duration=15, shots=normalized)
