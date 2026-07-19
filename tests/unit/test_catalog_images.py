from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

import httpx
import pytest
import respx
from PIL import Image

from video_director.catalog_images import ImageZipLimits, SafeImageFetcher, read_image_zip


@pytest.fixture
def png_bytes() -> bytes:
    output = BytesIO()
    Image.new("RGB", (64, 64), "white").save(output, format="PNG")
    return output.getvalue()


def zip_payload(name: str, payload: bytes) -> bytes:
    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        archive.writestr(name, payload)
    return output.getvalue()


def test_zip_rejects_parent_traversal(png_bytes: bytes) -> None:
    with pytest.raises(ValueError, match="unsafe ZIP path"):
        read_image_zip(zip_payload("../escape.png", png_bytes), ImageZipLimits.defaults())


def test_zip_maps_sku_filename_to_normalized_identifier(png_bytes: bytes) -> None:
    mapped = read_image_zip(
        zip_payload("HD-PINK-01__01.png", png_bytes), ImageZipLimits.defaults()
    )
    assert list(mapped.by_sku) == ["HDPINK01"]


def test_zip_retains_explicit_filename_mapping(png_bytes: bytes) -> None:
    mapped = read_image_zip(
        zip_payload("angles/front.png", png_bytes), ImageZipLimits.defaults()
    )
    assert "angles/front.png" in mapped.by_name


def test_fetcher_rejects_private_network_before_request() -> None:
    fetcher = SafeImageFetcher(
        httpx.Client(), max_bytes=20_000_000, timeout_seconds=15, max_redirects=3
    )
    with pytest.raises(ValueError, match="public HTTPS"):
        fetcher.fetch("http://127.0.0.1/product.png")


@respx.mock
def test_fetcher_revalidates_redirect_target() -> None:
    respx.get("https://93.184.216.34/product.png").mock(
        return_value=httpx.Response(
            302, headers={"Location": "https://127.0.0.1/private.png"}
        )
    )
    fetcher = SafeImageFetcher(
        httpx.Client(),
        max_bytes=20_000_000,
        timeout_seconds=15,
        max_redirects=3,
        resolver=lambda host: ["93.184.216.34"] if host == "images.example" else [host],
    )
    with pytest.raises(ValueError, match="public HTTPS"):
        fetcher.fetch("https://images.example/product.png")
