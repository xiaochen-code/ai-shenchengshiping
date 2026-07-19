import sqlite3
import uuid
from pathlib import Path, PurePosixPath

import httpx

from video_director.catalog import (
    CatalogImportIssue,
    CatalogImportItem,
    CatalogImportReport,
    CatalogRow,
    normalize_identifier,
)
from video_director.catalog_images import (
    ImageZipContents,
    ImageZipLimits,
    SafeImageFetcher,
    ValidatedImage,
    read_image_zip,
)
from video_director.config import Settings
from video_director.importers.catalog_files import parse_catalog_file
from video_director.repos import ProductRepository
from video_director.storage import ArtifactStore


class CatalogImporter:
    def __init__(self, products: ProductRepository, store: ArtifactStore, settings: Settings, image_fetcher: SafeImageFetcher) -> None:
        self.products = products
        self.store = store
        self.settings = settings
        self.image_fetcher = image_fetcher

    def import_files(self, catalog_name: str, catalog_payload: bytes, image_zip_payload: bytes | None) -> CatalogImportReport:
        import_id = str(uuid.uuid4())
        rows, issues = parse_catalog_file(
            catalog_name, catalog_payload,
            self.settings.catalog_document_max_bytes,
            self.settings.catalog_import_max_rows,
        )
        zip_contents = (
            read_image_zip(image_zip_payload, self._zip_limits())
            if image_zip_payload else ImageZipContents(by_sku={}, by_name={})
        )
        report = CatalogImportReport(
            import_id=import_id,
            issues=list(issues),
            invalid=len(issues),
            items=[
                CatalogImportItem(source_row=issue.source_row, sku="", status="invalid", message=issue.message)
                for issue in issues
            ],
        )
        for row in rows:
            self._import_row(row, self._row_zip_images(row, zip_contents), report)
        self.store.atomic_write(
            Path("catalog-imports") / import_id / "report.json",
            report.model_dump_json(indent=2).encode("utf-8"),
        )
        return report

    def _zip_limits(self) -> ImageZipLimits:
        return ImageZipLimits(
            self.settings.catalog_zip_max_bytes,
            self.settings.catalog_unpacked_max_bytes,
            self.settings.catalog_max_files,
            self.settings.catalog_image_max_bytes,
        )

    def _save_image(self, product_id: str, image: ValidatedImage, sort_order: int) -> str:
        relative = Path("products") / product_id / f"{image.sha256}{image.suffix}"
        stored = self.store.atomic_write(relative, image.payload)
        return self.products.add_image(
            product_id, relative, image.mime_type, image.width, image.height,
            stored.size_bytes, stored.sha256, sort_order,
        )

    def _row_zip_images(self, row: CatalogRow, contents: ImageZipContents) -> list[ValidatedImage]:
        explicit: list[ValidatedImage] = []
        for reference in row.image_refs:
            if reference.lower().startswith(("http://", "https://")):
                continue
            normalized = PurePosixPath(reference.strip().replace("\\", "/")).as_posix()
            image = contents.by_name.get(normalized)
            if image is not None:
                explicit.append(image)
        if explicit:
            return explicit
        return list(contents.by_sku.get(normalize_identifier(row.sku), []))

    def _import_row(self, row: CatalogRow, zip_images: list[ValidatedImage], report: CatalogImportReport) -> None:
        try:
            product_id, created = self.products.upsert_catalog_product(row)
        except (ValueError, sqlite3.IntegrityError) as error:
            report.invalid += 1
            report.issues.append(CatalogImportIssue(source_row=row.source_row, code="catalog_conflict", message=str(error)))
            report.items.append(CatalogImportItem(source_row=row.source_row, sku=row.sku, status="invalid", message=str(error)))
            return
        images = list(zip_images)
        image_errors: list[str] = []
        for reference in row.image_refs:
            if reference.lower().startswith(("http://", "https://")):
                try:
                    images.append(self.image_fetcher.fetch(reference))
                except (ValueError, httpx.HTTPError) as error:
                    image_errors.append(f"{reference}: {error}")
        for sort_order, image in enumerate(images):
            try:
                self._save_image(product_id, image, sort_order)
            except (OSError, ValueError, sqlite3.DatabaseError) as error:
                image_errors.append(str(error))
        for message in image_errors:
            report.issues.append(CatalogImportIssue(source_row=row.source_row, code="image_error", message=message))
        if not self.products.image_paths(product_id):
            report.missing_images += 1
            report.items.append(CatalogImportItem(source_row=row.source_row, sku=row.sku, product_id=product_id, status="missing_images", message="未找到可用产品图片"))
            return
        status = "created" if created else "updated"
        if created:
            report.created += 1
        else:
            report.updated += 1
        report.items.append(CatalogImportItem(source_row=row.source_row, sku=row.sku, product_id=product_id, status=status, message="；".join(image_errors)))
