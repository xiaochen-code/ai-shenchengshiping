import pytest

from video_director.models import ProductAnalysis
from video_director.product_review import (
    format_product_analysis_json,
    parse_product_analysis_json,
    parse_product_review,
)


def valid_review_form(**changes):
    values = {
        "product_name": "B3 不锈钢食品容器",
        "category": "不锈钢食品容器",
        "use_cases": "收纳食物\n盛放点心\n收纳食物",
        "shape_and_structure": "圆形盒体\n分离式上盖",
        "colors_and_materials": "银色不锈钢",
        "brand_text": "B3",
        "identifying_parts": "上盖\n圆形盒体",
        "allowed_selling_points": "分离式上盖\n适合日常收纳",
        "forbidden_claims": "不得声称完全密封",
        "appearance_lock": "保持银色圆形盒体、分离式上盖以及原始外观比例完全一致。",
        "dimension_profile": "round",
        "dimension_value_1": "10",
        "dimension_value_2": "5",
        "dimension_unit": "cm",
        "dimension_notes": "",
    }
    return values | changes


def test_review_builds_chinese_scale_constraint():
    review = parse_product_review(valid_review_form())

    assert review.product_name == "B3 不锈钢食品容器"
    assert review.analysis.category == "不锈钢食品容器"
    assert review.analysis.use_cases == ["收纳食物", "盛放点心"]
    assert review.analysis.scale_constraints == [
        "圆形产品：直径 10 cm，高度 5 cm；人物手持和场景比例必须遵守该尺寸。"
    ]
    assert review.analysis.dimensions == review.dimension_selection.dimensions


@pytest.mark.parametrize(
    ("field", "message"),
    [
        ("product_name", "产品名称不能为空"),
        ("use_cases", "使用场景/用途至少填写一项"),
        ("shape_and_structure", "外观与结构至少填写一项"),
        ("colors_and_materials", "颜色与材质至少填写一项"),
        ("identifying_parts", "关键识别特征至少填写一项"),
        ("allowed_selling_points", "允许使用的卖点至少填写一项"),
    ],
)
def test_review_requires_core_fields(field, message):
    with pytest.raises(ValueError, match=message):
        parse_product_review(valid_review_form(**{field: "\n  \n"}))


def test_review_returns_valid_product_analysis():
    review = parse_product_review(valid_review_form())
    assert isinstance(review.analysis, ProductAnalysis)


def test_analysis_json_round_trips_through_chinese_field_names():
    analysis = parse_product_review(valid_review_form()).analysis

    displayed = format_product_analysis_json(analysis.model_dump_json())
    restored = parse_product_analysis_json(displayed)

    assert '"产品尺寸"' in displayed
    assert '"产品类别"' in displayed
    assert '"category"' not in displayed
    assert restored == analysis


def test_analysis_json_still_accepts_legacy_english_keys():
    analysis = parse_product_review(valid_review_form()).analysis

    assert parse_product_analysis_json(analysis.model_dump_json()) == analysis
