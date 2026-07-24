import json
from collections.abc import Mapping
from dataclasses import dataclass

from pydantic import ValidationError

from video_director.dimension_profiles import DimensionSelection, parse_dimension_selection
from video_director.models import ProductAnalysis


_ANALYSIS_FIELDS_ZH = {
    "dimensions": "产品尺寸",
    "scale_constraints": "尺寸与比例约束",
    "category": "产品类别",
    "use_cases": "使用场景/用途",
    "shape_and_structure": "外观与结构",
    "colors_and_materials": "颜色与材质",
    "brand_text": "品牌和可见文字",
    "identifying_parts": "关键识别特征",
    "allowed_selling_points": "允许使用的卖点",
    "forbidden_claims": "禁止使用的宣称",
    "appearance_lock": "产品外观锁定",
}

_DIMENSION_FIELDS_ZH = {
    "length": "长",
    "width": "宽",
    "height": "高",
    "unit": "单位",
}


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


def format_product_analysis_json(analysis_json: str) -> str:
    """Render the stored analysis as editable Chinese-key JSON."""
    analysis = ProductAnalysis.model_validate_json(analysis_json)
    data = analysis.model_dump(mode="json")
    dimensions = data["dimensions"]
    translated = {
        _ANALYSIS_FIELDS_ZH[key]: (
            {_DIMENSION_FIELDS_ZH[item]: value for item, value in dimensions.items()}
            if key == "dimensions"
            else data[key]
        )
        for key in _ANALYSIS_FIELDS_ZH
    }
    return json.dumps(translated, ensure_ascii=False, indent=2)


def parse_product_analysis_json(value: str) -> ProductAnalysis:
    """Accept the Chinese review JSON while retaining legacy English-key compatibility."""
    try:
        data = json.loads(value)
    except json.JSONDecodeError as error:
        raise ValueError("产品分析 JSON 格式无效") from error
    if not isinstance(data, dict):
        raise ValueError("产品分析 JSON 必须是对象")

    chinese_keys = set(_ANALYSIS_FIELDS_ZH.values())
    if set(data) & chinese_keys:
        if set(data) != chinese_keys:
            raise ValueError("产品分析 JSON 的中文字段不完整")
        dimensions = data["产品尺寸"]
        if not isinstance(dimensions, dict) or set(dimensions) != set(
            _DIMENSION_FIELDS_ZH.values()
        ):
            raise ValueError("产品尺寸 JSON 字段不完整")
        reverse_dimensions = {value: key for key, value in _DIMENSION_FIELDS_ZH.items()}
        reverse_fields = {value: key for key, value in _ANALYSIS_FIELDS_ZH.items()}
        payload = {
            reverse_fields[key]: (
                {reverse_dimensions[item]: item_value for item, item_value in value.items()}
                if key == "产品尺寸"
                else value
            )
            for key, value in data.items()
        }
    else:
        payload = data
    try:
        return ProductAnalysis.model_validate(payload)
    except ValidationError as error:
        raise ValueError("产品分析 JSON 内容无效") from error
