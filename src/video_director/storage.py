import hashlib
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class StoredFile:
    relative_path: Path
    absolute_path: Path
    size_bytes: int
    sha256: str


class ArtifactStore:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir.resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)

    def resolve(self, relative: Path) -> Path:
        target = (self.data_dir / relative).resolve()
        if target != self.data_dir and self.data_dir not in target.parents:
            raise ValueError("path escapes data directory")
        return target

    def atomic_write(self, relative: Path, payload: bytes) -> StoredFile:
        target = self.resolve(relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
            temporary = Path(handle.name)
        temporary.replace(target)
        return StoredFile(
            relative_path=relative,
            absolute_path=target,
            size_bytes=len(payload),
            sha256=hashlib.sha256(payload).hexdigest(),
        )
