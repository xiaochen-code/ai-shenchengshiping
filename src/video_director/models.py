from pydantic import BaseModel, ConfigDict, Field, model_validator


class ProductAnalysis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: str = Field(min_length=1)
    use_cases: list[str] = Field(min_length=1)
    shape_and_structure: list[str] = Field(min_length=1)
    colors_and_materials: list[str] = Field(min_length=1)
    brand_text: list[str]
    identifying_parts: list[str] = Field(min_length=1)
    allowed_selling_points: list[str] = Field(min_length=1)
    forbidden_claims: list[str]
    appearance_lock: str = Field(min_length=20)


class CreativePlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pain_points: list[str] = Field(min_length=1)
    selling_points: list[str] = Field(min_length=1)
    theme: str = Field(min_length=1)
    plot: str = Field(min_length=1)
    protagonist: str = Field(min_length=1)
    locations: list[str] = Field(min_length=1)
    film_style: str = Field(min_length=1)


class Shot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    number: int = Field(ge=1)
    start_seconds: float = Field(ge=0)
    end_seconds: float = Field(gt=0)
    framing: str
    action: str
    camera_move: str
    lighting: str
    dialogue_ms_my: str
    sound: str
    asset_aliases: list[str]


class Storyboard(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total_duration: int = 15
    shots: list[Shot] = Field(min_length=3, max_length=12)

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
        product_shots = [shot.number for shot in ordered if "@参考产品图" in shot.asset_aliases]
        if not product_shots or min(product_shots) != 3:
            raise ValueError("product must first appear in shot 3")
        return self
