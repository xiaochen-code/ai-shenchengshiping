from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from PIL import Image

from video_director.catalog_images import ImageZipLimits
from video_director.importers.product_folders import parse_product_folder_zip


def image_bytes(format_name: str) -> bytes:
    output = BytesIO()
    Image.new("RGB", (32, 24), "white").save(output, format=format_name)
    return output.getvalue()


def make_zip(files: dict[str, bytes]) -> bytes:
    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for name, payload in files.items():
            archive.writestr(name, payload)
    return output.getvalue()


def test_first_level_folder_groups_nested_images_and_parses_name() -> None:
    preview = parse_product_folder_zip(
        make_zip({
            "HD-01 - 粉色吹风机/front.png": image_bytes("PNG"),
            "HD-01 - 粉色吹风机/angles/side.webp": image_bytes("WEBP"),
            "无SKU产品/main.jpg": image_bytes("JPEG"),
        }),
        ImageZipLimits.defaults(),
    )

    assert [(row.sku, row.name, len(row.images)) for row in preview.rows] == [
        ("HD-01", "粉色吹风机", 2), ("", "无SKU产品", 1)
    ]
    assert preview.rows[0].main_image_sha256 == preview.rows[0].images[0].image.sha256
    assert [image.path for image in preview.rows[0].images] == [
        "HD-01 - 粉色吹风机/angles/side.webp",
        "HD-01 - 粉色吹风机/front.png",
    ]


def test_folder_parser_ignores_ds_store_and_warns_for_other_files() -> None:
    preview = parse_product_folder_zip(
        make_zip({
            "SKU - Product/.DS_Store": b"junk",
            "SKU - Product/readme.txt": b"notes",
            "SKU - Product/main.png": image_bytes("PNG"),
        }),
        ImageZipLimits.defaults(),
    )
    assert preview.rows[0].warnings == ("已忽略不支持的文件：readme.txt",)


@pytest.mark.parametrize("path", ["../escape/main.png", "/absolute/main.png"])
def test_folder_parser_rejects_unsafe_paths(path: str) -> None:
    with pytest.raises(ValueError, match="unsafe ZIP path"):
        parse_product_folder_zip(
            make_zip({path: image_bytes("PNG")}), ImageZipLimits.defaults()
        )


def test_root_images_are_warned_and_not_assigned() -> None:
    preview = parse_product_folder_zip(
        make_zip({
            "root.png": image_bytes("PNG"),
            "SKU - Product/main.png": image_bytes("PNG"),
        }),
        ImageZipLimits.defaults(),
    )
    assert "根目录图片未归入产品：root.png" in preview.warnings
    assert len(preview.rows) == 1
