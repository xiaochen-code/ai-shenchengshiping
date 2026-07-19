from io import BytesIO

from openpyxl import load_workbook

from video_director.importers.catalog_files import (
    build_catalog_template,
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
        "系列共用卖点",
        "系列禁用声明",
        "别名",
        "图片",
        "产品备注",
    ]
