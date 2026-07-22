import csv
import json
from io import BytesIO, StringIO
from pathlib import Path

from openpyxl import Workbook, load_workbook
from pydantic import ValidationError

from video_director.catalog import CatalogImportIssue, CatalogRow
from video_director.dimension_profiles import parse_dimension_selection

HEADERS = (
    "SKU", "产品名称", "系列", "品牌", "型号", "颜色", "规格JSON",
    "长度", "宽度", "高度", "尺寸单位",
    "尺寸类型", "尺寸名称1", "尺寸名称2", "尺寸名称3", "尺寸说明",
    "系列共用卖点", "系列禁用声明", "别名", "图片", "产品备注",
)
SIMPLE_HEADERS = (
    "SKU", "产品名称", "图片", "长度", "宽度", "高度", "尺寸单位", "尺寸类型",
    "尺寸名称1", "尺寸名称2", "尺寸名称3", "尺寸说明",
)
REQUIRED_HEADERS = frozenset({"SKU", "产品名称"})


def _split(value: object) -> list[str]:
    normalized = str(value or "").replace("；", "|").replace(";", "|")
    return [part.strip() for part in normalized.split("|") if part.strip()]


def _row(source_row: int, values: dict[str, object]) -> CatalogRow:
    attributes = json.loads(str(values.get("规格JSON") or "{}").strip())
    if not isinstance(attributes, dict) or not all(
        isinstance(key, str) and isinstance(value, str)
        for key, value in attributes.items()
    ):
        raise ValueError("规格JSON必须是字符串键值对象")
    raw_dimensions = [values.get("长度"), values.get("宽度"), values.get("高度"), values.get("尺寸单位")]
    dimensions = None
    dimension_profile = str(values.get("尺寸类型") or "standard").strip()
    dimension_labels = ["长", "宽", "高"]
    dimension_notes = str(values.get("尺寸说明") or "").strip()
    if any(value not in (None, "") for value in raw_dimensions):
        selection = parse_dimension_selection({
            "dimension_profile": dimension_profile,
            "dimension_value_1": values.get("长度"),
            "dimension_value_2": values.get("宽度"),
            "dimension_value_3": values.get("高度"),
            "dimension_unit": values.get("尺寸单位"),
            "dimension_label_1": values.get("尺寸名称1"),
            "dimension_label_2": values.get("尺寸名称2"),
            "dimension_label_3": values.get("尺寸名称3"),
            "dimension_notes": dimension_notes,
        })
        dimensions = selection.dimensions
        dimension_profile = selection.profile
        dimension_labels = list(selection.labels)
    return CatalogRow(
        source_row=source_row,
        sku=str(values.get("SKU") or "").strip(),
        product_name=str(values.get("产品名称") or "").strip(),
        family_name=str(values.get("系列") or values.get("产品名称") or "").strip(),
        brand=str(values.get("品牌") or "").strip(),
        model_number=str(values.get("型号") or "").strip(),
        color=str(values.get("颜色") or "").strip(),
        dimensions=dimensions,
        dimension_profile=dimension_profile,
        dimension_labels=dimension_labels,
        dimension_notes=dimension_notes,
        variant_attributes=attributes,
        family_selling_points=_split(values.get("系列共用卖点")),
        family_forbidden_claims=_split(values.get("系列禁用声明")),
        aliases=_split(values.get("别名")),
        image_refs=_split(values.get("图片")),
        user_notes=str(values.get("产品备注") or "").strip(),
    )


def validate_catalog_headers(headers: list[str]) -> None:
    if not headers or any(not header for header in headers):
        raise ValueError("产品目录包含空白表头")
    duplicates = sorted({header for header in headers if headers.count(header) > 1})
    if duplicates:
        raise ValueError(f"产品目录包含重复表头: {' | '.join(duplicates)}")
    unknown = sorted(set(headers) - set(HEADERS))
    if unknown:
        raise ValueError(f"产品目录包含未知表头: {' | '.join(unknown)}")
    missing = sorted(REQUIRED_HEADERS - set(headers))
    if missing:
        raise ValueError(f"产品目录缺少必填表头: {' | '.join(missing)}")


def parse_catalog_file(
    filename: str, payload: bytes, max_bytes: int, max_rows: int
) -> tuple[list[CatalogRow], list[CatalogImportIssue]]:
    if len(payload) > max_bytes:
        raise ValueError("产品目录文件超过大小上限")
    suffix = Path(filename).suffix.lower()
    if suffix == ".csv":
        reader = csv.DictReader(StringIO(payload.decode("utf-8-sig")))
        headers = [str(value or "").strip() for value in (reader.fieldnames or [])]
        records = list(reader)
    elif suffix == ".xlsx":
        sheet = load_workbook(BytesIO(payload), read_only=True, data_only=True).active
        raw = list(sheet.iter_rows(values_only=True))
        if not raw:
            raise ValueError("产品目录为空")
        headers = [str(value or "").strip() for value in raw[0]]
        records = [dict(zip(headers, values, strict=False)) for values in raw[1:]]
    else:
        raise ValueError("只支持 .csv 和 .xlsx 产品目录")
    validate_catalog_headers(headers)
    if len(records) > max_rows:
        raise ValueError("产品目录行数超过上限")
    rows: list[CatalogRow] = []
    issues: list[CatalogImportIssue] = []
    for source_row, values in enumerate(records, 2):
        try:
            rows.append(_row(source_row, values))
        except (ValueError, json.JSONDecodeError, ValidationError) as error:
            issues.append(
                CatalogImportIssue(
                    source_row=source_row, code="invalid_row", message=str(error)
                )
            )
    return rows, issues


def _add_guidance(workbook: Workbook, rows: list[tuple[str, str]]) -> None:
    guide = workbook.create_sheet("说明")
    guide.append(["字段", "填写说明"])
    for field, message in rows:
        guide.append([field, message])


def _build_template(headers: tuple[str, ...], sample: tuple[str, ...]) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "产品目录"
    sheet.append(headers)
    sheet.append(sample)
    _add_guidance(
        workbook,
        [
            ("SKU", "必填；每个产品的唯一编号"),
            ("产品名称", "必填；系列留空时自动使用产品名称"),
            ("图片", "填写 ZIP 内文件名或公开 HTTPS 地址；文件名需同时上传 ZIP"),
            ("规格JSON", "可选；留空按空规格处理"),
            ("长度/宽度/高度/尺寸单位", "AI 分析前必填；单位仅支持 mm 或 cm"),
        ],
    )
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def build_simple_catalog_template() -> bytes:
    return _build_template(
        SIMPLE_HEADERS,
        (
            "HD-PINK-01", "粉色吹风机", "HD-PINK-01__01.png",
            "25", "8", "10", "cm", "standard", "", "", "", "",
        ),
    )


def build_catalog_template() -> bytes:
    return _build_template(
        HEADERS,
        (
            "HD-PINK-01", "粉色吹风机", "便携吹风机", "ORIGO", "HD01",
            "粉色", '{"voltage":"220V"}', 25, 8, 10, "cm",
            "standard", "", "", "", "",
            "便携", "禁止编造功率",
            "PINK-DRYER", "HD-PINK-01__01.png", "禁止编造未提供参数",
        ),
    )
