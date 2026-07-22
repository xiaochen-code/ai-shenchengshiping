from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from video_director.catalog import ProductDimensions

DimensionProfileName = Literal[
    "standard", "round", "long_tool", "flat", "bag", "apparel", "cable", "custom"
]


@dataclass(frozen=True, slots=True)
class DimensionPreset:
    title: str
    input_labels: tuple[str, ...]
    stored_labels: tuple[str, str, str]
    note: str


DIMENSION_PRESETS: dict[str, DimensionPreset] = {
    "standard": DimensionPreset("标准长宽高", ("长", "宽", "高"), ("长", "宽", "高"), "最大外形尺寸"),
    "round": DimensionPreset("圆形产品", ("直径", "高度"), ("直径", "直径", "高度"), "前两项均为直径"),
    "long_tool": DimensionPreset(
        "长柄工具",
        ("总长", "最大宽度", "最大厚度"),
        ("总长", "最大宽度", "最大厚度"),
        "总长包含手柄和工作端",
    ),
    "flat": DimensionPreset("扁平产品", ("长", "宽", "厚度"), ("长", "宽", "厚度"), "薄片或扁平产品"),
    "bag": DimensionPreset("包袋", ("宽", "高", "厚度"), ("宽", "高", "厚度"), "包袋最大外形尺寸"),
    "apparel": DimensionPreset("服装", ("衣长", "胸宽", "袖长"), ("衣长", "胸宽", "袖长"), "服装平铺测量"),
    "cable": DimensionPreset("线材", ("总长", "线径"), ("总长", "线径", "线径"), "后两项均为线径"),
    "custom": DimensionPreset("自定义尺寸", (), ("尺寸1", "尺寸2", "尺寸3"), ""),
}


def _number(value: object, label: str) -> float:
    try:
        result = float(str(value).strip())
    except (TypeError, ValueError) as error:
        raise ValueError(f"尺寸“{label}”必须是正数") from error
    if not math.isfinite(result) or result <= 0:
        raise ValueError(f"尺寸“{label}”必须是正数")
    return result


def _display_number(value: float) -> str:
    return f"{value:g}"


@dataclass(frozen=True, slots=True)
class DimensionSelection:
    profile: DimensionProfileName
    labels: tuple[str, str, str]
    dimensions: ProductDimensions
    notes: str = ""

    @property
    def summary(self) -> str:
        title = DIMENSION_PRESETS[self.profile].title
        pairs: list[tuple[str, float]] = []
        for label, value in zip(
            self.labels,
            (self.dimensions.length, self.dimensions.width, self.dimensions.height),
            strict=True,
        ):
            if pairs and pairs[-1] == (label, value):
                continue
            pairs.append((label, value))
        values = "，".join(
            f"{label} {_display_number(value)} {self.dimensions.unit}" for label, value in pairs
        )
        return f"{title}：{values}"

    @property
    def scale_constraint(self) -> str:
        notes = self.notes.strip().strip("；。")
        suffix = f"；{notes}" if notes else ""
        return f"{self.summary}{suffix}；人物手持和场景比例必须遵守该尺寸。"


def parse_dimension_selection(data: Mapping[str, object]) -> DimensionSelection:
    profile = str(data.get("dimension_profile") or "standard").strip()
    if profile not in DIMENSION_PRESETS:
        raise ValueError("不支持的尺寸类型")
    unit = str(data.get("dimension_unit") or "").strip().lower()
    if unit not in {"mm", "cm"}:
        raise ValueError("尺寸单位仅支持 cm 或 mm")

    preset = DIMENSION_PRESETS[profile]
    if profile == "custom":
        labels = tuple(
            str(data.get(f"dimension_label_{index}") or "").strip() for index in range(1, 4)
        )
        if any(not label for label in labels):
            raise ValueError("自定义尺寸必须填写三个尺寸名称")
        if len(set(labels)) != 3:
            raise ValueError("自定义尺寸名称不能重复")
    else:
        labels = preset.stored_labels

    first = _number(data.get("dimension_value_1"), preset.input_labels[0] if preset.input_labels else labels[0])
    second = _number(data.get("dimension_value_2"), preset.input_labels[1] if preset.input_labels else labels[1])
    if profile == "round":
        values = (first, first, second)
    elif profile == "cable":
        values = (first, second, second)
    else:
        third_label = preset.input_labels[2] if preset.input_labels else labels[2]
        values = (first, second, _number(data.get("dimension_value_3"), third_label))

    dimensions = ProductDimensions(
        length=values[0], width=values[1], height=values[2], unit=unit
    )
    return DimensionSelection(
        profile=profile,  # type: ignore[arg-type]
        labels=labels,  # type: ignore[arg-type]
        dimensions=dimensions,
        notes=str(data.get("dimension_notes") or "").strip(),
    )


def selection_from_stored(
    dimensions: ProductDimensions,
    profile: str = "standard",
    labels: tuple[str, str, str] = ("长", "宽", "高"),
    notes: str = "",
) -> DimensionSelection:
    normalized_profile = profile if profile in DIMENSION_PRESETS else "standard"
    normalized_labels = labels if len(labels) == 3 else ("长", "宽", "高")
    return DimensionSelection(
        profile=normalized_profile,  # type: ignore[arg-type]
        labels=normalized_labels,
        dimensions=dimensions,
        notes=notes,
    )
