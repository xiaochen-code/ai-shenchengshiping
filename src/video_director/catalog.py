import re
import unicodedata
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


def normalize_identifier(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).strip().upper()
    return re.sub(r"[\s_\-]+", "", normalized)


class ProductDimensions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    length: float = Field(gt=0, allow_inf_nan=False)
    width: float = Field(gt=0, allow_inf_nan=False)
    height: float = Field(gt=0, allow_inf_nan=False)
    unit: Literal["mm", "cm"]


class CatalogRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_row: int = Field(ge=2)
    sku: str = Field(min_length=1, max_length=128)
    product_name: str = Field(min_length=1, max_length=240)
    family_name: str = Field(min_length=1, max_length=240)
    brand: str = Field(default="", max_length=120)
    model_number: str = Field(default="", max_length=120)
    color: str = Field(default="", max_length=120)
    dimensions: ProductDimensions | None = None
    dimension_profile: Literal[
        "standard", "round", "long_tool", "flat", "bag", "apparel", "cable", "custom"
    ] = "standard"
    dimension_labels: list[str] = Field(default_factory=lambda: ["长", "宽", "高"], min_length=3, max_length=3)
    dimension_notes: str = Field(default="", max_length=1000)
    variant_attributes: dict[str, str] = Field(default_factory=dict)
    family_selling_points: list[str] = Field(default_factory=list)
    family_forbidden_claims: list[str] = Field(default_factory=list)
    aliases: list[str] = Field(default_factory=list)
    image_refs: list[str] = Field(default_factory=list)
    user_notes: str = Field(default="", max_length=4000)

    @field_validator("sku")
    @classmethod
    def sku_must_normalize(cls, value: str) -> str:
        if not normalize_identifier(value):
            raise ValueError("SKU is empty after normalization")
        return value.strip()


class CatalogImportIssue(BaseModel):
    source_row: int
    code: str
    message: str


class CatalogImportItem(BaseModel):
    source_row: int
    sku: str
    product_id: str | None = None
    status: Literal["created", "updated", "invalid", "missing_images"]
    message: str = ""


class CatalogImportReport(BaseModel):
    import_id: str
    created: int = 0
    updated: int = 0
    missing_images: int = 0
    invalid: int = 0
    items: list[CatalogImportItem] = Field(default_factory=list)
    issues: list[CatalogImportIssue] = Field(default_factory=list)
