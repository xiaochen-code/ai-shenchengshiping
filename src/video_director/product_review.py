from collections.abc import Mapping
from dataclasses import dataclass

from pydantic import ValidationError

from video_director.dimension_profiles import DimensionSelection, parse_dimension_selection
from video_director.models import ProductAnalysis


@dataclass(frozen=True, slots=True)
class ProductReview:
    product_name: str
    dimension_selection: DimensionSelection
    analysis: ProductAnalysis


def _text(data: Mapping[str, object], key: str) -> str:
    return str(data.get(key) or "").strip()


def _lines(data: Mapping[str, object], key: str, label: str, *, required: bool) -> list[str]:
    values = list(dict.fromkeys(line.strip() for line in _text(data, key).splitlines() if line.strip()))
    if required and not values:
        raise ValueError(f"{label}至少填写一项")
    return values


def parse_product_review(data: Mapping[str, object]) -> ProductReview:
    product_name = _text(data, "product_name")
    if not product_name:
        raise ValueError("产品名称不能为空")
    if len(product_name) > 240:
        raise ValueError("产品名称不能超过 240 个字符")
    category = _text(data, "category")
    if not category:
        raise ValueError("产品类别不能为空")
    appearance_lock = _text(data, "appearance_lock")
    if len(appearance_lock) < 20:
        raise ValueError("产品外观锁定说明至少填写 20 个字符")

    selection = parse_dimension_selection(data)
    try:
        analysis = ProductAnalysis(
            dimensions=selection.dimensions,
            scale_constraints=[selection.scale_constraint],
            category=category,
            use_cases=_lines(data, "use_cases", "使用场景/用途", required=True),
            shape_and_structure=_lines(
                data, "shape_and_structure", "外观与结构", required=True
            ),
            colors_and_materials=_lines(
                data, "colors_and_materials", "颜色与材质", required=True
            ),
            brand_text=_lines(data, "brand_text", "品牌和可见文字", required=False),
            identifying_parts=_lines(
                data, "identifying_parts", "关键识别特征", required=True
            ),
            allowed_selling_points=_lines(
                data, "allowed_selling_points", "允许使用的卖点", required=True
            ),
            forbidden_claims=_lines(
                data, "forbidden_claims", "禁止使用的宣称", required=False
            ),
            appearance_lock=appearance_lock,
        )
    except ValidationError as error:
        raise ValueError("产品资料格式无效") from error
    return ProductReview(product_name, selection, analysis)
