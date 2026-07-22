import pytest

from video_director.dimension_profiles import parse_dimension_selection


@pytest.mark.parametrize(
    ("profile", "values", "labels", "expanded"),
    [
        ("standard", (10, 8, 5), ("长", "宽", "高"), (10, 8, 5)),
        ("round", (10, 5, None), ("直径", "直径", "高度"), (10, 10, 5)),
        ("cable", (200, 0.5, None), ("总长", "线径", "线径"), (200, 0.5, 0.5)),
        (
            "long_tool",
            (100, 25, 3),
            ("总长", "最大宽度", "最大厚度"),
            (100, 25, 3),
        ),
    ],
)
def test_dimension_profiles_expand_values(profile, values, labels, expanded):
    selection = parse_dimension_selection(
        {
            "dimension_profile": profile,
            "dimension_value_1": values[0],
            "dimension_value_2": values[1],
            "dimension_value_3": values[2],
            "dimension_unit": "cm",
            "dimension_notes": "",
        }
    )

    assert selection.labels == labels
    assert (
        selection.dimensions.length,
        selection.dimensions.width,
        selection.dimensions.height,
    ) == expanded


@pytest.mark.parametrize(
    ("profile", "expected"),
    [
        ("flat", ("长", "宽", "厚度")),
        ("bag", ("宽", "高", "厚度")),
        ("apparel", ("衣长", "胸宽", "袖长")),
    ],
)
def test_remaining_presets_have_expected_labels(profile, expected):
    selection = parse_dimension_selection(
        {
            "dimension_profile": profile,
            "dimension_value_1": 10,
            "dimension_value_2": 8,
            "dimension_value_3": 5,
            "dimension_unit": "cm",
        }
    )
    assert selection.labels == expected


def test_round_builds_chinese_summary_and_constraint():
    selection = parse_dimension_selection(
        {
            "dimension_profile": "round",
            "dimension_value_1": "10",
            "dimension_value_2": "5",
            "dimension_unit": "cm",
            "dimension_notes": "不包括把手",
        }
    )

    assert selection.summary == "圆形产品：直径 10 cm，高度 5 cm"
    assert selection.scale_constraint == (
        "圆形产品：直径 10 cm，高度 5 cm；不包括把手；"
        "人物手持和场景比例必须遵守该尺寸。"
    )


def test_custom_accepts_three_unique_labels():
    selection = parse_dimension_selection(
        {
            "dimension_profile": "custom",
            "dimension_label_1": "外径",
            "dimension_label_2": "内径",
            "dimension_label_3": "深度",
            "dimension_value_1": 12,
            "dimension_value_2": 10,
            "dimension_value_3": 4,
            "dimension_unit": "cm",
        }
    )

    assert selection.labels == ("外径", "内径", "深度")
    assert selection.summary == "自定义尺寸：外径 12 cm，内径 10 cm，深度 4 cm"


def test_custom_rejects_duplicate_labels():
    with pytest.raises(ValueError, match="尺寸名称不能重复"):
        parse_dimension_selection(
            {
                "dimension_profile": "custom",
                "dimension_label_1": "长度",
                "dimension_label_2": "长度",
                "dimension_label_3": "厚度",
                "dimension_value_1": 1,
                "dimension_value_2": 2,
                "dimension_value_3": 3,
                "dimension_unit": "cm",
            }
        )


@pytest.mark.parametrize(
    "changes",
    [
        {"dimension_profile": "unknown"},
        {"dimension_value_1": 0},
        {"dimension_value_2": "nan"},
        {"dimension_unit": "inch"},
    ],
)
def test_dimension_selection_rejects_invalid_values(changes):
    values = {
        "dimension_profile": "standard",
        "dimension_value_1": 10,
        "dimension_value_2": 8,
        "dimension_value_3": 5,
        "dimension_unit": "cm",
    }
    with pytest.raises(ValueError):
        parse_dimension_selection(values | changes)
