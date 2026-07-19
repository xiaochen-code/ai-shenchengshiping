import csv
import json
from io import BytesIO, StringIO
from pathlib import Path

from docx import Document
from openpyxl import Workbook, load_workbook
from pydantic import ValidationError

from video_director.batches import BatchParseIssue, NormalizedBrief, SourceChunk

STANDARD_HEADERS = (
    "任务编号", "SKU", "产品名称", "品牌", "型号", "颜色", "规格JSON", "场景",
    "钩子", "卖点", "镜头或对白要求", "图片", "备注",
)


def build_batch_template() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "批量生成需求"
    sheet.append(STANDARD_HEADERS)
    sheet.append(
        (
            "TASK-001", "HD-PINK-01", "粉色吹风机", "", "", "", "",
            "户外通勤", "痛点开场", "便携", "自然马来语对白", "", "不要字幕",
        )
    )
    guide = workbook.create_sheet("说明")
    guide.append(["字段", "填写说明"])
    guide.append(["SKU", "推荐填写；优先用于精确匹配已确认产品"])
    guide.append(["规格JSON", "可选；留空按空规格处理"])
    guide.append(
        [
            "场景/钩子/卖点/镜头或对白要求/备注",
            "可选；用于组织视频创意",
        ]
    )
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def _bounded(filename: str, payload: bytes, max_bytes: int) -> str:
    if len(payload) > max_bytes:
        raise ValueError("视频需求文件超过 20 MB 上限")
    suffix = Path(filename).suffix.lower()
    if suffix not in {".csv", ".xlsx", ".docx"}:
        raise ValueError("只支持 .csv、.xlsx 和 .docx 视频需求文件")
    return suffix


def _xlsx_rows(payload: bytes) -> list[tuple[str, int, tuple[object, ...]]]:
    workbook = load_workbook(BytesIO(payload), read_only=True, data_only=True)
    return [
        (sheet.title, row_number, tuple(values))
        for sheet in workbook.worksheets
        for row_number, values in enumerate(sheet.iter_rows(values_only=True), 1)
    ]


def extract_brief_chunks(filename: str, payload: bytes, max_bytes: int) -> list[SourceChunk]:
    suffix = _bounded(filename, payload, max_bytes)
    chunks: list[SourceChunk] = []
    if suffix == ".docx":
        document = Document(BytesIO(payload))
        chunks.extend(
            SourceChunk(source_locator=f"paragraph:{index}", text=text)
            for index, paragraph in enumerate(document.paragraphs)
            if (text := paragraph.text.strip())
        )
        for table_index, table in enumerate(document.tables):
            for row_index, row in enumerate(table.rows):
                text = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
                if text:
                    chunks.append(SourceChunk(source_locator=f"table:{table_index}:row:{row_index}", text=text))
        return chunks
    if suffix == ".xlsx":
        for sheet, row_number, values in _xlsx_rows(payload):
            text = " | ".join(str(value).strip() for value in values if value not in {None, ""})
            if text:
                chunks.append(SourceChunk(source_locator=f"sheet:{sheet}:row:{row_number}", text=text))
        return chunks
    text = payload.decode("utf-8-sig")
    return [
        SourceChunk(source_locator=f"row:{index}", text=line.strip())
        for index, line in enumerate(text.splitlines(), 1)
        if line.strip()
    ]


def parse_standard_briefs(filename: str, payload: bytes, max_bytes: int, max_items: int) -> tuple[list[NormalizedBrief], list[BatchParseIssue]]:
    suffix = _bounded(filename, payload, max_bytes)
    if suffix == ".csv":
        reader = csv.DictReader(StringIO(payload.decode("utf-8-sig")))
        headers = tuple(str(value or "").strip() for value in (reader.fieldnames or []))
        records = list(reader)
    elif suffix == ".xlsx":
        workbook = load_workbook(BytesIO(payload), read_only=True, data_only=True)
        raw = list(workbook.active.iter_rows(values_only=True))
        if not raw:
            raise ValueError("视频需求文件为空")
        headers = tuple(str(value or "").strip() for value in raw[0])
        records = [dict(zip(headers, values, strict=False)) for values in raw[1:]]
    else:
        raise ValueError("标准视频需求只支持 .csv 和 .xlsx")
    if headers != STANDARD_HEADERS:
        raise ValueError(f"视频需求表头必须是: {' | '.join(STANDARD_HEADERS)}")
    if len(records) > max_items:
        raise ValueError(f"视频需求条目不能超过 {max_items} 条")
    briefs: list[NormalizedBrief] = []
    issues: list[BatchParseIssue] = []
    for row_number, values in enumerate(records, 2):
        locator = f"row:{row_number}"
        try:
            specifications = json.loads(str(values.get("规格JSON") or "{}"))
            if not isinstance(specifications, dict) or not all(
                isinstance(key, str) and isinstance(value, str)
                for key, value in specifications.items()
            ):
                raise ValueError("规格JSON必须是字符串键值对象")
            excerpt = " | ".join(str(values.get(header) or "").strip() for header in headers)
            creative = "；".join(
                f"{header}：{value}"
                for header in ("场景", "钩子", "卖点", "镜头或对白要求", "备注")
                if (value := str(values.get(header) or "").strip())
            )
            briefs.append(NormalizedBrief(
                source_locator=locator, source_excerpt=excerpt,
                raw_fields={key: value for key, value in values.items()},
                sku=str(values.get("SKU") or "").strip(),
                product_name=str(values.get("产品名称") or "").strip(),
                brand=str(values.get("品牌") or "").strip(),
                model_number=str(values.get("型号") or "").strip(),
                color=str(values.get("颜色") or "").strip(),
                specifications=specifications, creative_request=creative,
            ))
        except (ValueError, json.JSONDecodeError, ValidationError) as error:
            issues.append(BatchParseIssue(source_locator=locator, code="invalid_row", message=str(error)))
    return briefs, issues
