from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

from PIL import Image


def png_bytes() -> bytes:
    output = BytesIO()
    Image.new("RGB", (64, 64), "white").save(output, format="PNG")
    return output.getvalue()


def make_image_zip(files: dict[str, bytes]) -> bytes:
    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for filename, payload in files.items():
            archive.writestr(filename, payload)
    return output.getvalue()


def one_row_catalog(sku: str) -> bytes:
    return (
        "SKU,产品名称,系列,品牌,型号,颜色,规格JSON,系列共用卖点,系列禁用声明,别名,图片,产品备注\n"
        f"{sku},粉色吹风机,便携吹风机,ORIGO,HD01,粉色,{{}},便携,禁止编造功率,PINK-DRYER,{sku}.png,\n"
    ).encode("utf-8-sig")


def test_catalog_import_creates_valid_rows_and_reports_invalid_rows(local_system) -> None:
    catalog = (
        "SKU,产品名称,系列,品牌,型号,颜色,规格JSON,系列共用卖点,系列禁用声明,别名,图片,产品备注\n"
        "HD-PINK-01,粉色吹风机,便携吹风机,ORIGO,HD01,粉色,{},便携,禁止编造功率,PINK-DRYER,HD-PINK-01__01.png,\n"
        ",坏数据,便携吹风机,,,,,,,,,\n"
    ).encode("utf-8-sig")
    images = make_image_zip({"HD-PINK-01__01.png": png_bytes()})

    services = local_system.services
    report = services.catalog_importer.import_files("catalog.csv", catalog, images)

    assert report.created == 1
    assert report.invalid == 1
    product = services.products.find_by_identifier("HD PINK 01")
    assert product is not None
    assert len(services.products.image_paths(str(product["id"]))) == 1


def test_minimal_catalog_with_image_zip_imports_ready_product(local_system) -> None:
    payload = (
        "SKU,产品名称,图片\n"
        "HD-PINK-01,粉色吹风机,HD-PINK-01__01.png\n"
    ).encode("utf-8-sig")
    image_zip = make_image_zip({"HD-PINK-01__01.png": png_bytes()})

    report = local_system.services.catalog_importer.import_files(
        "catalog.csv", payload, image_zip
    )

    assert report.created == 1
    assert report.missing_images == 0
    product = local_system.services.products.find_by_identifier("HD-PINK-01")
    assert product is not None
    assert len(
        local_system.services.products.image_paths(str(product["id"]))
    ) == 1


def test_reimport_updates_same_product_without_duplicate_image(local_system) -> None:
    catalog = one_row_catalog("HD-PINK-01")
    images = make_image_zip({"HD-PINK-01.png": png_bytes()})
    services = local_system.services
    first = services.catalog_importer.import_files("one.csv", catalog, images)
    second = services.catalog_importer.import_files("one.csv", catalog, images)
    assert first.created == 1
    assert second.updated == 1
    product = services.products.find_by_identifier("HD-PINK-01")
    assert product is not None
    assert len(services.products.image_paths(str(product["id"]))) == 1


def test_catalog_image_reference_can_target_zip_path(local_system) -> None:
    catalog = (
        "SKU,产品名称,系列,品牌,型号,颜色,规格JSON,系列共用卖点,系列禁用声明,别名,图片,产品备注\n"
        "HD-RED-01,红色吹风机,便携吹风机,ORIGO,HD01,红色,{},便携,禁止编造功率,RED-DRYER,angles/front.png,\n"
    ).encode("utf-8-sig")
    images = make_image_zip({"angles/front.png": png_bytes()})
    services = local_system.services
    report = services.catalog_importer.import_files("mapped.csv", catalog, images)
    assert report.created == 1
    product = services.products.find_by_identifier("HD-RED-01")
    assert product is not None
    assert len(services.products.image_paths(str(product["id"]))) == 1


def test_catalog_http_image_reference_is_reported_as_an_error(local_system) -> None:
    catalog = (
        "SKU,产品名称,系列,品牌,型号,颜色,规格JSON,系列共用卖点,系列禁用声明,别名,图片,产品备注\n"
        "HD-BLUE-01,蓝色吹风机,便携吹风机,ORIGO,HD01,蓝色,{},便携,禁止编造功率,BLUE-DRYER,http://example.test/front.png,\n"
    ).encode("utf-8-sig")

    report = local_system.services.catalog_importer.import_files(
        "http.csv", catalog, None
    )

    assert report.missing_images == 1
    assert [(issue.code, issue.source_row) for issue in report.issues] == [
        ("image_error", 2)
    ]
