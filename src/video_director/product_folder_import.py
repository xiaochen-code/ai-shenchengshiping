import json
import secrets
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

from video_director.catalog_images import ImageZipLimits
from video_director.catalog import ProductDimensions, normalize_identifier
from video_director.importers.product_folders import parse_product_folder_zip
from video_director.repos import ProductRepository
from video_director.storage import ArtifactStore


@dataclass(frozen=True, slots=True)
class ProductFolderImportSession:
    id: str
    created_at: float
    rows: tuple[dict[str, object], ...]
    warnings: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ProductFolderImportResult:
    session_id: str
    items: tuple[dict[str, object], ...]


class ProductFolderImporter:
    PREFIX = Path("catalog-import-previews")

    def __init__(
        self,
        store: ArtifactStore,
        products: ProductRepository,
        limits: ImageZipLimits,
        ttl_seconds: int,
    ) -> None:
        self.store = store
        self.products = products
        self.limits = limits
        self.ttl_seconds = ttl_seconds

    def preview(self, payload: bytes) -> ProductFolderImportSession:
        parsed = parse_product_folder_zip(payload, self.limits)
        session_id = secrets.token_urlsafe(32)
        created_at = time.time()
        rows: list[dict[str, object]] = []
        for row in parsed.rows:
            images: list[dict[str, object]] = []
            for entry in row.images:
                relative = self.PREFIX / session_id / "images" / (
                    f"{entry.image.sha256}{entry.image.suffix}"
                )
                self.store.atomic_write(relative, entry.image.payload)
                images.append(
                    {
                        "path": entry.path,
                        "sha256": entry.image.sha256,
                        "suffix": entry.image.suffix,
                        "mime_type": entry.image.mime_type,
                        "width": entry.image.width,
                        "height": entry.image.height,
                        "size_bytes": len(entry.image.payload),
                    }
                )
            rows.append(
                {
                    "row_id": row.row_id,
                    "folder": row.folder,
                    "sku": row.sku,
                    "name": row.name,
                    "images": images,
                    "main_image_sha256": row.main_image_sha256,
                    "warnings": list(row.warnings),
                    "errors": list(row.errors),
                }
            )
        manifest = {
            "id": session_id,
            "created_at": created_at,
            "rows": rows,
            "warnings": list(parsed.warnings),
        }
        self.store.atomic_write(
            self.PREFIX / session_id / "manifest.json",
            json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"),
        )
        return self._session(manifest)

    def get_preview(self, session_id: str) -> ProductFolderImportSession:
        if not session_id or any(char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for char in session_id):
            raise ValueError("预览会话不存在或已过期")
        manifest = self.store.resolve(self.PREFIX / session_id / "manifest.json")
        if not manifest.is_file():
            raise ValueError("预览会话不存在或已过期")
        data = json.loads(manifest.read_text(encoding="utf-8"))
        if time.time() - float(data["created_at"]) > self.ttl_seconds:
            raise ValueError("预览会话不存在或已过期")
        return self._session(data)

    def cleanup_expired(self) -> int:
        root = self.store.resolve(self.PREFIX)
        if not root.exists():
            return 0
        removed = 0
        for directory in root.iterdir():
            if not directory.is_dir():
                continue
            manifest = directory / "manifest.json"
            try:
                data = json.loads(manifest.read_text(encoding="utf-8"))
                expired = time.time() - float(data["created_at"]) > self.ttl_seconds
            except (OSError, ValueError, KeyError, json.JSONDecodeError):
                expired = True
            if expired and directory.parent.resolve() == root.resolve():
                shutil.rmtree(directory)
                removed += 1
        return removed

    def confirm(
        self, session_id: str, edits: list[dict[str, object]]
    ) -> ProductFolderImportResult:
        session = self.get_preview(session_id)
        rows = {str(row["row_id"]): row for row in session.rows}
        used_skus: set[str] = set()
        results: list[dict[str, object]] = []
        for edit in edits:
            row_id = str(edit.get("row_id", ""))
            row = rows.get(row_id)
            if row is None:
                results.append({"row_id": row_id, "status": "invalid", "message": "导入行不存在"})
                continue
            if bool(edit.get("removed")):
                results.append({"row_id": row_id, "status": "removed", "message": "已移除"})
                continue
            try:
                name = str(edit.get("name", "")).strip()
                sku = str(edit.get("sku", "")).strip()
                if not name:
                    raise ValueError("产品名称不能为空")
                normalized_sku = normalize_identifier(sku) if sku else ""
                if normalized_sku and normalized_sku in used_skus:
                    raise ValueError("SKU 在本次导入中重复")
                dimensions = self._dimensions(edit)
                images = list(row["images"])  # type: ignore[arg-type]
                if not images:
                    raise ValueError("至少需要一张有效产品图片")
                main_sha = str(edit.get("main_image_sha256", ""))
                if main_sha not in {str(image["sha256"]) for image in images}:
                    raise ValueError("主图不属于当前产品")
                if normalized_sku:
                    used_skus.add(normalized_sku)
                product_id = self._create_product(
                    session_id, name, sku, dimensions, images, main_sha
                )
                results.append(
                    {"row_id": row_id, "status": "created", "message": "", "product_id": product_id}
                )
            except (OSError, ValueError) as error:
                results.append(
                    {"row_id": row_id, "status": "invalid", "message": str(error)}
                )
        return ProductFolderImportResult(session_id, tuple(results))

    @staticmethod
    def _dimensions(edit: dict[str, object]) -> ProductDimensions:
        values = [str(edit.get(key, "")).strip() for key in ("length", "width", "height")]
        unit = str(edit.get("unit", "")).strip().lower()
        if not all(values) or not unit:
            raise ValueError("长度、宽度、高度和尺寸单位必须完整填写")
        try:
            return ProductDimensions(
                length=float(values[0]), width=float(values[1]),
                height=float(values[2]), unit=unit,
            )
        except ValueError as error:
            raise ValueError("尺寸必须是正数，单位仅支持 cm 或 mm") from error

    def _create_product(
        self,
        session_id: str,
        name: str,
        sku: str,
        dimensions: ProductDimensions,
        images: list[dict[str, object]],
        main_sha: str,
    ) -> str:
        product_id = self.products.create(
            name, "", sku=sku or None, family_name=name
        )
        written: list[Path] = []
        try:
            self.products.set_dimensions(product_id, dimensions)
            ordered = sorted(
                images,
                key=lambda image: (str(image["sha256"]) != main_sha, str(image["path"]).casefold()),
            )
            for index, image in enumerate(ordered):
                source = self.store.resolve(
                    self.PREFIX / session_id / "images" /
                    f"{image['sha256']}{image['suffix']}"
                )
                payload = source.read_bytes()
                relative = Path("products") / product_id / source.name
                stored = self.store.atomic_write(relative, payload)
                written.append(stored.absolute_path)
                self.products.add_image(
                    product_id, relative, str(image["mime_type"]),
                    int(image["width"]), int(image["height"]),
                    stored.size_bytes, stored.sha256, index,
                )
            return product_id
        except BaseException:
            removal = self.products.remove(product_id)
            for path in {*written, *removal.obsolete_paths}:
                path.unlink(missing_ok=True)
            raise

    @staticmethod
    def _session(data: dict[str, object]) -> ProductFolderImportSession:
        return ProductFolderImportSession(
            id=str(data["id"]),
            created_at=float(data["created_at"]),
            rows=tuple(data["rows"]),  # type: ignore[arg-type]
            warnings=tuple(data.get("warnings", [])),  # type: ignore[arg-type]
        )
