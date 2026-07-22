from io import BytesIO

import pytest
from openpyxl import Workbook, load_workbook

from video_director.importers.catalog_files import (
    build_catalog_template,
    build_simple_catalog_template,
    parse_catalog_file,
)


def test_csv_parser_isolates_bad_rows() -> None:
    payload = (
        "SKU,产品名称,系列,品牌,型号,颜色,规格JSON,系列共用卖点,系列禁用声明,别名,图片,产品备注\n"
        'HD-PINK-01,粉色吹风机,便携吹风机,ORIGO,HD01,粉色,"{""voltage"":""220V""}",便携,禁止编造功率,PINK-DRYER,HD-PINK-01__01.png,禁止编造功率\n'
        ",缺少 SKU,便携吹风机,ORIGO,,,,,,,,\n"
    ).encode("utf-8-sig")
    rows, issues = parse_catalog_file(
        "catalog.csv", payload, 20 * 1024 * 1024, 2000
    )
    assert [row.sku for row in rows] == ["HD-PINK-01"]
    assert [(issue.source_row, issue.code) for issue in issues] == [
        (3, "invalid_row")
    ]


def test_xlsx_template_contains_exact_headers() -> None:
    workbook = load_workbook(BytesIO(build_catalog_template()), read_only=True)
    headers = [cell.value for cell in next(workbook.active.iter_rows())]
    assert headers == [
        "SKU",
        "产品名称",
        "系列",
        "品牌",
        "型号",
        "颜色",
            "规格JSON",
            "长度",
            "宽度",
            "高度",
            "尺寸单位",
            "尺寸类型",
            "尺寸名称1",
            "尺寸名称2",
            "尺寸名称3",
            "尺寸说明",
            "系列共用卖点",
        "系列禁用声明",
        "别名",
        "图片",
        "产品备注",
    ]


def test_minimal_csv_defaults_optional_catalog_fields() -> None:
    payload = (
        "产品名称,图片,SKU\n"
        "粉色吹风机,HD-PINK-01__01.png,HD-PINK-01\n"
    ).encode("utf-8-sig")

    rows, issues = parse_catalog_file("catalog.csv", payload, 20_000_000, 2000)

    assert issues == []
    assert rows[0].sku == "HD-PINK-01"
    assert rows[0].family_name == "粉色吹风机"
    assert rows[0].variant_attributes == {}
    assert rows[0].image_refs == ["HD-PINK-01__01.png"]
    assert rows[0].dimension_profile == "standard"
    assert rows[0].dimension_labels == ["长", "宽", "高"]


def test_round_csv_expands_diameter_and_allows_blank_third_value() -> None:
    payload = (
        "SKU,产品名称,长度,宽度,高度,尺寸单位,尺寸类型\n"
        "ROUND-1,圆盒,10,5,,cm,round\n"
    ).encode("utf-8-sig")

    rows, issues = parse_catalog_file("round.csv", payload, 20_000_000, 2000)

    assert issues == []
    assert rows[0].dimension_profile == "round"
    assert rows[0].dimension_labels == ["直径", "直径", "高度"]
    assert rows[0].dimensions.model_dump() == {
        "length": 10.0,
        "width": 10.0,
        "height": 5.0,
        "unit": "cm",
    }


def test_minimal_xlsx_catalog_parses() -> None:
    workbook = Workbook()
    workbook.active.append(["SKU", "产品名称", "图片"])
    workbook.active.append(["HD-PINK-01", "粉色吹风机", "HD-PINK-01__01.png"])
    output = BytesIO()
    workbook.save(output)

    rows, issues = parse_catalog_file(
        "catalog.xlsx", output.getvalue(), 20_000_000, 2000
    )

    assert issues == []
    assert rows[0].family_name == "粉色吹风机"
    assert rows[0].variant_attributes == {}


@pytest.mark.parametrize(
    ("header", "message"),
    [
        ("SKU,图片", "缺少必填表头"),
        ("SKU,产品名称,图像", "未知表头"),
        ("SKU,产品名称,", "空白表头"),
        ("SKU,产品名称,SKU", "重复表头"),
    ],
)
def test_catalog_rejects_unsafe_header_contract(
    header: str, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        parse_catalog_file(
            "catalog.csv",
            f"{header}\nHD-PINK-01,粉色吹风机,image.png\n".encode(
                "utf-8-sig"
            ),
            20_000_000,
            2000,
        )


def test_simple_template_is_directly_uploadable() -> None:
    payload = build_simple_catalog_template()
    workbook = load_workbook(BytesIO(payload), read_only=True)

    assert [cell.value for cell in next(workbook.active.iter_rows())] == [
        "SKU",
        "产品名称",
        "图片",
        "长度",
        "宽度",
        "高度",
        "尺寸单位",
        "尺寸类型",
        "尺寸名称1",
        "尺寸名称2",
        "尺寸名称3",
        "尺寸说明",
    ]
    assert workbook.sheetnames == ["产品目录", "说明"]
    rows, issues = parse_catalog_file("catalog.xlsx", payload, 20_000_000, 2000)
    assert len(rows) == 1
    assert issues == []
