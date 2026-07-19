import hashlib
import ipaddress
import re
import socket
import stat
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from io import BytesIO
from pathlib import PurePosixPath
from urllib.parse import ParseResult, urljoin, urlparse
from zipfile import BadZipFile, ZipFile, ZipInfo

import httpx
from PIL import Image, UnidentifiedImageError

from video_director.catalog import normalize_identifier

IMAGE_NAME = re.compile(
    r"^(?P<sku>.+?)(?:__(?P<order>\d+))?\.(?P<suffix>png|jpe?g|webp)$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ValidatedImage:
    payload: bytes
    mime_type: str
    width: int
    height: int
    suffix: str
    sha256: str


@dataclass(frozen=True)
class ImageZipLimits:
    compressed_bytes: int
    unpacked_bytes: int
    file_count: int
    image_bytes: int

    @classmethod
    def defaults(cls) -> "ImageZipLimits":
        return cls(500 * 1024 * 1024, 1024 * 1024 * 1024, 2000, 20 * 1024 * 1024)


@dataclass(frozen=True)
class ImageZipContents:
    by_sku: dict[str, list[ValidatedImage]]
    by_name: dict[str, ValidatedImage]


def validate_image(payload: bytes, max_bytes: int) -> ValidatedImage:
    if len(payload) > max_bytes:
        raise ValueError("单张图片超过大小上限")
    try:
        with Image.open(BytesIO(payload)) as source:
            source.verify()
        with Image.open(BytesIO(payload)) as source:
            image_format = source.format or ""
            mime_type = Image.MIME.get(image_format, "")
            width, height = source.size
    except (UnidentifiedImageError, OSError) as error:
        raise ValueError("图片无法解码") from error
    if mime_type not in {"image/png", "image/jpeg", "image/webp"}:
        raise ValueError("只支持 PNG、JPEG 和 WebP 图片")
    suffix = ".jpg" if image_format == "JPEG" else f".{image_format.lower()}"
    return ValidatedImage(
        payload, mime_type, width, height, suffix, hashlib.sha256(payload).hexdigest()
    )


def read_image_zip(payload: bytes, limits: ImageZipLimits) -> ImageZipContents:
    if len(payload) > limits.compressed_bytes:
        raise ValueError("图片 ZIP 超过压缩大小上限")
    try:
        archive = ZipFile(BytesIO(payload))
    except BadZipFile as error:
        raise ValueError("图片 ZIP 无法读取") from error
    with archive:
        entries: list[tuple[ZipInfo, re.Match[str]]] = []
        declared_size = 0
        for info in archive.infolist():
            path = PurePosixPath(info.filename)
            if not info.filename or "\\" in info.filename or path.is_absolute() or ".." in path.parts:
                raise ValueError("unsafe ZIP path")
            if stat.S_ISLNK(info.external_attr >> 16):
                raise ValueError("ZIP 不允许符号链接")
            if info.is_dir():
                continue
            match = IMAGE_NAME.fullmatch(path.name)
            if match is None:
                raise ValueError(f"图片文件名不符合 SKU 规则: {path.name}")
            if info.file_size > limits.image_bytes:
                raise ValueError(f"单张图片超过大小上限: {path.name}")
            declared_size += info.file_size
            entries.append((info, match))
        if len(entries) > limits.file_count:
            raise ValueError("图片 ZIP 文件数超过上限")
        if declared_size > limits.unpacked_bytes:
            raise ValueError("图片 ZIP 解压后大小超过上限")
        mapped: dict[str, list[tuple[int, ValidatedImage]]] = defaultdict(list)
        by_name: dict[str, ValidatedImage] = {}
        for info, match in entries:
            sku = normalize_identifier(match.group("sku"))
            if not sku:
                raise ValueError(f"图片文件名缺少 SKU: {info.filename}")
            image = validate_image(archive.read(info), limits.image_bytes)
            if info.filename in by_name:
                raise ValueError(f"ZIP 包含重复图片路径: {info.filename}")
            by_name[info.filename] = image
            mapped[sku].append((int(match.group("order") or 0), image))
    return ImageZipContents(
        by_sku={
            sku: [image for _, image in sorted(images, key=lambda item: item[0])]
            for sku, images in mapped.items()
        },
        by_name=by_name,
    )


class SafeImageFetcher:
    def __init__(self, client: httpx.Client, max_bytes: int, timeout_seconds: int, max_redirects: int, resolver: Callable[[str], list[str]] | None = None) -> None:
        self.client = client
        self.max_bytes = max_bytes
        self.timeout_seconds = timeout_seconds
        self.max_redirects = max_redirects
        self.resolver = resolver or self._resolve

    @staticmethod
    def _resolve(hostname: str) -> list[str]:
        return sorted({str(item[4][0]) for item in socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)})

    def _validate_public_https(self, url: str) -> tuple[ParseResult, str]:
        parsed = urlparse(url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("图片地址必须是 public HTTPS URL")
        try:
            addresses = self.resolver(parsed.hostname)
        except OSError as error:
            raise ValueError("图片地址 DNS 解析失败") from error
        if not addresses:
            raise ValueError("图片地址 DNS 解析失败")
        for address in addresses:
            try:
                public = ipaddress.ip_address(address).is_global
            except ValueError as error:
                raise ValueError("图片地址 DNS 返回无效 IP") from error
            if not public:
                raise ValueError("图片地址必须是 public HTTPS URL")
        return parsed, addresses[0]

    @staticmethod
    def _pinned_url(parsed: ParseResult, address: str) -> tuple[str, str]:
        ip = ipaddress.ip_address(address)
        pinned_host = f"[{address}]" if ip.version == 6 else address
        if parsed.port is not None:
            pinned_host = f"{pinned_host}:{parsed.port}"
        original_host = str(parsed.hostname)
        if ":" in original_host:
            original_host = f"[{original_host}]"
        if parsed.port is not None:
            original_host = f"{original_host}:{parsed.port}"
        return parsed._replace(netloc=pinned_host).geturl(), original_host

    def fetch(self, url: str) -> ValidatedImage:
        current = url
        for redirect_count in range(self.max_redirects + 1):
            parsed, address = self._validate_public_https(current)
            request_url, host_header = self._pinned_url(parsed, address)
            with self.client.stream(
                "GET", request_url, headers={"Accept": "image/*", "Host": host_header},
                follow_redirects=False, timeout=self.timeout_seconds,
                extensions={"sni_hostname": parsed.hostname},
            ) as response:
                if response.status_code in {301, 302, 303, 307, 308}:
                    if redirect_count >= self.max_redirects:
                        raise ValueError("图片地址重定向次数超过上限")
                    location = response.headers.get("Location")
                    if not location:
                        raise ValueError("图片地址重定向缺少 Location")
                    current = urljoin(current, location)
                    continue
                if not 200 <= response.status_code < 300:
                    raise ValueError(f"图片下载失败: HTTP {response.status_code}")
                content_length = response.headers.get("Content-Length")
                if content_length is not None:
                    try:
                        if int(content_length) > self.max_bytes:
                            raise ValueError("远程图片超过大小上限")
                    except ValueError as error:
                        if "超过" in str(error):
                            raise
                        raise ValueError("图片响应 Content-Length 无效") from error
                chunks: list[bytes] = []
                received = 0
                for chunk in response.iter_bytes():
                    received += len(chunk)
                    if received > self.max_bytes:
                        raise ValueError("远程图片超过大小上限")
                    chunks.append(chunk)
                return validate_image(b"".join(chunks), self.max_bytes)
        raise ValueError("图片地址重定向次数超过上限")
