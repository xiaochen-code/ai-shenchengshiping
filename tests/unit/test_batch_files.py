from io import BytesIO

import pytest
from docx import Document
from openpyxl import load_workbook

from video_director.batch_files import (
    STANDARD_HEADERS,
    build_batch_template,
    extract_brief_chunks,
    parse_standard_briefs,
)


HEADERS = "任务编号,SKU,产品名称,品牌,型号,颜色,规格JSON,场景,钩子,卖点,镜头或对白要求,图片,备注\n"


def test_standard_csv_maps_identity_and_creative_fields() -> None:
    payload = (HEADERS + "A-1,HD-PINK-01,粉色吹风机,ORIGO,HD01,粉色,{},户外,痛点开场,便携,自然马来语对白,,不要字幕\n").encode("utf-8-sig")
    briefs, issues = parse_standard_briefs("brief.csv", payload, 20_000_000, 200)
    assert issues == []
    assert briefs[0].source_locator == "row:2"
    assert briefs[0].sku == "HD-PINK-01"
    assert "户外" in briefs[0].creative_request


def test_batch_template_has_exact_headers_and_parseable_sample() -> None:
    payload = build_batch_template()
    workbook = load_workbook(BytesIO(payload), read_only=True)
    headers = tuple(cell.value for cell in next(workbook.active.iter_rows()))

    assert headers == STANDARD_HEADERS
    assert workbook.sheetnames == ["批量生成需求", "说明"]
    briefs, issues = parse_standard_briefs(
        "batch-video-template.xlsx", payload, 20_000_000, 200
    )
    assert len(briefs) == 1
    assert issues == []
    assert briefs[0].sku == "HD-PINK-01"


def test_docx_chunks_retain_paragraph_and_table_locations() -> None:
    document = Document()
    document.add_paragraph("粉色 HD01 户外短视频")
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "SKU"
    table.cell(0, 1).text = "HD-PINK-01"
    output = BytesIO()
    document.save(output)

    chunks = extract_brief_chunks("brief.docx", output.getvalue(), 20_000_000)

    assert [chunk.source_locator for chunk in chunks] == ["paragraph:0", "table:0:row:0"]


def test_old_binary_formats_are_rejected() -> None:
    with pytest.raises(ValueError, match="只支持"):
        extract_brief_chunks("brief.doc", b"legacy", 20_000_000)


def test_standard_brief_limit_is_enforced() -> None:
    payload = (HEADERS + "".join(f"{index},SKU-{index},产品,,,,{{}},,,,,,\n" for index in range(201))).encode("utf-8-sig")
    with pytest.raises(ValueError, match="200"):
        parse_standard_briefs("brief.csv", payload, 20_000_000, 200)
