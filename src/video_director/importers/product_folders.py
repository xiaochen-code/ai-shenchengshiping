import hashlib
import stat
from collections import defaultdict
from dataclasses import dataclass
from io import BytesIO
from pathlib import PurePosixPath
from zipfile import BadZipFile, ZipFile

from video_director.catalog_images import ImageZipLimits, ValidatedImage, validate_image


@dataclass(frozen=True, slots=True)
class ProductFolderImage:
    path: str
    image: ValidatedImage


@dataclass(frozen=True, slots=True)
class ProductFolderRow:
    row_id: str
    folder: str
    sku: str
    name: str
    images: tuple[ProductFolderImage, ...]
    main_image_sha256: str
    warnings: tuple[str, ...]
    errors: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ProductFolderPreview:
    rows: tuple[ProductFolderRow, ...]
    warnings: tuple[str, ...]


def _product_identity(folder: str) -> tuple[str, str]:
    if " - " not in folder:
        return "", folder.strip()
    sku, name = folder.split(" - ", 1)
    return sku.strip(), name.strip()


def parse_product_folder_zip(
    payload: bytes, limits: ImageZipLimits
) -> ProductFolderPreview:
    if len(payload) > limits.compressed_bytes:
        raise ValueError("产品 ZIP 超过压缩大小上限")
    try:
        archive = ZipFile(BytesIO(payload))
    except BadZipFile as error:
        raise ValueError("产品 ZIP 无法读取") from error
    grouped: dict[str, list[ProductFolderImage]] = defaultdict(list)
    warnings_by_folder: dict[str, list[str]] = defaultdict(list)
    seen_folders: set[str] = set()
    root_warnings: list[str] = []
    seen_paths: set[str] = set()
    declared_size = 0
    file_count = 0
    with archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            path = PurePosixPath(info.filename)
            if (
                not info.filename
                or "\\" in info.filename
                or path.is_absolute()
                or ".." in path.parts
            ):
                raise ValueError("unsafe ZIP path")
            if stat.S_ISLNK(info.external_attr >> 16):
                raise ValueError("ZIP 不允许符号链接")
            normalized_path = path.as_posix()
            folded = normalized_path.casefold()
            if folded in seen_paths:
                raise ValueError(f"ZIP 包含重复图片路径: {normalized_path}")
            seen_paths.add(folded)
            file_count += 1
            declared_size += info.file_size
            if file_count > limits.file_count:
                raise ValueError("产品 ZIP 文件数超过上限")
            if declared_size > limits.unpacked_bytes:
                raise ValueError("产品 ZIP 解压后大小超过上限")
            if len(path.parts) < 2:
                if path.name != ".DS_Store":
                    root_warnings.append(f"根目录图片未归入产品：{path.name}")
                continue
            folder = path.parts[0]
            seen_folders.add(folder)
            if path.name == ".DS_Store":
                continue
            if path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
                warnings_by_folder[folder].append(
                    f"已忽略不支持的文件：{path.name}"
                )
                continue
            if info.file_size > limits.image_bytes:
                raise ValueError(f"单张图片超过大小上限: {path.name}")
            image = validate_image(archive.read(info), limits.image_bytes)
            grouped[folder].append(ProductFolderImage(normalized_path, image))

    rows: list[ProductFolderRow] = []
    for folder in sorted(seen_folders, key=lambda value: (value.casefold(), value)):
        images = tuple(
            sorted(grouped[folder], key=lambda item: (item.path.casefold(), item.path))
        )
        sku, name = _product_identity(folder)
        errors: list[str] = []
        if not name:
            errors.append("产品名称不能为空")
        if not images:
            errors.append("至少需要一张有效产品图片")
        rows.append(
            ProductFolderRow(
                row_id=hashlib.sha256(folder.encode("utf-8")).hexdigest()[:24],
                folder=folder,
                sku=sku,
                name=name,
                images=images,
                main_image_sha256=images[0].image.sha256 if images else "",
                warnings=tuple(warnings_by_folder[folder]),
                errors=tuple(errors),
            )
        )
    return ProductFolderPreview(tuple(rows), tuple(root_warnings))
