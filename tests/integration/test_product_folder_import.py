from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from PIL import Image
from fastapi.testclient import TestClient

from video_director.web import create_app


def png_bytes() -> bytes:
    output = BytesIO()
    Image.new("RGB", (40, 30), "white").save(output, format="PNG")
    return output.getvalue()


def folder_zip() -> bytes:
    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        archive.writestr("SKU-1 - 水杯/front.png", png_bytes())
        archive.writestr("无SKU产品/main.png", png_bytes())
    return output.getvalue()


def test_preview_is_opaque_and_creates_no_products(local_system) -> None:
    services = local_system.services
    with services.db.connect() as connection:
        before = connection.execute("SELECT COUNT(*) FROM products").fetchone()[0]

    session = services.product_folder_importer.preview(folder_zip())

    with services.db.connect() as connection:
        after = connection.execute("SELECT COUNT(*) FROM products").fetchone()[0]
    assert after == before
    assert len(session.id) >= 32
    assert len(session.rows) == 2
    assert services.product_folder_importer.get_preview(session.id).id == session.id


def test_unknown_preview_session_is_rejected(local_system) -> None:
    with pytest.raises(ValueError, match="预览会话"):
        local_system.services.product_folder_importer.get_preview("missing")


def test_confirm_imports_valid_rows_and_keeps_duplicate_sku_invalid(local_system) -> None:
    importer = local_system.services.product_folder_importer
    session = importer.preview(folder_zip())
    first, second = session.rows

    result = importer.confirm(
        session.id,
        [
            {
                "row_id": first["row_id"], "name": "水杯", "sku": "SKU-1",
                "length": "25", "width": "8", "height": "10", "unit": "cm",
                "main_image_sha256": first["main_image_sha256"], "removed": False,
            },
            {
                "row_id": second["row_id"], "name": "另一个产品", "sku": "SKU-1",
                "length": "10", "width": "10", "height": "10", "unit": "cm",
                "main_image_sha256": second["main_image_sha256"], "removed": False,
            },
        ],
    )

    assert [item["status"] for item in result.items] == ["created", "invalid"]
    assert "重复" in str(result.items[1]["message"])
    with local_system.services.db.connect() as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM products WHERE sku_normalized='SKU1'"
        ).fetchone()[0] == 1


def test_confirm_rejects_partial_dimensions_without_writes(local_system) -> None:
    importer = local_system.services.product_folder_importer
    session = importer.preview(folder_zip())
    row = session.rows[0]
    result = importer.confirm(
        session.id,
        [{
            "row_id": row["row_id"], "name": "水杯", "sku": "NEW-1",
            "length": "25", "width": "", "height": "10", "unit": "cm",
            "main_image_sha256": row["main_image_sha256"], "removed": False,
        }],
    )
    assert result.items[0]["status"] == "invalid"
    assert "尺寸" in str(result.items[0]["message"])


def test_folder_import_persists_round_profile(local_system) -> None:
    importer = local_system.services.product_folder_importer
    session = importer.preview(folder_zip())
    row = session.rows[0]
    result = importer.confirm(
        session.id,
        [{
            "row_id": row["row_id"], "name": "圆盒", "sku": "ROUND-1",
            "dimension_profile": "round", "dimension_value_1": "10",
            "dimension_value_2": "5", "dimension_value_3": "", "dimension_unit": "cm",
            "main_image_sha256": row["main_image_sha256"], "removed": False,
        }],
    )

    product = local_system.services.products.get(str(result.items[0]["product_id"]))
    assert product["dimension_profile"] == "round"
    assert product["dimension_length"] == 10
    assert product["dimension_width"] == 10
    assert product["dimension_height"] == 5


def test_folder_preview_route_renders_editable_rows_and_keeps_table_fallback(local_system) -> None:
    client = TestClient(create_app(local_system.services))
    response = client.post(
        "/products/import/folder-preview",
        files={"product_zip": ("products.zip", folder_zip(), "application/zip")},
    )

    assert response.status_code == 200
    assert "SKU-1" in response.text and "水杯" in response.text
    assert 'name="dimension_profile__' in response.text
    assert 'name="dimension_value_1__' in response.text
    assert 'name="main_image_sha256__' in response.text
    assert "使用表格导入" in response.text
    assert 'action="/products/import"' in response.text
    assert 'name="analyze_after_import"' in response.text
    assert "默认不勾选" in response.text


def test_product_analysis_queue_is_opt_in_and_processed_independently(local_system) -> None:
    product_id = local_system.create_confirmed_product()
    services = local_system.services

    job_id = services.product_analysis_queue.enqueue(product_id)
    assert job_id
    assert services.worker.run_once() is True

    with services.db.connect() as connection:
        job = connection.execute(
            "SELECT status FROM product_analysis_jobs WHERE id=?", (job_id,)
        ).fetchone()
    assert job["status"] == "succeeded"
