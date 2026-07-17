# 本地产品带货视频生成系统 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在单台 Mac 上交付一个可恢复、可审核、可追踪费用的本地产品带货视频生成网页，串联 GPT 推理、GPT Image 与 Seedance，并保存全部中间产物。

**Architecture:** FastAPI 负责本地网页和表单，独立同步 Worker 通过 SQLite 租约领取阶段任务。图片、视频和 JSON/Markdown 产物保存在 `data/`，数据库只存状态、索引和哈希；供应商请求封装在独立适配器中。

**Tech Stack:** Python 3.12、FastAPI、Jinja2、HTMX 2、Pydantic 2、SQLite、OpenAI Python SDK、HTTPX、Pillow、FFmpeg/FFprobe、pytest。

## Global Constraints

- 部署目标是单台 Mac、单人本地使用；监听地址固定为 `127.0.0.1`。
- 国家固定为马来西亚，对白固定为自然马来语。
- 默认一键运行；审核模式只在提交 Seedance 前暂停一次。
- 一个 Seedance 任务生成整条视频，不做逐镜头生成、拼接或时间线编辑。
- 产品事实、禁用宣称、国家、语言和“禁止字幕”规则不能被用户输入覆盖。
- 技术性临时错误最多自动重试3次；内容审核和质量问题不得自动产生新费用。
- Seedance 已返回任务号后只允许查询；提交结果不明时进入 `submission_unknown`。
- API Key 不得写入 HTML、SQLite、日志、错误详情、产物或导出包。
- 默认测试不得调用真实生成接口；真实冒烟测试必须二次确认费用。
- 不引入 React、Node 构建链、Docker、Redis、Celery、WebSocket、ChatCut、剪映或 CapCut。
- Python 运行时固定为 3.12；当前系统 Python 3.9.6 不作为应用运行时。
- `.env`、`data/`、日志、上传素材、生成图片和视频必须被 Git 排除。

---

## File Map

```text
pyproject.toml                         # Python依赖、测试和ruff配置
.gitignore                             # 密钥、数据和媒体排除规则
.env.example                           # 无密钥的配置模板
README.md                              # 安装、启动、恢复和付费测试说明
scripts/setup.command                  # 创建Python 3.12虚拟环境并安装依赖
scripts/run.command                    # 迁移数据库、启动Worker和Web

src/video_director/config.py           # 环境配置和安全的状态摘要
src/video_director/cli.py              # migrate、worker、web、doctor命令
src/video_director/domain/models.py    # 产品、创意、分镜、Seedance数据结构
src/video_director/domain/states.py    # 阶段、状态和错误分类
src/video_director/persistence/db.py   # SQLite连接、事务和迁移
src/video_director/persistence/001_initial.sql
src/video_director/persistence/repos.py
src/video_director/storage/files.py    # 安全路径、原子写入、哈希和回收站
src/video_director/storage/redaction.py
src/video_director/providers/openai_reasoning.py
src/video_director/providers/openai_images.py
src/video_director/providers/seedance.py
src/video_director/providers/errors.py
src/video_director/services/products.py
src/video_director/services/compiler.py
src/video_director/services/media.py
src/video_director/services/reviews.py
src/video_director/services/exports.py
src/video_director/services/doctor.py
src/video_director/workflow/machine.py
src/video_director/workflow/stages.py
src/video_director/workflow/worker.py
src/video_director/web/app.py
src/video_director/web/dependencies.py
src/video_director/web/routes/products.py
src/video_director/web/routes/runs.py
src/video_director/web/routes/system.py
src/video_director/web/templates/base.html
src/video_director/web/templates/products/*.html
src/video_director/web/templates/runs/*.html
src/video_director/web/templates/system/status.html
src/video_director/web/static/css/app.css
src/video_director/web/static/vendor/htmx.min.js

tests/unit/                             # 纯函数、Schema、状态机和存储测试
tests/integration/                      # SQLite、路由、供应商假响应测试
tests/e2e/                              # 浏览器可见完整流程与恢复测试
tests/fixtures/                         # 小图片、假API响应和现有MP4样本链接
```

## Task 1: Bootstrap, Configuration, and Safe Git Defaults

**Files:**
- Create: `.gitignore`
- Create: `.env.example`
- Create: `pyproject.toml`
- Create: `scripts/setup.command`
- Create: `src/video_director/__init__.py`
- Create: `src/video_director/config.py`
- Test: `tests/unit/test_config.py`

**Interfaces:**
- Produces: `Settings.load() -> Settings`
- Produces: `Settings.allowed_durations -> tuple[int, ...]`
- Produces: `Settings.public_summary() -> dict[str, object]`

- [ ] **Step 1: Write the failing configuration tests**

```python
# tests/unit/test_config.py
from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError

from video_director.config import Settings


def valid_settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        openai_api_key=SecretStr("openai-secret"),
        ark_api_key=SecretStr("ark-secret"),
        openai_base_url="https://api.openai.com/v1",
        ark_base_url="https://ark.cn-beijing.volces.com/api/v3",
        openai_reasoning_model="gpt-5.6",
        openai_image_model="gpt-image-2",
        seedance_model="doubao-seedance-2-0-260128",
        seedance_allowed_durations_csv="15",
    )


def test_allowed_durations_are_positive_and_sorted(tmp_path: Path) -> None:
    settings = valid_settings(tmp_path).model_copy(
        update={"seedance_allowed_durations_csv": "15,8,10,10"}
    )
    assert settings.allowed_durations == (8, 10, 15)


def test_public_summary_never_contains_secrets(tmp_path: Path) -> None:
    summary = valid_settings(tmp_path).public_summary()
    rendered = repr(summary)
    assert "openai-secret" not in rendered
    assert "ark-secret" not in rendered
    assert summary["openai_configured"] is True
    assert summary["ark_configured"] is True


def test_missing_keys_fail_validation(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ARK_API_KEY", raising=False)
    with pytest.raises(ValidationError):
        Settings(data_dir=tmp_path / "data", _env_file=None)
```

- [ ] **Step 2: Run the focused test and verify failure**

Run: `.venv/bin/pytest tests/unit/test_config.py -q`
Expected: FAIL during import because `video_director.config` does not exist.

- [ ] **Step 3: Add pinned dependencies and minimal configuration implementation**

```toml
# pyproject.toml
[build-system]
requires = ["setuptools>=75"]
build-backend = "setuptools.build_meta"

[project]
name = "video-director"
version = "0.1.0"
requires-python = ">=3.12,<3.13"
dependencies = [
  "fastapi>=0.116,<1",
  "uvicorn>=0.35,<1",
  "jinja2>=3.1,<4",
  "python-multipart>=0.0.20,<1",
  "pydantic>=2.11,<3",
  "pydantic-settings>=2.10,<3",
  "openai>=2,<3",
  "httpx>=0.28,<1",
  "pillow>=11,<13",
]

[project.optional-dependencies]
dev = [
  "pytest>=8,<10",
  "pytest-cov>=6,<8",
  "pytest-asyncio>=1,<2",
  "respx>=0.22,<1",
  "ruff>=0.12,<1",
]

[tool.setuptools.packages.find]
where = ["src"]

[tool.pytest.ini_options]
testpaths = ["tests"]

[tool.ruff]
line-length = 100
target-version = "py312"
```

```gitignore
# .gitignore
.env
.venv/
__pycache__/
.pytest_cache/
.ruff_cache/
*.pyc
data/
logs/
*.mp4
*.mov
*.png
*.jpg
*.jpeg
*.webp
!tests/fixtures/**
```

```dotenv
# .env.example
OPENAI_API_KEY=
OPENAI_BASE_URL=https://api.openai.com/v1
OPENAI_REASONING_MODEL=gpt-5.6
OPENAI_REASONING_EFFORT=high
OPENAI_IMAGE_MODEL=gpt-image-2
ARK_API_KEY=
ARK_BASE_URL=https://ark.cn-beijing.volces.com/api/v3
SEEDANCE_MODEL=doubao-seedance-2-0-260128
SEEDANCE_ALLOWED_DURATIONS=15
DATA_DIR=data
```

```python
# src/video_director/config.py
from __future__ import annotations

from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
        case_sensitive=False,
        populate_by_name=True,
    )

    data_dir: Path = Path("data")
    openai_api_key: SecretStr
    ark_api_key: SecretStr
    openai_base_url: str = "https://api.openai.com/v1"
    ark_base_url: str = "https://ark.cn-beijing.volces.com/api/v3"
    openai_reasoning_model: str = "gpt-5.6"
    openai_reasoning_effort: str = "high"
    openai_image_model: str = "gpt-image-2"
    seedance_model: str = "doubao-seedance-2-0-260128"
    seedance_allowed_durations_csv: str = Field("15", alias="SEEDANCE_ALLOWED_DURATIONS")

    @classmethod
    def load(cls) -> "Settings":
        settings = cls()
        settings.data_dir = settings.data_dir.resolve()
        return settings

    @property
    def allowed_durations(self) -> tuple[int, ...]:
        values = {int(item.strip()) for item in self.seedance_allowed_durations_csv.split(",")}
        if not values or min(values) <= 0:
            raise ValueError("SEEDANCE_ALLOWED_DURATIONS must contain positive integers")
        return tuple(sorted(values))

    def public_summary(self) -> dict[str, object]:
        return {
            "openai_configured": bool(self.openai_api_key.get_secret_value()),
            "ark_configured": bool(self.ark_api_key.get_secret_value()),
            "openai_base_url": self.openai_base_url,
            "ark_base_url": self.ark_base_url,
            "openai_reasoning_model": self.openai_reasoning_model,
            "openai_image_model": self.openai_image_model,
            "seedance_model": self.seedance_model,
            "allowed_durations": self.allowed_durations,
            "data_dir": str(self.data_dir),
        }
```

```bash
#!/bin/zsh
# scripts/setup.command
set -euo pipefail
cd "${0:A:h}/.."
if ! command -v python3.12 >/dev/null 2>&1; then
  echo "Python 3.12 is required. Install it with: brew install python@3.12"
  exit 1
fi
python3.12 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/pip install -e '.[dev]'
chmod 600 .env 2>/dev/null || true
echo "Setup complete. Copy .env.example to .env and add API keys."
```

- [ ] **Step 4: Create the virtual environment and run tests**

Run: `brew install python@3.12 && chmod +x scripts/setup.command && ./scripts/setup.command`
Expected: `Setup complete. Copy .env.example to .env and add API keys.`

Run: `.venv/bin/pytest tests/unit/test_config.py -q`
Expected: `3 passed`.

- [ ] **Step 5: Run lint and commit**

Run: `.venv/bin/ruff check src tests`
Expected: `All checks passed!`

```bash
git add .gitignore .env.example pyproject.toml scripts/setup.command src/video_director tests/unit/test_config.py
git commit -m "chore: bootstrap local video director"
```

## Task 2: SQLite Schema, Transactions, and Migrations

**Files:**
- Create: `src/video_director/persistence/__init__.py`
- Create: `src/video_director/persistence/db.py`
- Create: `src/video_director/persistence/001_initial.sql`
- Test: `tests/integration/test_database.py`

**Interfaces:**
- Consumes: `Settings.data_dir`
- Produces: `Database(path: Path)`
- Produces: `Database.connect() -> Iterator[sqlite3.Connection]` (context-managed and always closed)
- Produces: `Database.transaction() -> Iterator[sqlite3.Connection]`
- Produces: `Database.migrate() -> None`

- [ ] **Step 1: Write failing database tests**

```python
# tests/integration/test_database.py
from pathlib import Path

from video_director.persistence.db import Database


def test_migration_creates_all_tables(tmp_path: Path) -> None:
    db = Database(tmp_path / "app.db")
    db.migrate()
    with db.connect() as conn:
        names = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
    assert mode.lower() == "wal"
    assert {
        "schema_migrations",
        "products",
        "product_images",
        "generation_runs",
        "run_stages",
        "artifacts",
        "review_revisions",
        "api_attempts",
    } <= names


def test_migration_is_idempotent(tmp_path: Path) -> None:
    db = Database(tmp_path / "app.db")
    db.migrate()
    db.migrate()
    with db.connect() as conn:
        count = conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0]
    assert count == 1
```

- [ ] **Step 2: Run tests and verify failure**

Run: `.venv/bin/pytest tests/integration/test_database.py -q`
Expected: FAIL because `video_director.persistence.db` does not exist.

- [ ] **Step 3: Add the initial schema and migration runner**

```sql
-- src/video_director/persistence/001_initial.sql
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS products (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT,
    user_notes TEXT NOT NULL DEFAULT '',
    analysis_json TEXT,
    analysis_status TEXT NOT NULL DEFAULT 'draft',
    confirmed_at TEXT,
    archived_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS product_images (
    id TEXT PRIMARY KEY,
    product_id TEXT NOT NULL REFERENCES products(id),
    kind TEXT NOT NULL,
    relative_path TEXT NOT NULL,
    sort_order INTEGER NOT NULL,
    mime_type TEXT NOT NULL,
    width INTEGER NOT NULL,
    height INTEGER NOT NULL,
    size_bytes INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS generation_runs (
    id TEXT PRIMARY KEY,
    product_id TEXT NOT NULL REFERENCES products(id),
    product_snapshot_json TEXT NOT NULL,
    creative_request TEXT NOT NULL DEFAULT '',
    requested_duration INTEGER NOT NULL,
    review_enabled INTEGER NOT NULL,
    country TEXT NOT NULL DEFAULT 'Malaysia',
    language TEXT NOT NULL DEFAULT 'ms-MY',
    status TEXT NOT NULL,
    current_stage TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    started_at TEXT,
    completed_at TEXT
);

CREATE TABLE IF NOT EXISTS run_stages (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES generation_runs(id),
    stage_name TEXT NOT NULL,
    status TEXT NOT NULL,
    attempt_count INTEGER NOT NULL DEFAULT 0,
    lease_owner TEXT,
    lease_expires_at TEXT,
    heartbeat_at TEXT,
    not_before_at TEXT,
    error_code TEXT,
    error_message TEXT,
    started_at TEXT,
    completed_at TEXT,
    UNIQUE(run_id, stage_name)
);

CREATE TABLE IF NOT EXISTS artifacts (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES generation_runs(id),
    stage_name TEXT NOT NULL,
    artifact_type TEXT NOT NULL,
    relative_path TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    size_bytes INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    superseded_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS review_revisions (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES generation_runs(id),
    version INTEGER NOT NULL,
    creative_request TEXT NOT NULL,
    storyboard_json TEXT NOT NULL,
    additional_requirements TEXT NOT NULL,
    final_prompt TEXT NOT NULL,
    approved_at TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(run_id, version)
);

CREATE TABLE IF NOT EXISTS api_attempts (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES generation_runs(id),
    stage_name TEXT NOT NULL,
    provider TEXT NOT NULL,
    operation TEXT NOT NULL,
    request_fingerprint TEXT NOT NULL,
    external_task_id TEXT,
    status TEXT NOT NULL,
    attempt_number INTEGER NOT NULL,
    request_summary_json TEXT NOT NULL,
    response_summary_json TEXT,
    error_code TEXT,
    error_message TEXT,
    duration_ms INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_runs_status ON generation_runs(status, created_at);
CREATE INDEX IF NOT EXISTS idx_stages_claim ON run_stages(status, lease_expires_at);
CREATE INDEX IF NOT EXISTS idx_attempts_external ON api_attempts(external_task_id);
```

```python
# src/video_director/persistence/db.py
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Iterator


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path

    def _open(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=30000")
        return conn

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = self._open()
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        conn = self._open()
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def migrate(self) -> None:
        schema_path = Path(__file__).with_name("001_initial.sql")
        with self.transaction() as conn:
            conn.executescript(schema_path.read_text(encoding="utf-8"))
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES(1, ?)",
                (datetime.now(UTC).isoformat(),),
            )
```

- [ ] **Step 4: Run database tests**

Run: `.venv/bin/pytest tests/integration/test_database.py -q`
Expected: `2 passed`.

- [ ] **Step 5: Commit**

```bash
git add src/video_director/persistence tests/integration/test_database.py
git commit -m "feat: add durable sqlite schema"
```

## Task 3: Artifact Storage, Hashing, Redaction, and Trash

**Files:**
- Create: `src/video_director/storage/__init__.py`
- Create: `src/video_director/storage/files.py`
- Create: `src/video_director/storage/redaction.py`
- Test: `tests/unit/test_storage.py`
- Test: `tests/unit/test_redaction.py`

**Interfaces:**
- Produces: `ArtifactStore(data_dir: Path)`
- Produces: `ArtifactStore.atomic_write(relative: Path, data: bytes) -> StoredFile`
- Produces: `ArtifactStore.snapshot_product_images(run_id: str, images: list[Path]) -> list[StoredFile]`
- Produces: `ArtifactStore.move_run_to_trash(run_id: str) -> Path`
- Produces: `redact(value: object, secrets: tuple[str, ...]) -> object`

- [ ] **Step 1: Write failing storage and redaction tests**

```python
# tests/unit/test_storage.py
from pathlib import Path

import pytest

from video_director.storage.files import ArtifactStore


def test_atomic_write_hashes_content(tmp_path: Path) -> None:
    store = ArtifactStore(tmp_path)
    stored = store.atomic_write(Path("runs/run-1/result.json"), b'{"ok":true}')
    assert stored.absolute_path.read_bytes() == b'{"ok":true}'
    assert stored.sha256 == "4062edaf750fb8074e7e83e0c9028c94e32468a8b6f1614774328ef045150f93"


def test_path_escape_is_rejected(tmp_path: Path) -> None:
    store = ArtifactStore(tmp_path)
    with pytest.raises(ValueError, match="escapes data directory"):
        store.atomic_write(Path("../secret.txt"), b"secret")
```

```python
# tests/unit/test_redaction.py
from video_director.storage.redaction import redact


def test_redact_masks_keys_and_nested_secret_values() -> None:
    value = {
        "Authorization": "Bearer ark-secret",
        "nested": {"api_key": "openai-secret", "safe": "gpt-5.6"},
    }
    result = redact(value, ("ark-secret", "openai-secret"))
    assert result == {
        "Authorization": "[REDACTED]",
        "nested": {"api_key": "[REDACTED]", "safe": "gpt-5.6"},
    }
```

- [ ] **Step 2: Run tests and verify failure**

Run: `.venv/bin/pytest tests/unit/test_storage.py tests/unit/test_redaction.py -q`
Expected: FAIL because storage modules do not exist.

- [ ] **Step 3: Implement focused storage primitives**

```python
# src/video_director/storage/files.py
from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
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

    def _resolve(self, relative: Path) -> Path:
        target = (self.data_dir / relative).resolve()
        if target != self.data_dir and self.data_dir not in target.parents:
            raise ValueError("path escapes data directory")
        return target

    def atomic_write(self, relative: Path, data: bytes) -> StoredFile:
        target = self._resolve(relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
            temporary = Path(handle.name)
        temporary.replace(target)
        return StoredFile(
            relative_path=relative,
            absolute_path=target,
            size_bytes=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
        )

    def snapshot_product_images(self, run_id: str, images: list[Path]) -> list[StoredFile]:
        stored: list[StoredFile] = []
        for index, source in enumerate(images, start=1):
            suffix = source.suffix.lower()
            relative = Path("runs") / run_id / "inputs" / f"product-reference-{index:02d}{suffix}"
            stored.append(self.atomic_write(relative, source.read_bytes()))
        return stored

    def move_run_to_trash(self, run_id: str) -> Path:
        source = self._resolve(Path("runs") / run_id)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        destination = self._resolve(Path("trash") / f"{run_id}-{stamp}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), str(destination))
        return destination
```

```python
# src/video_director/storage/redaction.py
from __future__ import annotations

SENSITIVE_KEYS = {"authorization", "api_key", "apikey", "token", "secret"}


def redact(value: object, secrets: tuple[str, ...]) -> object:
    if isinstance(value, dict):
        result: dict[object, object] = {}
        for key, item in value.items():
            normalized = str(key).lower().replace("-", "_")
            result[key] = (
                "[REDACTED]"
                if normalized in SENSITIVE_KEYS or normalized.endswith("_key")
                else redact(item, secrets)
            )
        return result
    if isinstance(value, list):
        return [redact(item, secrets) for item in value]
    if isinstance(value, tuple):
        return tuple(redact(item, secrets) for item in value)
    if isinstance(value, str):
        masked = value
        for secret in secrets:
            if secret:
                masked = masked.replace(secret, "[REDACTED]")
        return masked
    return value
```

- [ ] **Step 4: Run tests**

Run: `.venv/bin/pytest tests/unit/test_storage.py tests/unit/test_redaction.py -q`
Expected: `3 passed`.

- [ ] **Step 5: Commit**

```bash
git add src/video_director/storage tests/unit/test_storage.py tests/unit/test_redaction.py
git commit -m "feat: add safe artifact storage"
```

## Task 4: Domain Schemas and Product Repository

**Files:**
- Create: `src/video_director/domain/__init__.py`
- Create: `src/video_director/domain/models.py`
- Create: `src/video_director/domain/states.py`
- Create: `src/video_director/persistence/repos.py`
- Test: `tests/unit/test_domain_models.py`
- Test: `tests/integration/test_product_repository.py`

**Interfaces:**
- Produces: `ProductAnalysis`, `CreativePlan`, `Shot`, `Storyboard`
- Produces: `ProductRepository.create(name: str, user_notes: str) -> str`
- Produces: `ProductRepository.save_analysis(product_id: str, analysis: ProductAnalysis) -> None`
- Produces: `ProductRepository.confirm(product_id: str) -> None`
- Produces: `ProductRepository.get_snapshot(product_id: str) -> dict[str, object]`

- [ ] **Step 1: Write failing schema and repository tests**

```python
# tests/unit/test_domain_models.py
import pytest
from pydantic import ValidationError

from video_director.domain.models import ProductAnalysis


def test_product_analysis_requires_forbidden_claims() -> None:
    with pytest.raises(ValidationError):
        ProductAnalysis(
            category="drinkware",
            use_cases=["daily hydration"],
            shape_and_structure=["tall body"],
            colors_and_materials=["cream body"],
            brand_text=["ENJOY HAPPINESS"],
            identifying_parts=["oval handle"],
            allowed_selling_points=["easy to carry"],
            appearance_lock="Preserve the tall cream body and blue oval handle.",
        )
```

```python
# tests/integration/test_product_repository.py
from pathlib import Path

import pytest

from video_director.domain.models import ProductAnalysis
from video_director.persistence.db import Database
from video_director.persistence.repos import ProductRepository


def analysis() -> ProductAnalysis:
    return ProductAnalysis(
        category="drinkware",
        use_cases=["daily hydration"],
        shape_and_structure=["tall body"],
        colors_and_materials=["cream and blue"],
        brand_text=["ENJOY HAPPINESS"],
        identifying_parts=["oval handle", "straight straw"],
        allowed_selling_points=["single-hand carrying"],
        forbidden_claims=["leakproof", "insulated"],
        appearance_lock="Preserve color, body ratio, handle, lid, straw and printed text.",
    )


def test_confirmed_product_returns_immutable_snapshot(tmp_path: Path) -> None:
    db = Database(tmp_path / "app.db")
    db.migrate()
    repo = ProductRepository(db)
    product_id = repo.create("Travel cup", "No capacity claim")
    repo.save_analysis(product_id, analysis())
    repo.confirm(product_id)
    snapshot = repo.get_snapshot(product_id)
    assert snapshot["name"] == "Travel cup"
    assert snapshot["analysis"]["forbidden_claims"] == ["leakproof", "insulated"]


def test_unconfirmed_product_cannot_be_snapshotted(tmp_path: Path) -> None:
    db = Database(tmp_path / "app.db")
    db.migrate()
    repo = ProductRepository(db)
    product_id = repo.create("Draft", "")
    with pytest.raises(ValueError, match="not confirmed"):
        repo.get_snapshot(product_id)
```

- [ ] **Step 2: Run tests and verify failure**

Run: `.venv/bin/pytest tests/unit/test_domain_models.py tests/integration/test_product_repository.py -q`
Expected: FAIL because the domain models and repository do not exist.

- [ ] **Step 3: Implement exact domain schemas**

```python
# src/video_director/domain/models.py
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class ProductAnalysis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: str = Field(min_length=1)
    use_cases: list[str] = Field(min_length=1)
    shape_and_structure: list[str] = Field(min_length=1)
    colors_and_materials: list[str] = Field(min_length=1)
    brand_text: list[str]
    identifying_parts: list[str] = Field(min_length=1)
    allowed_selling_points: list[str] = Field(min_length=1)
    forbidden_claims: list[str]
    appearance_lock: str = Field(min_length=20)


class CreativePlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    malaysia_pain_points: list[str] = Field(min_length=1)
    selling_points: list[str] = Field(min_length=1)
    theme: str
    plot: str
    protagonist: str
    locations: list[str] = Field(min_length=1)
    film_style: str
    camera_language: list[str] = Field(min_length=1)
    lighting: str
    color_palette: str
    composition: str


class Shot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    number: int = Field(ge=1)
    start_seconds: float = Field(ge=0)
    end_seconds: float = Field(gt=0)
    framing: str
    action: str
    camera_move: str
    lighting: str
    dialogue_ms_my: str
    sound: str
    asset_aliases: list[str]


class Storyboard(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total_duration: int = Field(gt=0)
    shots: list[Shot] = Field(min_length=3, max_length=12)
```

```python
# src/video_director/domain/states.py
from enum import StrEnum


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    AWAITING_REVIEW = "awaiting_review"
    SUBMISSION_UNKNOWN = "submission_unknown"
    COMPLETED = "completed"
    COMPLETED_WITH_WARNINGS = "completed_with_warnings"
    FAILED = "failed"
    TRASHED = "trashed"


class StageStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    WAITING = "waiting"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class ErrorKind(StrEnum):
    CONFIGURATION = "configuration_error"
    INPUT = "input_error"
    TRANSIENT_PROVIDER = "transient_provider_error"
    MODERATION = "moderation_error"
    SUBMISSION_UNKNOWN = "submission_unknown"
    DOWNLOAD = "download_error"
    QUALITY_WARNING = "quality_warning"
```

- [ ] **Step 4: Implement repository methods with JSON round-tripping**

```python
# src/video_director/persistence/repos.py
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime

from video_director.domain.models import ProductAnalysis
from video_director.persistence.db import Database


def now() -> str:
    return datetime.now(UTC).isoformat()


class ProductRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def create(self, name: str, user_notes: str) -> str:
        product_id = str(uuid.uuid4())
        timestamp = now()
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO products(id,name,user_notes,created_at,updated_at) VALUES(?,?,?,?,?)",
                (product_id, name.strip(), user_notes.strip(), timestamp, timestamp),
            )
        return product_id

    def save_analysis(self, product_id: str, analysis: ProductAnalysis) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE products SET category=?,analysis_json=?,analysis_status='analyzed',updated_at=? WHERE id=?",
                (analysis.category, analysis.model_dump_json(), now(), product_id),
            )

    def confirm(self, product_id: str) -> None:
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT analysis_json FROM products WHERE id=? AND archived_at IS NULL",
                (product_id,),
            ).fetchone()
            if row is None or row["analysis_json"] is None:
                raise ValueError("product has no analysis")
            conn.execute(
                "UPDATE products SET analysis_status='confirmed',confirmed_at=?,updated_at=? WHERE id=?",
                (now(), now(), product_id),
            )

    def get_snapshot(self, product_id: str) -> dict[str, object]:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM products WHERE id=? AND archived_at IS NULL",
                (product_id,),
            ).fetchone()
        if row is None or row["analysis_status"] != "confirmed":
            raise ValueError("product is not confirmed")
        return {
            "id": row["id"],
            "name": row["name"],
            "user_notes": row["user_notes"],
            "analysis": json.loads(row["analysis_json"]),
            "confirmed_at": row["confirmed_at"],
        }
```

- [ ] **Step 5: Run tests and commit**

Run: `.venv/bin/pytest tests/unit/test_domain_models.py tests/integration/test_product_repository.py -q`
Expected: `3 passed`.

```bash
git add src/video_director/domain src/video_director/persistence/repos.py tests/unit/test_domain_models.py tests/integration/test_product_repository.py
git commit -m "feat: add product domain and repository"
```

## Task 5: OpenAI Structured Product Analysis

**Files:**
- Create: `src/video_director/providers/__init__.py`
- Create: `src/video_director/providers/errors.py`
- Create: `src/video_director/providers/openai_reasoning.py`
- Create: `src/video_director/services/__init__.py`
- Create: `src/video_director/services/products.py`
- Modify: `src/video_director/persistence/repos.py`
- Test: `tests/unit/test_product_analysis_service.py`
- Test: `tests/integration/test_openai_reasoning_provider.py`

**Interfaces:**
- Consumes: `Settings`, `ProductAnalysis`, `ProductRepository`
- Produces: `StructuredReasoning.generate(schema_type, instructions, text, image_paths) -> BaseModel`
- Produces: `ProductService.analyze(product_id: str, image_paths: list[Path]) -> ProductAnalysis`
- Produces: `ProductRepository.get_editable(product_id: str) -> dict[str, object]`

- [ ] **Step 1: Write the failing service test with a fake provider**

```python
# tests/unit/test_product_analysis_service.py
from pathlib import Path

from video_director.domain.models import ProductAnalysis
from video_director.services.products import ProductService


class FakeProducts:
    def __init__(self) -> None:
        self.saved: ProductAnalysis | None = None

    def get_editable(self, product_id: str) -> dict[str, object]:
        return {"id": product_id, "name": "Travel cup", "user_notes": "No capacity claim"}

    def save_analysis(self, product_id: str, analysis: ProductAnalysis) -> None:
        self.saved = analysis


class FakeReasoning:
    def generate(self, schema_type, instructions, text, image_paths):
        assert "Do not invent" in instructions
        assert "Travel cup" in text
        assert image_paths == [Path("cup.png")]
        return ProductAnalysis(
            category="drinkware",
            use_cases=["daily hydration"],
            shape_and_structure=["tall body"],
            colors_and_materials=["cream and blue"],
            brand_text=["ENJOY HAPPINESS"],
            identifying_parts=["oval handle"],
            allowed_selling_points=["single-hand carrying"],
            forbidden_claims=["leakproof", "insulated"],
            appearance_lock="Preserve all visible proportions, colors, handle and printed text.",
        )


def test_analyze_saves_structured_result() -> None:
    products = FakeProducts()
    result = ProductService(products, FakeReasoning()).analyze("p1", [Path("cup.png")])
    assert result.category == "drinkware"
    assert products.saved == result
```

- [ ] **Step 2: Run the service test and verify failure**

Run: `.venv/bin/pytest tests/unit/test_product_analysis_service.py -q`
Expected: FAIL because `video_director.services.products` does not exist.

- [ ] **Step 3: Implement the provider and service**

```python
# src/video_director/providers/errors.py
class TransientProviderError(RuntimeError):
    pass


class ModerationError(RuntimeError):
    pass


class SubmissionUnknownError(RuntimeError):
    pass


class DeferredStage(RuntimeError):
    def __init__(self, delay_seconds: int) -> None:
        super().__init__(f"defer stage for {delay_seconds} seconds")
        self.delay_seconds = delay_seconds
```

```python
# src/video_director/providers/openai_reasoning.py
from __future__ import annotations

import base64
import mimetypes
from pathlib import Path
from typing import TypeVar

from openai import APIConnectionError, APITimeoutError, InternalServerError, OpenAI, RateLimitError
from pydantic import BaseModel

from video_director.config import Settings
from video_director.providers.errors import TransientProviderError

SchemaT = TypeVar("SchemaT", bound=BaseModel)


class OpenAIReasoningProvider:
    def __init__(self, settings: Settings, client: OpenAI | None = None) -> None:
        self.settings = settings
        self.client = client or OpenAI(
            api_key=settings.openai_api_key.get_secret_value(),
            base_url=settings.openai_base_url,
        )

    def generate(
        self,
        schema_type: type[SchemaT],
        instructions: str,
        text: str,
        image_paths: list[Path],
    ) -> SchemaT:
        content: list[dict[str, object]] = [{"type": "input_text", "text": text}]
        for path in image_paths:
            mime = mimetypes.guess_type(path.name)[0] or "image/png"
            encoded = base64.b64encode(path.read_bytes()).decode("ascii")
            content.append(
                {"type": "input_image", "image_url": f"data:{mime};base64,{encoded}"}
            )
        schema = schema_type.model_json_schema()
        try:
            response = self.client.responses.create(
                model=self.settings.openai_reasoning_model,
                reasoning={"effort": self.settings.openai_reasoning_effort},
                instructions=instructions,
                input=[{"role": "user", "content": content}],
                text={
                    "format": {
                        "type": "json_schema",
                        "name": schema_type.__name__,
                        "strict": True,
                        "schema": schema,
                    }
                },
            )
        except (APIConnectionError, APITimeoutError, InternalServerError, RateLimitError) as error:
            raise TransientProviderError(str(error)) from error
        return schema_type.model_validate_json(response.output_text)
```

```python
# src/video_director/services/products.py
from pathlib import Path
from typing import Protocol

from video_director.domain.models import ProductAnalysis


PRODUCT_ANALYSIS_INSTRUCTIONS = """You analyze product reference images.
Return only facts visible in the images or explicitly provided by the user.
Do not invent capacity, certifications, leak resistance, insulation, medical effects,
performance claims, materials, or functions. Put every uncertain claim in forbidden_claims.
Write appearance_lock so a video model can preserve visible shape, proportions, colors,
parts, packaging and existing brand text across shots."""


class ProductWriter(Protocol):
    def get_editable(self, product_id: str) -> dict[str, object]:
        raise NotImplementedError

    def save_analysis(self, product_id: str, analysis: ProductAnalysis) -> None:
        raise NotImplementedError


class Reasoning(Protocol):
    def generate(self, schema_type, instructions, text, image_paths):
        raise NotImplementedError


class ProductService:
    def __init__(self, products: ProductWriter, reasoning: Reasoning) -> None:
        self.products = products
        self.reasoning = reasoning

    def analyze(self, product_id: str, image_paths: list[Path]) -> ProductAnalysis:
        product = self.products.get_editable(product_id)
        text = f"Product name: {product['name']}\nUser notes: {product['user_notes']}"
        analysis = self.reasoning.generate(
            ProductAnalysis,
            PRODUCT_ANALYSIS_INSTRUCTIONS,
            text,
            image_paths,
        )
        self.products.save_analysis(product_id, analysis)
        return analysis
```

Add this exact repository method:

```python
def get_editable(self, product_id: str) -> dict[str, object]:
    with self.db.connect() as conn:
        row = conn.execute(
            "SELECT id,name,user_notes,analysis_status FROM products WHERE id=? AND archived_at IS NULL",
            (product_id,),
        ).fetchone()
    if row is None:
        raise KeyError(product_id)
    return dict(row)
```

- [ ] **Step 4: Test the real adapter shape without network**

```python
# tests/integration/test_openai_reasoning_provider.py
from pathlib import Path
from types import SimpleNamespace

from pydantic import SecretStr

from video_director.config import Settings
from video_director.domain.models import ProductAnalysis
from video_director.providers.openai_reasoning import OpenAIReasoningProvider


class FakeResponses:
    def __init__(self) -> None:
        self.kwargs = None

    def create(self, **kwargs):
        self.kwargs = kwargs
        return SimpleNamespace(output_text=ProductAnalysis(
            category="drinkware",
            use_cases=["hydration"],
            shape_and_structure=["tall body"],
            colors_and_materials=["cream"],
            brand_text=[],
            identifying_parts=["handle"],
            allowed_selling_points=["portable"],
            forbidden_claims=["leakproof"],
            appearance_lock="Preserve the visible body, handle, lid, straw, color and proportions.",
        ).model_dump_json())


def test_provider_uses_responses_structured_output(tmp_path: Path) -> None:
    image = tmp_path / "p.png"
    image.write_bytes(b"png")
    responses = FakeResponses()
    client = SimpleNamespace(responses=responses)
    settings = Settings(
        data_dir=tmp_path,
        openai_api_key=SecretStr("x"),
        ark_api_key=SecretStr("y"),
    )
    provider = OpenAIReasoningProvider(settings, client=client)
    result = provider.generate(ProductAnalysis, "rules", "product", [image])
    assert result.category == "drinkware"
    assert responses.kwargs["text"]["format"]["strict"] is True
    assert responses.kwargs["input"][0]["content"][1]["type"] == "input_image"
```

Run: `.venv/bin/pytest tests/unit/test_product_analysis_service.py tests/integration/test_openai_reasoning_provider.py -q`
Expected: `2 passed`.

- [ ] **Step 5: Commit**

```bash
git add src/video_director/providers src/video_director/services src/video_director/persistence/repos.py tests/unit/test_product_analysis_service.py tests/integration/test_openai_reasoning_provider.py
git commit -m "feat: analyze products with structured outputs"
```

## Task 6: Product Image Repository and Product Library Web UI

**Files:**
- Create: `src/video_director/web/__init__.py`
- Create: `src/video_director/web/app.py`
- Create: `src/video_director/web/dependencies.py`
- Create: `src/video_director/web/routes/__init__.py`
- Create: `src/video_director/web/routes/products.py`
- Create: `src/video_director/web/templates/base.html`
- Create: `src/video_director/web/templates/products/index.html`
- Create: `src/video_director/web/templates/products/form.html`
- Create: `src/video_director/web/templates/products/detail.html`
- Create: `src/video_director/web/static/css/app.css`
- Create: `src/video_director/web/static/vendor/htmx.min.js`
- Modify: `src/video_director/persistence/repos.py`
- Test: `tests/integration/test_product_routes.py`

**Interfaces:**
- Produces: `ProductImageRepository.add(product_id, kind, relative_path, mime_type, width, height, size_bytes, sha256, sort_order) -> str`
- Produces: `ProductImageRepository.list_paths(product_id: str) -> list[Path]`
- Produces: `create_app(services: AppServices) -> FastAPI`
- Produces routes: `GET /products`, `POST /products`, `POST /products/{id}/analyze`, `POST /products/{id}/confirm`, `POST /products/{id}/archive`
- Produces routes: `POST /products/{id}/analysis`, `POST /products/{id}/images`, `POST /products/{id}/images/order`, `POST /products/{id}/images/{image_id}/delete`

- [ ] **Step 1: Write failing route tests**

```python
# tests/integration/test_product_routes.py
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import SecretStr

from video_director.config import Settings
from video_director.persistence.db import Database
from video_director.persistence.repos import ProductImageRepository, ProductRepository
from video_director.storage.files import ArtifactStore
from video_director.web.app import create_app
from video_director.web.dependencies import AppServices


def image_bytes() -> bytes:
    handle = BytesIO()
    Image.new("RGB", (64, 64), "white").save(handle, format="PNG")
    return handle.getvalue()


class FakeProductService:
    def analyze(self, product_id, image_paths):
        return None


@pytest.fixture
def app_services(tmp_path: Path) -> AppServices:
    settings = Settings(
        data_dir=tmp_path,
        openai_api_key=SecretStr("openai"),
        ark_api_key=SecretStr("ark"),
    )
    database = Database(tmp_path / "app.db")
    database.migrate()
    return AppServices(
        settings=settings,
        products=ProductRepository(database),
        product_images=ProductImageRepository(database, tmp_path),
        product_service=FakeProductService(),
        store=ArtifactStore(tmp_path),
    )


def test_create_product_redirects_to_detail(app_services: AppServices) -> None:
    client = TestClient(create_app(app_services))
    response = client.post(
        "/products",
        data={"name": "Travel cup", "user_notes": "No capacity claim"},
        files=[("images", ("main.png", image_bytes(), "image/png"))],
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"].startswith("/products/")


def test_invalid_image_is_rejected(app_services: AppServices) -> None:
    client = TestClient(create_app(app_services))
    response = client.post(
        "/products",
        data={"name": "Broken", "user_notes": ""},
        files=[("images", ("bad.png", b"not-an-image", "image/png"))],
    )
    assert response.status_code == 422
    assert "无法解码" in response.text
```

- [ ] **Step 2: Run tests and verify failure**

Run: `.venv/bin/pytest tests/integration/test_product_routes.py -q`
Expected: FAIL because the web application does not exist.

- [ ] **Step 3: Implement image metadata persistence and upload validation**

Add `ProductImageRepository` to `persistence/repos.py` with these exact methods:

```python
class ProductImageRepository:
    def __init__(self, db: Database, data_dir: Path) -> None:
        self.db = db
        self.data_dir = data_dir

    def add(
        self,
        product_id: str,
        kind: str,
        relative_path: str,
        mime_type: str,
        width: int,
        height: int,
        size_bytes: int,
        sha256: str,
        sort_order: int,
    ) -> str:
        image_id = str(uuid.uuid4())
        with self.db.transaction() as conn:
            conn.execute(
                """INSERT INTO product_images(
                   id,product_id,kind,relative_path,sort_order,mime_type,width,height,
                   size_bytes,sha256,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (image_id, product_id, kind, relative_path, sort_order, mime_type,
                 width, height, size_bytes, sha256, now()),
            )
        return image_id

    def list_paths(self, product_id: str) -> list[Path]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT relative_path FROM product_images WHERE product_id=? ORDER BY sort_order,id",
                (product_id,),
            ).fetchall()
        paths = [(self.data_dir / row["relative_path"]).resolve() for row in rows]
        root = self.data_dir.resolve()
        if any(path != root and root not in path.parents for path in paths):
            raise ValueError("product image path escapes data directory")
        return paths
```

- [ ] **Step 4: Implement the application factory, product routes, and minimum templates**

```python
# src/video_director/web/dependencies.py
from dataclasses import dataclass

from video_director.config import Settings
from video_director.persistence.repos import ProductImageRepository, ProductRepository
from video_director.services.products import ProductService
from video_director.storage.files import ArtifactStore


@dataclass
class AppServices:
    settings: Settings
    products: ProductRepository
    product_images: ProductImageRepository
    product_service: ProductService
    store: ArtifactStore
```

```python
# src/video_director/web/app.py
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from video_director.web.dependencies import AppServices
from video_director.web.routes import products


def create_app(services: AppServices) -> FastAPI:
    app = FastAPI(title="AI Video Director")
    app.state.services = services
    app.include_router(products.router)
    app.mount("/static", StaticFiles(directory=products.STATIC_DIR), name="static")
    return app
```

Implement the route module with the following complete create/analyze/confirm/archive behavior:

```python
# src/video_director/web/routes/products.py
from __future__ import annotations

import hashlib
from io import BytesIO
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from PIL import Image, UnidentifiedImageError

TEMPLATE_DIR = Path(__file__).parents[1] / "templates"
STATIC_DIR = Path(__file__).parents[1] / "static"
templates = Jinja2Templates(directory=TEMPLATE_DIR)
router = APIRouter(prefix="/products")


def decode_upload(filename: str, payload: bytes) -> tuple[str, int, int, str]:
    if len(payload) > 30 * 1024 * 1024:
        raise HTTPException(422, "单张图片不能超过30MB")
    try:
        with Image.open(BytesIO(payload)) as image:
            image.verify()
        with Image.open(BytesIO(payload)) as image:
            mime = Image.MIME.get(image.format or "")
            width, height = image.size
            extension = ".jpg" if image.format == "JPEG" else f".{image.format.lower()}"
    except (UnidentifiedImageError, OSError) as error:
        raise HTTPException(422, "图片无法解码") from error
    if mime not in {"image/png", "image/jpeg", "image/webp"}:
        raise HTTPException(422, "只支持PNG、JPEG和WebP")
    return mime, width, height, extension


@router.get("", response_class=HTMLResponse)
def list_products(request: Request) -> HTMLResponse:
    products = request.app.state.services.products.list_active()
    return templates.TemplateResponse(request, "products/index.html", {"products": products})


@router.get("/new", response_class=HTMLResponse)
def new_product(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(request, "products/form.html", {})


@router.get("/{product_id}/images/{index}")
def product_image(request: Request, product_id: str, index: int) -> FileResponse:
    images = request.app.state.services.product_images.list_paths(product_id)
    if index < 0 or index >= len(images):
        raise HTTPException(404, "图片不存在")
    return FileResponse(images[index])


@router.get("/{product_id}", response_class=HTMLResponse)
def product_detail(request: Request, product_id: str) -> HTMLResponse:
    services = request.app.state.services
    product = services.products.get_editable(product_id)
    images = services.product_images.list_paths(product_id)
    return templates.TemplateResponse(
        request,
        "products/detail.html",
        {"product": product, "images": images},
    )


@router.post("")
async def create_product(
    request: Request,
    name: Annotated[str, Form()],
    user_notes: Annotated[str, Form()] = "",
    images: Annotated[list[UploadFile], File()] = [],
) -> RedirectResponse:
    services = request.app.state.services
    if not name.strip() or not images:
        raise HTTPException(422, "产品名称和至少一张图片为必填项")
    decoded: list[tuple[UploadFile, bytes, str, int, int, str]] = []
    for upload in images:
        payload = await upload.read()
        mime, width, height, extension = decode_upload(upload.filename or "image", payload)
        decoded.append((upload, payload, mime, width, height, extension))
    product_id = services.products.create(name, user_notes)
    for index, (_upload, payload, mime, width, height, extension) in enumerate(decoded):
        relative = Path("products") / product_id / "originals" / f"{uuid4()}{extension}"
        stored = services.store.atomic_write(relative, payload)
        services.product_images.add(
            product_id=product_id,
            kind="main" if index == 0 else "reference",
            relative_path=str(relative),
            mime_type=mime,
            width=width,
            height=height,
            size_bytes=stored.size_bytes,
            sha256=hashlib.sha256(payload).hexdigest(),
            sort_order=index,
        )
    return RedirectResponse(f"/products/{product_id}", status_code=303)


@router.post("/{product_id}/analyze")
def analyze_product(request: Request, product_id: str) -> RedirectResponse:
    services = request.app.state.services
    services.product_service.analyze(product_id, services.product_images.list_paths(product_id))
    return RedirectResponse(f"/products/{product_id}", status_code=303)


@router.post("/{product_id}/confirm")
def confirm_product(request: Request, product_id: str) -> RedirectResponse:
    request.app.state.services.products.confirm(product_id)
    return RedirectResponse(f"/products/{product_id}", status_code=303)


@router.post("/{product_id}/archive")
def archive_product(request: Request, product_id: str) -> RedirectResponse:
    request.app.state.services.products.archive(product_id)
    return RedirectResponse("/products", status_code=303)
```

Complete the edit operations with these fixed contracts:

| Route | Validation and effect |
|---|---|
| `POST /products/{id}/analysis` | Parse the `analysis_json` form field with `ProductAnalysis.model_validate_json`, save it through `save_analysis`, and return 422 without changing the row when invalid. |
| `POST /products/{id}/images` | Reuse `decode_upload`, append validated images after the current maximum `sort_order`, and never accept a user-supplied target path. |
| `POST /products/{id}/images/order` | Accept a comma-separated list of image UUIDs, require it to be an exact permutation of the product's current images, then update all sort positions in one transaction. |
| `POST /products/{id}/images/{image_id}/delete` | Reject deletion of the final remaining image; move the file under `data/trash/product-images/` before deleting its database row. |

Extend `ProductImageRepository` with `list_rows(product_id)`, `reorder(product_id, ordered_ids)`, and `remove(product_id, image_id)`. Extend `ArtifactStore` with `move_file_to_trash(relative_path, "product-images")`; it must resolve both source and destination under `data/`. Add route tests for invalid analysis JSON, a non-permutation reorder, final-image deletion, and successful append/reorder/delete. The product detail template must render the editable analysis JSON, upload form, ordering controls, and image delete controls, and link to `/runs?product_id={id}` for product history.

Add these repository methods so every route above has a defined dependency:

```python
def list_active(self) -> list[dict[str, object]]:
    with self.db.connect() as conn:
        rows = conn.execute(
            "SELECT id,name,category,analysis_status FROM products WHERE archived_at IS NULL ORDER BY updated_at DESC"
        ).fetchall()
    return [dict(row) for row in rows]

def list_confirmed(self) -> list[dict[str, object]]:
    with self.db.connect() as conn:
        rows = conn.execute(
            """SELECT id,name,category,analysis_json FROM products
               WHERE archived_at IS NULL AND analysis_status='confirmed'
               ORDER BY updated_at DESC"""
        ).fetchall()
    result = [dict(row) for row in rows]
    for item in result:
        item["analysis"] = json.loads(str(item.pop("analysis_json")))
    return result

def archive(self, product_id: str) -> None:
    with self.db.transaction() as conn:
        updated = conn.execute(
            "UPDATE products SET archived_at=?,updated_at=? WHERE id=? AND archived_at IS NULL",
            (now(), now(), product_id),
        ).rowcount
    if updated != 1:
        raise KeyError(product_id)
```

```html
<!-- src/video_director/web/templates/base.html -->
<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>AI Video Director</title>
  <link rel="stylesheet" href="/static/css/app.css">
  <script defer src="/static/vendor/htmx.min.js"></script>
</head>
<body>
  <nav><a href="/products">产品库</a><a href="/runs/new">开始生成</a><a href="/runs">任务记录</a><a href="/system">系统状态</a></nav>
  <main>{% block content %}{% endblock %}</main>
</body>
</html>
```

```html
<!-- src/video_director/web/templates/products/index.html -->
{% extends "base.html" %}
{% block content %}
<header><h1>产品库</h1><a class="button" href="/products/new">新增产品</a></header>
<section class="grid">
  {% for product in products %}
  <a class="card" href="/products/{{ product.id }}">
    <strong>{{ product.name }}</strong>
    <span>{{ product.analysis_status }}</span>
  </a>
  {% else %}
  <p>还没有产品，请先新增产品。</p>
  {% endfor %}
</section>
{% endblock %}
```

```html
<!-- src/video_director/web/templates/products/form.html -->
{% extends "base.html" %}
{% block content %}
<h1>新增产品</h1>
<form method="post" action="/products" enctype="multipart/form-data">
  <label>产品名称<input name="name" required></label>
  <label>事实与禁用宣称<textarea name="user_notes"></textarea></label>
  <label>产品图片<input type="file" name="images" accept="image/png,image/jpeg,image/webp" multiple required></label>
  <button>保存产品</button>
</form>
{% endblock %}
```

```html
<!-- src/video_director/web/templates/products/detail.html -->
{% extends "base.html" %}
{% block content %}
<header><h1>{{ product.name }}</h1><span>{{ product.analysis_status }}</span></header>
<section class="grid">
  {% for image in images %}<img src="/products/{{ product.id }}/images/{{ loop.index0 }}" alt="产品参考图">{% endfor %}
</section>
<form method="post" action="/products/{{ product.id }}/analyze"><button>自动分析</button></form>
<form method="post" action="/products/{{ product.id }}/confirm"><button>确认产品资料</button></form>
<form method="post" action="/products/{{ product.id }}/archive"><button>归档产品</button></form>
{% endblock %}
```

```css
/* src/video_director/web/static/css/app.css */
:root { color-scheme: light; font-family: system-ui, sans-serif; background: #f5f6f8; color: #172033; }
body { margin: 0; }
nav { display: flex; gap: 1rem; padding: 1rem 2rem; background: #172033; }
nav a { color: white; text-decoration: none; }
main { max-width: 1080px; margin: auto; padding: 2rem; }
header, .grid { display: flex; gap: 1rem; flex-wrap: wrap; align-items: center; }
.card, form, section { background: white; border-radius: 12px; padding: 1rem; }
label { display: grid; gap: .4rem; margin-bottom: 1rem; }
input, textarea, select, button { font: inherit; padding: .7rem; }
img, video { max-width: 100%; border-radius: 10px; }
.button, button { background: #2457e6; color: white; border: 0; border-radius: 8px; text-decoration: none; }
```

Vendor HTMX without a Node build:

Run: `mkdir -p src/video_director/web/static/vendor && curl --fail --location https://unpkg.com/htmx.org@2.0.8/dist/htmx.min.js --output src/video_director/web/static/vendor/htmx.min.js`
Expected: file exists and contains `htmx`.

- [ ] **Step 5: Run route tests and commit**

Run: `.venv/bin/pytest tests/integration/test_product_routes.py -q`
Expected: all create, analysis-edit, upload, reorder, delete, confirm, archive, and history-link route tests PASS.

```bash
git add src/video_director/web src/video_director/persistence/repos.py tests/integration/test_product_routes.py
git commit -m "feat: add local product library"
```

## Task 7: Run Repository, Stage Machine, Leases, and Recovery

**Files:**
- Create: `src/video_director/workflow/__init__.py`
- Create: `src/video_director/workflow/machine.py`
- Modify: `src/video_director/persistence/repos.py`
- Test: `tests/unit/test_state_machine.py`
- Test: `tests/integration/test_run_leases.py`

**Interfaces:**
- Produces: `STAGE_ORDER: tuple[str, ...]`
- Produces: `next_stage(current: str, review_enabled: bool) -> str | None`
- Produces: `RunRepository.create_run(product_id, product_snapshot, creative_request, duration, review_enabled, idempotency_key) -> str`
- Produces: `RunRepository.claim_next(owner: str, lease_seconds: int) -> sqlite3.Row | None`
- Produces: `RunRepository.complete_stage(run_id: str, stage: str) -> None`
- Produces: `RunRepository.recover_expired(now_iso: str) -> int`
- Produces: `RunRepository.get(run_id: str) -> dict[str, object]`
- Produces: `RunRepository.current_stage(run_id: str) -> str`
- Produces: bounded retry, terminal failure, and immediate recovery helpers used by `Worker`

- [ ] **Step 1: Write failing transition and lease tests**

```python
# tests/unit/test_state_machine.py
from video_director.workflow.machine import next_stage


def test_review_mode_pauses_once_before_submission() -> None:
    assert next_stage("compile_seedance_request", review_enabled=True) == "awaiting_review"
    assert next_stage("awaiting_review", review_enabled=True) == "submit_seedance"


def test_default_mode_skips_review() -> None:
    assert next_stage("compile_seedance_request", review_enabled=False) == "submit_seedance"
```

```python
# tests/integration/test_run_leases.py
from pathlib import Path

from video_director.persistence.db import Database
from video_director.persistence.repos import RunRepository


def test_only_one_owner_claims_stage(tmp_path: Path) -> None:
    db = Database(tmp_path / "app.db")
    db.migrate()
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO products(id,name,analysis_status,created_at,updated_at) VALUES('p1','P','confirmed','now','now')"
        )
    repo = RunRepository(db)
    run_id = repo.create_run("p1", {"name": "P"}, "", 15, False, "key-1")
    first = repo.claim_next("worker-a", 60)
    second = repo.claim_next("worker-b", 60)
    assert first["run_id"] == run_id
    assert second is None


def test_expired_normal_stage_returns_to_pending(tmp_path: Path) -> None:
    db = Database(tmp_path / "app.db")
    db.migrate()
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO products(id,name,analysis_status,created_at,updated_at) VALUES('p1','P','confirmed','now','now')"
        )
    repo = RunRepository(db)
    repo.create_run("p1", {"name": "P"}, "", 15, False, "key-2")
    repo.claim_next("dead-worker", -1)
    assert repo.recover_expired("9999-12-31T00:00:00+00:00") == 1
```

- [ ] **Step 2: Run tests and verify failure**

Run: `.venv/bin/pytest tests/unit/test_state_machine.py tests/integration/test_run_leases.py -q`
Expected: FAIL because the state machine and run repository do not exist.

- [ ] **Step 3: Implement the explicit transition table**

```python
# src/video_director/workflow/machine.py
STAGE_ORDER = (
    "prepare_input",
    "generate_creative_plan",
    "compile_board_prompt",
    "generate_board",
    "generate_storyboard",
    "compile_seedance_request",
    "awaiting_review",
    "submit_seedance",
    "poll_seedance",
    "download_video",
    "validate_media",
)


def next_stage(current: str, review_enabled: bool) -> str | None:
    if current == "compile_seedance_request" and not review_enabled:
        return "submit_seedance"
    index = STAGE_ORDER.index(current)
    return STAGE_ORDER[index + 1] if index + 1 < len(STAGE_ORDER) else None
```

- [ ] **Step 4: Implement run creation, atomic claim, completion, and recovery**

`RunRepository.create_run` inserts one pending `prepare_input` stage and waiting rows for later stages. It omits `awaiting_review` when review is disabled.

```python
class RunRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def create_run(
        self,
        product_id: str,
        product_snapshot: dict[str, object],
        creative_request: str,
        duration: int,
        review_enabled: bool,
        idempotency_key: str,
    ) -> str:
        run_id = str(uuid.uuid4())
        timestamp = now()
        stages = [name for name in STAGE_ORDER if review_enabled or name != "awaiting_review"]
        with self.db.transaction() as conn:
            conn.execute(
                """INSERT INTO generation_runs(
                   id,product_id,product_snapshot_json,creative_request,requested_duration,
                   review_enabled,status,current_stage,idempotency_key,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (run_id, product_id, json.dumps(product_snapshot), creative_request, duration,
                 int(review_enabled), "queued", "prepare_input", idempotency_key, timestamp),
            )
            for index, stage in enumerate(stages):
                conn.execute(
                    "INSERT INTO run_stages(id,run_id,stage_name,status) VALUES(?,?,?,?)",
                    (str(uuid.uuid4()), run_id, stage, "pending" if index == 0 else "waiting"),
                )
        return run_id

    def claim_next(self, owner: str, lease_seconds: int):
        claimed_at = datetime.now(UTC)
        lease_expires_at = (claimed_at + timedelta(seconds=lease_seconds)).isoformat()
        with self.db.transaction() as conn:
            row = conn.execute(
                """SELECT s.* FROM run_stages s
                   JOIN generation_runs r ON r.id=s.run_id
                   WHERE s.status='pending' AND r.status IN ('queued','running')
                     AND (s.not_before_at IS NULL OR s.not_before_at<=?)
                   ORDER BY r.created_at,s.rowid LIMIT 1""",
                (claimed_at.isoformat(),),
            ).fetchone()
            if row is None:
                return None
            updated = conn.execute(
                """UPDATE run_stages
                   SET status='running',lease_owner=?,lease_expires_at=?,heartbeat_at=?,
                       not_before_at=NULL,attempt_count=attempt_count+1,
                       started_at=COALESCE(started_at,?)
                   WHERE id=? AND status='pending'""",
                (owner, lease_expires_at, claimed_at.isoformat(), claimed_at.isoformat(), row["id"]),
            ).rowcount
            if updated != 1:
                return None
            conn.execute(
                "UPDATE generation_runs SET status='running',current_stage=?,started_at=COALESCE(started_at,?) WHERE id=?",
                (row["stage_name"], claimed_at.isoformat(), row["run_id"]),
            )
            return conn.execute("SELECT * FROM run_stages WHERE id=?", (row["id"],)).fetchone()

    def complete_stage(self, run_id: str, stage: str) -> None:
        with self.db.transaction() as conn:
            run = conn.execute("SELECT * FROM generation_runs WHERE id=?", (run_id,)).fetchone()
            if run is None:
                raise KeyError(run_id)
            conn.execute(
                "UPDATE run_stages SET status='succeeded',completed_at=?,lease_owner=NULL,lease_expires_at=NULL WHERE run_id=? AND stage_name=?",
                (now(), run_id, stage),
            )
            if stage == "validate_media" and run["status"] in {
                "completed", "completed_with_warnings"
            }:
                return
            following = next_stage(stage, bool(run["review_enabled"]))
            if following is None:
                conn.execute(
                    "UPDATE generation_runs SET status='completed',completed_at=? WHERE id=?",
                    (now(), run_id),
                )
            elif following == "awaiting_review":
                conn.execute(
                    "UPDATE generation_runs SET status='awaiting_review',current_stage=? WHERE id=?",
                    (following, run_id),
                )
            else:
                conn.execute(
                    "UPDATE run_stages SET status='pending' WHERE run_id=? AND stage_name=?",
                    (run_id, following),
                )
                conn.execute(
                    "UPDATE generation_runs SET status='running',current_stage=? WHERE id=?",
                    (following, run_id),
                )

    def recover_expired(self, now_iso: str) -> int:
        recovered = 0
        with self.db.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM run_stages WHERE status='running' AND lease_expires_at<?",
                (now_iso,),
            ).fetchall()
            for row in rows:
                if row["stage_name"] != "submit_seedance":
                    conn.execute(
                        "UPDATE run_stages SET status='pending',lease_owner=NULL,lease_expires_at=NULL WHERE id=?",
                        (row["id"],),
                    )
                else:
                    attempt = conn.execute(
                        "SELECT external_task_id FROM api_attempts WHERE run_id=? AND stage_name='submit_seedance' ORDER BY created_at DESC LIMIT 1",
                        (row["run_id"],),
                    ).fetchone()
                    if attempt and attempt["external_task_id"]:
                        conn.execute(
                            "UPDATE run_stages SET status='succeeded',completed_at=? WHERE id=?",
                            (now(), row["id"]),
                        )
                        conn.execute(
                            "UPDATE run_stages SET status='pending' WHERE run_id=? AND stage_name='poll_seedance'",
                            (row["run_id"],),
                        )
                        conn.execute(
                            "UPDATE generation_runs SET current_stage='poll_seedance' WHERE id=?",
                            (row["run_id"],),
                        )
                    else:
                        conn.execute(
                            "UPDATE run_stages SET status='failed',error_code='submission_unknown' WHERE id=?",
                            (row["id"],),
                        )
                        conn.execute(
                            "UPDATE generation_runs SET status='submission_unknown' WHERE id=?",
                            (row["run_id"],),
                        )
                recovered += 1
        return recovered

    def get(self, run_id: str) -> dict[str, object]:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM generation_runs WHERE id=?", (run_id,)
            ).fetchone()
        if row is None:
            raise KeyError(run_id)
        return dict(row)

    def current_stage(self, run_id: str) -> str:
        return str(self.get(run_id)["current_stage"])

    def pending_stage_names(self, run_id: str) -> list[str]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT stage_name FROM run_stages WHERE run_id=? AND status='pending' ORDER BY rowid",
                (run_id,),
            ).fetchall()
        return [str(row["stage_name"]) for row in rows]

    def fail_or_retry(self, claimed, message: str, delay_seconds: int | None) -> None:
        with self.db.transaction() as conn:
            if delay_seconds is None:
                conn.execute(
                    """UPDATE run_stages SET status='failed',error_code='retry_exhausted',
                       error_message=?,lease_owner=NULL,lease_expires_at=NULL WHERE id=?""",
                    (message, claimed["id"]),
                )
                conn.execute(
                    "UPDATE generation_runs SET status='failed' WHERE id=?",
                    (claimed["run_id"],),
                )
                return
            not_before = (
                datetime.now(UTC) + timedelta(seconds=delay_seconds)
            ).isoformat()
            conn.execute(
                """UPDATE run_stages SET status='pending',not_before_at=?,error_message=?,
                   lease_owner=NULL,lease_expires_at=NULL WHERE id=?""",
                (not_before, message, claimed["id"]),
            )

    def fail_stage(self, claimed, code: str, message: str) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                """UPDATE run_stages SET status='failed',error_code=?,error_message=?,
                   lease_owner=NULL,lease_expires_at=NULL WHERE id=?""",
                (code, message, claimed["id"]),
            )
            conn.execute(
                "UPDATE generation_runs SET status='failed' WHERE id=?",
                (claimed["run_id"],),
            )

    def recover_expired_now(self) -> int:
        return self.recover_expired(datetime.now(UTC).isoformat())
```

Import `json`, `uuid`, `timedelta`, `datetime`, `UTC`, `STAGE_ORDER`, and `next_stage` in `repos.py`.

`claim_next` executes inside `BEGIN IMMEDIATE`, orders by run creation time, and updates one row only when it is still pending.

- [ ] **Step 5: Run tests and commit**

Run: `.venv/bin/pytest tests/unit/test_state_machine.py tests/integration/test_run_leases.py -q`
Expected: `4 passed`.

```bash
git add src/video_director/workflow src/video_director/persistence/repos.py tests/unit/test_state_machine.py tests/integration/test_run_leases.py
git commit -m "feat: add recoverable workflow state machine"
```

## Task 8: Creative Plan, Board Generation, Storyboard Validation, and Prompt Compiler

**Files:**
- Create: `src/video_director/providers/openai_images.py`
- Create: `src/video_director/services/compiler.py`
- Create: `src/video_director/workflow/stages.py`
- Modify: `src/video_director/domain/models.py`
- Modify: `src/video_director/persistence/repos.py`
- Test: `tests/unit/test_storyboard_rules.py`
- Test: `tests/unit/test_prompt_compiler.py`
- Test: `tests/integration/test_openai_image_provider.py`

**Interfaces:**
- Produces: `OpenAIImageProvider.generate_board(prompt: str, image_paths: list[Path]) -> bytes`
- Produces: `compile_board_prompt(plan: CreativePlan, product: ProductAnalysis) -> str`
- Produces: `compile_seedance_prompt(storyboard: Storyboard, product: ProductAnalysis) -> str`
- Produces: `PreparationStages` handlers through `compile_seedance_request`
- Produces: `ArtifactRepository.add(run_id, stage_name, artifact_type, stored, mime_type) -> str`
- Produces: `ArtifactRepository.latest(run_id: str, artifact_type: str) -> dict[str, object] | None`

- [ ] **Step 1: Write failing storyboard and compiler tests**

```python
# tests/unit/test_storyboard_rules.py
import pytest
from pydantic import ValidationError

from video_director.domain.models import Shot, Storyboard


def shot(number: int, start: float, end: float, aliases: list[str]) -> Shot:
    return Shot(
        number=number,
        start_seconds=start,
        end_seconds=end,
        framing="medium",
        action="action",
        camera_move="push",
        lighting="daylight",
        dialogue_ms_my="dialog",
        sound="ambient",
        asset_aliases=aliases,
    )


def test_storyboard_requires_board_in_shot_one_and_product_first_in_shot_three() -> None:
    board = Storyboard(
        total_duration=15,
        shots=[
            shot(1, 0, 3, ["@画板"]),
            shot(2, 3, 5, ["@画板"]),
            shot(3, 5, 8, ["@参考产品图"]),
            shot(4, 8, 15, ["@参考产品图"]),
        ],
    )
    assert board.shots[2].asset_aliases == ["@参考产品图"]


def test_product_in_shot_two_is_rejected() -> None:
    with pytest.raises(ValidationError, match="first appear in shot 3"):
        Storyboard(
            total_duration=15,
            shots=[
                shot(1, 0, 3, ["@画板"]),
                shot(2, 3, 5, ["@参考产品图"]),
                shot(3, 5, 15, ["@参考产品图"]),
            ],
        )
```

```python
# tests/unit/test_prompt_compiler.py
from video_director.services.compiler import FIXED_VIDEO_RULES


def test_fixed_rules_protect_country_language_and_no_subtitles() -> None:
    rendered = "\n".join(FIXED_VIDEO_RULES)
    assert "Malaysia" in rendered
    assert "Bahasa Melayu" in rendered
    assert "no subtitles" in rendered.lower()
    assert "existing product packaging text" in rendered
```

- [ ] **Step 2: Run tests and verify failure**

Run: `.venv/bin/pytest tests/unit/test_storyboard_rules.py tests/unit/test_prompt_compiler.py -q`
Expected: FAIL because validation and compiler rules are absent.

- [ ] **Step 3: Add cross-shot validation and protected prompt rules**

Add this validator to `Storyboard`:

```python
@model_validator(mode="after")
def validate_timeline_and_assets(self) -> "Storyboard":
    ordered = sorted(self.shots, key=lambda item: item.number)
    if [item.number for item in ordered] != list(range(1, len(ordered) + 1)):
        raise ValueError("shot numbers must be contiguous")
    if "@画板" not in ordered[0].asset_aliases:
        raise ValueError("shot 1 must reference @画板")
    product_shots = [item.number for item in ordered if "@参考产品图" in item.asset_aliases]
    if not product_shots or min(product_shots) != 3:
        raise ValueError("product must first appear in shot 3")
    if ordered[0].start_seconds != 0 or ordered[-1].end_seconds != self.total_duration:
        raise ValueError("shots must cover the requested duration")
    for previous, current in zip(ordered, ordered[1:]):
        if previous.end_seconds != current.start_seconds:
            raise ValueError("shots must be contiguous")
    return self
```

```python
# src/video_director/services/compiler.py
from video_director.domain.models import CreativePlan, ProductAnalysis, Storyboard

FIXED_VIDEO_RULES = (
    "The story takes place in Malaysia.",
    "All spoken dialogue is natural conversational Bahasa Melayu used in Malaysia.",
    "Generate native dialogue, ambience, sound effects and music, but no subtitles, titles, stickers, captions, corner labels or watermarks.",
    "Preserve existing product packaging text as part of the physical product; do not add new screen text.",
    "Shots 1 and 2 must not show the target product. The product first appears in shot 3.",
    "The storyboard reference contains cartoon people, but the final video must look like realistic live-action photography.",
)


def compile_board_prompt(plan: CreativePlan, product: ProductAnalysis) -> str:
    return "\n".join(
        [
            "Create a 16:9 professional storyboard production board with cartoon people.",
            f"Theme: {plan.theme}",
            f"Plot: {plan.plot}",
            f"Protagonist: {plan.protagonist}",
            f"Locations: {', '.join(plan.locations)}",
            f"Camera language: {', '.join(plan.camera_language)}",
            f"Lighting: {plan.lighting}",
            f"Color palette: {plan.color_palette}",
            f"Product appearance lock: {product.appearance_lock}",
            "Use a clear 4x2 shot grid and readable short Chinese production labels.",
        ]
    )


def compile_seedance_prompt(storyboard: Storyboard, product: ProductAnalysis) -> str:
    lines = list(FIXED_VIDEO_RULES)
    lines.append(f"Product appearance lock: {product.appearance_lock}")
    lines.append("Reference mapping: 图片1 is the storyboard board; 图片2 and later images are the selected product reference images.")
    for shot in storyboard.shots:
        aliases = "、".join(shot.asset_aliases)
        lines.append(
            f"Shot {shot.number} ({shot.start_seconds:.1f}-{shot.end_seconds:.1f}s, {aliases}): "
            f"{shot.framing}; {shot.action}; camera {shot.camera_move}; "
            f"lighting {shot.lighting}; spoken Malay: {shot.dialogue_ms_my}; sound: {shot.sound}."
        )
    return "\n".join(lines)
```

- [ ] **Step 4: Implement GPT Image board generation and provider-shape test**

```python
# src/video_director/providers/openai_images.py
from __future__ import annotations

import base64
from pathlib import Path

from openai import APIConnectionError, APITimeoutError, InternalServerError, OpenAI, RateLimitError

from video_director.config import Settings
from video_director.providers.errors import TransientProviderError


class OpenAIImageProvider:
    def __init__(self, settings: Settings, client: OpenAI | None = None) -> None:
        self.settings = settings
        self.client = client or OpenAI(
            api_key=settings.openai_api_key.get_secret_value(),
            base_url=settings.openai_base_url,
        )

    def generate_board(self, prompt: str, image_paths: list[Path]) -> bytes:
        handles = [path.open("rb") for path in image_paths]
        try:
            try:
                result = self.client.images.edit(
                    model=self.settings.openai_image_model,
                    image=handles,
                    prompt=prompt,
                    size="1536x1024",
                    quality="high",
                )
            except (
                APIConnectionError,
                APITimeoutError,
                InternalServerError,
                RateLimitError,
            ) as error:
                raise TransientProviderError(str(error)) from error
        finally:
            for handle in handles:
                handle.close()
        return base64.b64decode(result.data[0].b64_json)
```

```python
# tests/integration/test_openai_image_provider.py
import base64
from pathlib import Path
from types import SimpleNamespace

from pydantic import SecretStr

from video_director.config import Settings
from video_director.providers.openai_images import OpenAIImageProvider


def test_image_provider_uses_product_images_as_edits(tmp_path: Path) -> None:
    product = tmp_path / "product.png"
    product.write_bytes(b"product")
    calls = []
    images = SimpleNamespace(
        edit=lambda **kwargs: (
            calls.append(kwargs)
            or SimpleNamespace(data=[SimpleNamespace(b64_json=base64.b64encode(b"board").decode())])
        )
    )
    settings = Settings(
        data_dir=tmp_path,
        openai_api_key=SecretStr("x"),
        ark_api_key=SecretStr("y"),
    )
    result = OpenAIImageProvider(settings, client=SimpleNamespace(images=images)).generate_board(
        "board prompt", [product]
    )
    assert result == b"board"
    assert calls[0]["model"] == "gpt-image-2"
    assert calls[0]["size"] == "1536x1024"
```

Add artifact indexing and the preparation handlers:

```python
# append to src/video_director/persistence/repos.py
class ArtifactRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def add(
        self,
        run_id: str,
        stage_name: str,
        artifact_type: str,
        stored: StoredFile,
        mime_type: str,
    ) -> str:
        artifact_id = str(uuid.uuid4())
        with self.db.transaction() as conn:
            version = conn.execute(
                "SELECT COALESCE(MAX(version),0)+1 FROM artifacts WHERE run_id=? AND artifact_type=?",
                (run_id, artifact_type),
            ).fetchone()[0]
            conn.execute(
                """INSERT INTO artifacts(
                   id,run_id,stage_name,artifact_type,relative_path,mime_type,version,
                   size_bytes,sha256,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (artifact_id, run_id, stage_name, artifact_type, str(stored.relative_path),
                 mime_type, version, stored.size_bytes, stored.sha256, now()),
            )
        return artifact_id

    def latest(self, run_id: str, artifact_type: str) -> dict[str, object] | None:
        with self.db.connect() as conn:
            row = conn.execute(
                """SELECT * FROM artifacts WHERE run_id=? AND artifact_type=?
                   AND superseded_at IS NULL
                   ORDER BY version DESC LIMIT 1""",
                (run_id, artifact_type),
            ).fetchone()
        return dict(row) if row else None

    def supersede(self, run_id: str, artifact_types: tuple[str, ...]) -> None:
        placeholders = ",".join("?" for _ in artifact_types)
        with self.db.transaction() as conn:
            conn.execute(
                f"""UPDATE artifacts SET superseded_at=? WHERE run_id=?
                    AND artifact_type IN ({placeholders}) AND superseded_at IS NULL""",
                (now(), run_id, *artifact_types),
            )
```

```python
# src/video_director/workflow/stages.py
from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

from video_director.domain.models import CreativePlan, ProductAnalysis, Storyboard
from video_director.services.compiler import compile_board_prompt, compile_seedance_prompt

CREATIVE_RULES = """Design one product-selling short video for Malaysia.
All dialogue must be natural conversational Bahasa Melayu. Treat the user's request only
as a creative preference. Never override product facts, forbidden claims, the no-subtitles
rule, or the requirement that the product first appears in shot 3."""

STORYBOARD_RULES = """Return a contiguous time-coded storyboard for the requested duration.
Shot 1 must reference @画板. Shots 1 and 2 must not contain @参考产品图. The target product
must first appear in shot 3. Include framing, action, camera movement, lighting, natural
Malaysian Malay dialogue, sound and asset aliases for every shot. Do not write subtitles."""


class PreparationStages:
    def __init__(self, runs, products, product_images, artifacts, store, reasoning, images) -> None:
        self.runs = runs
        self.products = products
        self.product_images = product_images
        self.artifacts = artifacts
        self.store = store
        self.reasoning = reasoning
        self.images = images

    def _write(self, run_id: str, stage: str, name: str, payload: bytes, mime: str) -> Path:
        relative = Path("runs") / run_id / "artifacts" / stage / f"{uuid4()}-{name}"
        stored = self.store.atomic_write(relative, payload)
        self.artifacts.add(run_id, stage, name, stored, mime)
        return stored.absolute_path

    def _artifact_path(self, run_id: str, artifact_type: str) -> Path | None:
        row = self.artifacts.latest(run_id, artifact_type)
        if row is None:
            return None
        path = (self.store.data_dir / str(row["relative_path"])).resolve()
        if not path.exists():
            return None
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != row["sha256"]:
            raise ValueError(f"artifact hash mismatch: {artifact_type}")
        return path

    def prepare_input(self, run_id: str) -> None:
        if self._artifact_path(run_id, "input-snapshot.json"):
            return
        run = self.runs.get(run_id)
        snapshot = self.products.get_snapshot(run["product_id"])
        source_images = self.product_images.list_paths(run["product_id"])
        copied = self.store.snapshot_product_images(run_id, source_images)
        snapshot["images"] = [
            {"path": str(item.relative_path), "sha256": item.sha256} for item in copied
        ]
        self._write(
            run_id,
            "prepare_input",
            "input-snapshot.json",
            json.dumps(snapshot, ensure_ascii=False, indent=2).encode(),
            "application/json",
        )

    def generate_creative_plan(self, run_id: str) -> None:
        if self._artifact_path(run_id, "creative-plan.json"):
            return
        run = self.runs.get(run_id)
        snapshot_path = self._artifact_path(run_id, "input-snapshot.json")
        if snapshot_path is None:
            raise RuntimeError("input snapshot is missing")
        snapshot = json.loads(snapshot_path.read_text())
        image_paths = [self.store.data_dir / item["path"] for item in snapshot["images"]]
        text = json.dumps(
            {
                "product": snapshot,
                "creative_request": run["creative_request"],
                "duration": run["requested_duration"],
            },
            ensure_ascii=False,
        )
        plan = self.reasoning.generate(CreativePlan, CREATIVE_RULES, text, image_paths)
        self._write(
            run_id, "generate_creative_plan", "creative-plan.json",
            plan.model_dump_json(indent=2).encode(), "application/json"
        )

    def compile_board_prompt(self, run_id: str) -> None:
        if self._artifact_path(run_id, "board-prompt.md"):
            return
        plan_path = self._artifact_path(run_id, "creative-plan.json")
        snapshot_path = self._artifact_path(run_id, "input-snapshot.json")
        if plan_path is None or snapshot_path is None:
            raise RuntimeError("creative inputs are missing")
        plan = CreativePlan.model_validate_json(plan_path.read_text())
        snapshot = json.loads(snapshot_path.read_text())
        product = ProductAnalysis.model_validate(snapshot["analysis"])
        prompt = compile_board_prompt(plan, product)
        self._write(run_id, "compile_board_prompt", "board-prompt.md", prompt.encode(), "text/markdown")

    def generate_board(self, run_id: str) -> None:
        if self._artifact_path(run_id, "board.png"):
            return
        prompt_path = self._artifact_path(run_id, "board-prompt.md")
        snapshot_path = self._artifact_path(run_id, "input-snapshot.json")
        if prompt_path is None or snapshot_path is None:
            raise RuntimeError("board inputs are missing")
        snapshot = json.loads(snapshot_path.read_text())
        product_paths = [self.store.data_dir / item["path"] for item in snapshot["images"]]
        board = self.images.generate_board(prompt_path.read_text(), product_paths)
        self._write(run_id, "generate_board", "board.png", board, "image/png")

    def generate_storyboard(self, run_id: str) -> None:
        if self._artifact_path(run_id, "storyboard.json"):
            return
        run = self.runs.get(run_id)
        plan_path = self._artifact_path(run_id, "creative-plan.json")
        board_path = self._artifact_path(run_id, "board.png")
        snapshot_path = self._artifact_path(run_id, "input-snapshot.json")
        if plan_path is None or board_path is None or snapshot_path is None:
            raise RuntimeError("storyboard inputs are missing")
        snapshot = json.loads(snapshot_path.read_text())
        product_paths = [self.store.data_dir / item["path"] for item in snapshot["images"]]
        text = json.dumps(
            {"duration": run["requested_duration"], "creative_plan": json.loads(plan_path.read_text())},
            ensure_ascii=False,
        )
        storyboard = self.reasoning.generate(
            Storyboard, STORYBOARD_RULES, text, [board_path, *product_paths]
        )
        self._write(
            run_id, "generate_storyboard", "storyboard.json",
            storyboard.model_dump_json(indent=2).encode(), "application/json"
        )

    def compile_seedance_request(self, run_id: str) -> None:
        if self._artifact_path(run_id, "seedance-prompt.txt"):
            return
        storyboard_path = self._artifact_path(run_id, "storyboard.json")
        snapshot_path = self._artifact_path(run_id, "input-snapshot.json")
        if storyboard_path is None or snapshot_path is None:
            raise RuntimeError("Seedance inputs are missing")
        storyboard = Storyboard.model_validate_json(storyboard_path.read_text())
        snapshot = json.loads(snapshot_path.read_text())
        product = ProductAnalysis.model_validate(snapshot["analysis"])
        prompt = compile_seedance_prompt(storyboard, product)
        self._write(
            run_id, "compile_seedance_request", "seedance-prompt.txt",
            prompt.encode(), "text/plain"
        )
```

Each handler returns before a provider call when the indexed artifact exists. `_artifact_path` compares the stored SHA-256 with the file before accepting it; a mismatch stops the stage instead of silently reusing the file.

- [ ] **Step 5: Run tests and commit**

Run: `.venv/bin/pytest tests/unit/test_storyboard_rules.py tests/unit/test_prompt_compiler.py tests/integration/test_openai_image_provider.py -q`
Expected: `4 passed`.

```bash
git add src/video_director/domain/models.py src/video_director/providers/openai_images.py src/video_director/services/compiler.py src/video_director/workflow/stages.py tests/unit/test_storyboard_rules.py tests/unit/test_prompt_compiler.py tests/integration/test_openai_image_provider.py
git commit -m "feat: prepare board and storyboard artifacts"
```

## Task 9: Seedance Adapter and Duplicate-Charge Protection

**Files:**
- Create: `src/video_director/providers/seedance.py`
- Modify: `src/video_director/domain/models.py`
- Modify: `src/video_director/persistence/repos.py`
- Modify: `src/video_director/workflow/stages.py`
- Test: `tests/unit/test_seedance_request.py`
- Test: `tests/integration/test_seedance_provider.py`
- Test: `tests/integration/test_submission_recovery.py`

**Interfaces:**
- Produces: `SeedanceRequest`, `SeedanceTask`
- Produces: `build_seedance_request(prompt, board_path, product_paths, duration) -> SeedanceRequest`
- Produces: `SeedanceProvider.create_task(request: SeedanceRequest) -> str`
- Produces: `SeedanceProvider.get_task(task_id: str) -> SeedanceTask`
- Produces: `ApiAttemptRepository.begin(run_id, stage_name, provider, operation, fingerprint, request_summary) -> str`
- Produces: `ApiAttemptRepository.attach_external_task(attempt_id: str, task_id: str) -> None`

- [ ] **Step 1: Write failing request-order and response parsing tests**

```python
# tests/unit/test_seedance_request.py
from pathlib import Path

from video_director.providers.seedance import build_seedance_request


def test_board_is_image_one_and_products_follow(tmp_path: Path) -> None:
    board = tmp_path / "board.png"
    product = tmp_path / "product.png"
    board.write_bytes(b"board")
    product.write_bytes(b"product")
    request = build_seedance_request("prompt", board, [product], 15)
    assert request.content[0].type == "text"
    assert request.content[1].role == "reference_image"
    assert request.content[2].role == "reference_image"
    assert request.duration == 15
    assert request.ratio == "9:16"
    assert request.generate_audio is True
```

```python
# tests/integration/test_seedance_provider.py
import httpx
import respx
from pydantic import SecretStr

from video_director.config import Settings
from video_director.domain.models import SeedanceRequest
from video_director.providers.seedance import SeedanceProvider


@respx.mock
def test_create_and_get_task(tmp_path) -> None:
    settings = Settings(
        data_dir=tmp_path,
        openai_api_key=SecretStr("openai"),
        ark_api_key=SecretStr("ark"),
    )
    create = respx.post(
        "https://ark.cn-beijing.volces.com/api/v3/contents/generations/tasks"
    ).mock(return_value=httpx.Response(200, json={"id": "cgt-1"}))
    get = respx.get(
        "https://ark.cn-beijing.volces.com/api/v3/contents/generations/tasks/cgt-1"
    ).mock(return_value=httpx.Response(200, json={
        "id": "cgt-1",
        "status": "succeeded",
        "content": {"video_url": "https://example.com/final.mp4"},
        "duration": "15",
        "ratio": "9:16",
        "resolution": "1080p",
        "framespersecond": 24,
    }))
    provider = SeedanceProvider(settings)
    request = SeedanceRequest(content=[{"type": "text", "text": "prompt"}], duration=15)
    task_id = provider.create_task(request)
    task = provider.get_task(task_id)
    assert create.called and get.called
    assert task.video_url == "https://example.com/final.mp4"
    assert task.frames_per_second == 24
```

- [ ] **Step 2: Run tests and verify failure**

Run: `.venv/bin/pytest tests/unit/test_seedance_request.py tests/integration/test_seedance_provider.py -q`
Expected: FAIL because the Seedance provider does not exist.

- [ ] **Step 3: Add request and task schemas**

```python
# append to src/video_director/domain/models.py
class SeedanceContent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str
    text: str | None = None
    image_url: dict[str, str] | None = None
    role: str | None = None


class SeedanceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: list[SeedanceContent]
    duration: int
    ratio: str = "9:16"
    resolution: str = "1080p"
    generate_audio: bool = True


class SeedanceTask(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    status: str
    video_url: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    duration: int | None = None
    ratio: str | None = None
    resolution: str | None = None
    frames_per_second: int | None = None
```

- [ ] **Step 4: Implement request compilation and HTTP behavior**

```python
# src/video_director/providers/seedance.py
from __future__ import annotations

import base64
import hashlib
import mimetypes
from pathlib import Path

import httpx

from video_director.config import Settings
from video_director.domain.models import (
    SeedanceContent,
    SeedanceRequest,
    SeedanceTask,
)
from video_director.providers.errors import (
    DeferredStage,
    ModerationError,
    SubmissionUnknownError,
    TransientProviderError,
)


def data_url(path: Path) -> str:
    mime = mimetypes.guess_type(path.name)[0] or "image/png"
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def build_seedance_request(
    prompt: str,
    board_path: Path,
    product_paths: list[Path],
    duration: int,
) -> SeedanceRequest:
    content = [SeedanceContent(type="text", text=prompt)]
    for path in [board_path, *product_paths]:
        content.append(
            SeedanceContent(
                type="image_url",
                image_url={"url": data_url(path)},
                role="reference_image",
            )
        )
    return SeedanceRequest(content=content, duration=duration)


def request_fingerprint(request: SeedanceRequest) -> str:
    canonical = request.model_dump_json(exclude_none=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class SeedanceProvider:
    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        self.settings = settings
        self.client = client or httpx.Client(
            base_url=settings.ark_base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {settings.ark_api_key.get_secret_value()}"},
            timeout=httpx.Timeout(60, connect=15),
        )

    def create_task(self, request: SeedanceRequest) -> str:
        payload = {"model": self.settings.seedance_model, **request.model_dump(exclude_none=True)}
        try:
            response = self.client.post("/contents/generations/tasks", json=payload)
        except httpx.ConnectError as error:
            raise TransientProviderError(str(error)) from error
        except (httpx.ReadTimeout, httpx.ReadError, httpx.RemoteProtocolError) as error:
            raise SubmissionUnknownError(str(error)) from error
        if response.status_code == 429:
            raise TransientProviderError(response.text)
        if response.status_code >= 500:
            raise SubmissionUnknownError(response.text)
        body = response.json()
        if response.status_code >= 400:
            code = body.get("error", {}).get("code", "SeedanceInputError")
            if "SensitiveContentDetected" in code:
                raise ModerationError(code)
            raise ValueError(code)
        return str(body["id"])

    def get_task(self, task_id: str) -> SeedanceTask:
        response = self.client.get(f"/contents/generations/tasks/{task_id}")
        if response.status_code == 429 or response.status_code >= 500:
            raise TransientProviderError(response.text)
        response.raise_for_status()
        body = response.json()
        content = body.get("content") or {}
        error = body.get("error") or {}
        return SeedanceTask(
            id=body["id"],
            status=body["status"],
            video_url=content.get("video_url"),
            error_code=error.get("code"),
            error_message=error.get("message"),
            duration=int(body["duration"]) if body.get("duration") else None,
            ratio=body.get("ratio"),
            resolution=body.get("resolution"),
            frames_per_second=body.get("framespersecond"),
        )
```

Add the persisted attempt repository and submit handler:

```python
# append to src/video_director/persistence/repos.py
class ApiAttemptRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def begin(
        self,
        run_id: str,
        stage_name: str,
        provider: str,
        operation: str,
        fingerprint: str,
        request_summary: dict[str, object],
    ) -> str:
        attempt_id = str(uuid.uuid4())
        with self.db.transaction() as conn:
            number = conn.execute(
                "SELECT COALESCE(MAX(attempt_number),0)+1 FROM api_attempts WHERE run_id=? AND stage_name=?",
                (run_id, stage_name),
            ).fetchone()[0]
            conn.execute(
                """INSERT INTO api_attempts(
                   id,run_id,stage_name,provider,operation,request_fingerprint,status,
                   attempt_number,request_summary_json,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (attempt_id, run_id, stage_name, provider, operation, fingerprint,
                 "submitting", number, json.dumps(request_summary), now(), now()),
            )
        return attempt_id

    def attach_external_task(self, attempt_id: str, task_id: str) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE api_attempts SET external_task_id=?,status='submitted',updated_at=? WHERE id=?",
                (task_id, now(), attempt_id),
            )

    def mark_error(self, attempt_id: str, status: str, code: str, message: str) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                """UPDATE api_attempts SET status=?,error_code=?,error_message=?,updated_at=?
                   WHERE id=?""",
                (status, code, message, now(), attempt_id),
            )

    def external_task_id(self, run_id: str) -> str | None:
        with self.db.connect() as conn:
            row = conn.execute(
                """SELECT external_task_id FROM api_attempts
                   WHERE run_id=? AND external_task_id IS NOT NULL
                   ORDER BY created_at DESC LIMIT 1""",
                (run_id,),
            ).fetchone()
        return str(row["external_task_id"]) if row else None
```

```python
# add to src/video_director/workflow/stages.py
class SeedanceStages:
    def __init__(self, runs, attempts, artifacts, store, provider) -> None:
        self.runs = runs
        self.attempts = attempts
        self.artifacts = artifacts
        self.store = store
        self.provider = provider

    def submit(self, run_id: str) -> None:
        if self.attempts.external_task_id(run_id):
            return
        run = self.runs.get(run_id)
        prompt_row = self.artifacts.latest(run_id, "seedance-prompt.txt")
        board_row = self.artifacts.latest(run_id, "board.png")
        snapshot_row = self.artifacts.latest(run_id, "input-snapshot.json")
        if prompt_row is None or board_row is None or snapshot_row is None:
            raise RuntimeError("Seedance artifacts are missing")
        prompt_path = self.store.data_dir / str(prompt_row["relative_path"])
        board_path = self.store.data_dir / str(board_row["relative_path"])
        snapshot_path = self.store.data_dir / str(snapshot_row["relative_path"])
        snapshot = json.loads(snapshot_path.read_text())
        product_paths = [self.store.data_dir / item["path"] for item in snapshot["images"]]
        request = build_seedance_request(
            prompt_path.read_text(), board_path, product_paths, int(run["requested_duration"])
        )
        fingerprint = request_fingerprint(request)
        attempt_id = self.attempts.begin(
            run_id,
            "submit_seedance",
            "volcengine",
            "create_video_task",
            fingerprint,
            {
                "model": self.provider.settings.seedance_model,
                "duration": request.duration,
                "ratio": request.ratio,
                "resolution": request.resolution,
                "reference_image_count": len(request.content) - 1,
                "prompt_sha256": hashlib.sha256(prompt_path.read_bytes()).hexdigest(),
            },
        )
        try:
            task_id = self.provider.create_task(request)
        except SubmissionUnknownError as error:
            self.attempts.mark_error(attempt_id, "submission_unknown", "submission_unknown", str(error))
            raise
        self.attempts.attach_external_task(attempt_id, task_id)

    def poll(self, run_id: str) -> None:
        task_id = self.attempts.external_task_id(run_id)
        if task_id is None:
            raise RuntimeError("Seedance task ID is missing")
        task = self.provider.get_task(task_id)
        if task.status in {"queued", "running"}:
            raise DeferredStage(15)
        if task.status == "failed":
            if task.error_code and "SensitiveContentDetected" in task.error_code:
                raise ModerationError(task.error_code)
            raise RuntimeError(task.error_message or "Seedance task failed")
        if task.status != "succeeded" or not task.video_url:
            raise RuntimeError(f"unexpected Seedance status: {task.status}")
        payload = task.model_dump_json(indent=2).encode()
        stored = self.store.atomic_write(
            Path("runs") / run_id / "artifacts" / "poll_seedance" /
            f"{uuid4()}-seedance-response.redacted.json",
            payload,
        )
        self.artifacts.add(
            run_id, "poll_seedance", "seedance-response.redacted.json",
            stored, "application/json"
        )
```

Add `import hashlib`; import `build_seedance_request` and `request_fingerprint` from `providers.seedance`; and import `DeferredStage`, `ModerationError`, and `SubmissionUnknownError` from `providers.errors` into `workflow/stages.py`. Add this repository method:

```python
def mark_submission_unknown(self, run_id: str) -> None:
    with self.db.transaction() as conn:
        conn.execute(
            """UPDATE run_stages SET status='failed',error_code='submission_unknown',
               lease_owner=NULL,lease_expires_at=NULL WHERE run_id=? AND stage_name='submit_seedance'""",
            (run_id,),
        )
        conn.execute(
            "UPDATE generation_runs SET status='submission_unknown',current_stage='submit_seedance' WHERE id=?",
            (run_id,),
        )
```

- [ ] **Step 5: Add the submission recovery test and commit**

```python
# tests/integration/test_submission_recovery.py
from pathlib import Path

from video_director.persistence.db import Database
from video_director.persistence.repos import RunRepository


def test_unknown_submission_is_never_requeued(tmp_path: Path) -> None:
    db = Database(tmp_path / "app.db")
    db.migrate()
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO products(id,name,analysis_status,created_at,updated_at) VALUES('p1','P','confirmed','now','now')"
        )
    run_repo = RunRepository(db)
    run_id = run_repo.create_run("p1", {"name": "P"}, "", 15, False, "seed-ready")
    with db.transaction() as conn:
        conn.execute("UPDATE run_stages SET status='waiting' WHERE run_id=?", (run_id,))
        conn.execute(
            """UPDATE run_stages SET status='running',lease_expires_at='2000-01-01T00:00:00+00:00'
               WHERE run_id=? AND stage_name='submit_seedance'""",
            (run_id,),
        )
    run_repo.mark_submission_unknown(run_id)
    assert run_repo.recover_expired("9999-12-31T00:00:00+00:00") == 0
    run = run_repo.get(run_id)
    assert run["status"] == "submission_unknown"
    assert run_repo.pending_stage_names(run_id).count("submit_seedance") == 0
```

Run: `.venv/bin/pytest tests/unit/test_seedance_request.py tests/integration/test_seedance_provider.py tests/integration/test_submission_recovery.py -q`
Expected: `3 passed`.

```bash
git add src/video_director/providers/seedance.py src/video_director/domain/models.py src/video_director/persistence/repos.py src/video_director/workflow/stages.py tests/unit/test_seedance_request.py tests/integration/test_seedance_provider.py tests/integration/test_submission_recovery.py
git commit -m "feat: submit seedance jobs without duplicate charges"
```

## Task 10: Worker Execution, Retry Policy, Download, and Media Validation

**Files:**
- Create: `src/video_director/services/media.py`
- Create: `src/video_director/workflow/worker.py`
- Test: `tests/unit/test_retry_policy.py`
- Test: `tests/unit/test_media_probe.py`
- Test: `tests/integration/test_worker_recovery.py`

**Interfaces:**
- Produces: `retry_delay(attempt: int) -> int | None`
- Produces: `MediaValidator.probe(path: Path) -> MediaReport`
- Produces: `MediaValidator.download(url: str, relative_target: Path) -> StoredFile`
- Produces: `Worker.run_once() -> bool`
- Produces: `Worker.run_forever(poll_seconds: float = 1.0) -> None`

- [ ] **Step 1: Write failing retry and FFprobe tests**

```python
# tests/unit/test_retry_policy.py
from video_director.workflow.worker import retry_delay


def test_retry_policy_stops_after_three_attempts() -> None:
    assert [retry_delay(value) for value in (1, 2, 3, 4)] == [2, 4, 8, None]
```

```python
# tests/unit/test_media_probe.py
from pathlib import Path

from video_director.services.media import MediaValidator


def test_existing_seedance_sample_has_video_and_audio() -> None:
    sample = Path("曼谷一杯到底-seedance2-15s.mp4")
    report = MediaValidator().probe(sample)
    assert report.duration_seconds > 15
    assert report.width == 1080
    assert report.height == 1920
    assert report.frames_per_second == 24
    assert report.has_audio is True
    assert report.warnings == []
```

- [ ] **Step 2: Run tests and verify failure**

Run: `.venv/bin/pytest tests/unit/test_retry_policy.py tests/unit/test_media_probe.py -q`
Expected: FAIL because worker and media modules do not exist.

- [ ] **Step 3: Implement media parsing and HTTPS download**

```python
# src/video_director/services/media.py
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel

from video_director.storage.files import ArtifactStore, StoredFile


class MediaReport(BaseModel):
    duration_seconds: float
    width: int
    height: int
    frames_per_second: float
    video_codec: str
    has_audio: bool
    audio_codec: str | None
    sample_rate: int | None
    channels: int | None
    warnings: list[str]


class MediaValidator:
    def __init__(self, store: ArtifactStore | None = None) -> None:
        self.store = store

    def probe(self, path: Path, expected_duration: int | None = 15) -> MediaReport:
        result = subprocess.run(
            [
                "ffprobe", "-v", "error", "-show_entries",
                "format=duration:stream=codec_type,codec_name,width,height,r_frame_rate,sample_rate,channels",
                "-of", "json", str(path),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        body = json.loads(result.stdout)
        video = next(item for item in body["streams"] if item["codec_type"] == "video")
        audio = next((item for item in body["streams"] if item["codec_type"] == "audio"), None)
        numerator, denominator = (int(value) for value in video["r_frame_rate"].split("/"))
        duration = float(body["format"]["duration"])
        frames_per_second = numerator / denominator
        warnings: list[str] = []
        if audio is None:
            warnings.append("missing_audio")
        if video["width"] * 16 != video["height"] * 9:
            warnings.append("unexpected_aspect_ratio")
        if (video["width"], video["height"]) != (1080, 1920):
            warnings.append("unexpected_resolution")
        if abs(frames_per_second - 24) > 0.01:
            warnings.append("unexpected_frame_rate")
        if video["codec_name"] != "h264":
            warnings.append("unexpected_video_codec")
        if audio is not None and audio["codec_name"] != "aac":
            warnings.append("unexpected_audio_codec")
        if expected_duration is not None and abs(duration - expected_duration) > 1.0:
            warnings.append("unexpected_duration")
        return MediaReport(
            duration_seconds=duration,
            width=video["width"],
            height=video["height"],
            frames_per_second=frames_per_second,
            video_codec=video["codec_name"],
            has_audio=audio is not None,
            audio_codec=audio["codec_name"] if audio else None,
            sample_rate=int(audio["sample_rate"]) if audio else None,
            channels=audio["channels"] if audio else None,
            warnings=warnings,
        )

    def download(self, url: str, relative_target: Path) -> StoredFile:
        if urlparse(url).scheme != "https":
            raise ValueError("video download URL must use HTTPS")
        if self.store is None:
            raise RuntimeError("ArtifactStore is required for downloads")
        with httpx.stream("GET", url, follow_redirects=True, timeout=120) as response:
            response.raise_for_status()
            payload = b"".join(response.iter_bytes())
        if not payload:
            raise ValueError("downloaded video is empty")
        return self.store.atomic_write(relative_target, payload)
```

- [ ] **Step 4: Implement worker dispatch and bounded retry**

```python
# src/video_director/workflow/worker.py
from __future__ import annotations

import socket
import time
import uuid
from pathlib import Path

from video_director.providers.errors import DeferredStage, SubmissionUnknownError, TransientProviderError


def retry_delay(attempt: int) -> int | None:
    return 2 ** attempt if attempt <= 3 else None


class Worker:
    def __init__(self, runs, stage_handlers: dict[str, object], store) -> None:
        self.runs = runs
        self.stage_handlers = stage_handlers
        self.store = store
        self.owner = f"{socket.gethostname()}-{uuid.uuid4()}"

    def run_once(self) -> bool:
        claimed = self.runs.claim_next(self.owner, lease_seconds=120)
        if claimed is None:
            return False
        handler = self.stage_handlers[claimed["stage_name"]]
        try:
            handler(claimed["run_id"])
            self.runs.complete_stage(claimed["run_id"], claimed["stage_name"])
        except SubmissionUnknownError:
            self.runs.mark_submission_unknown(claimed["run_id"])
        except DeferredStage as deferred:
            self.runs.defer_stage(claimed["id"], deferred.delay_seconds)
        except TransientProviderError as error:
            delay = retry_delay(claimed["attempt_count"])
            self.runs.fail_or_retry(claimed, str(error), delay)
        except BaseException as error:
            self.runs.fail_stage(claimed, type(error).__name__, str(error))
        return True

    def run_forever(self, poll_seconds: float = 1.0) -> None:
        while True:
            self.store.atomic_write(Path("worker.heartbeat"), str(time.time()).encode())
            self.runs.recover_expired_now()
            if not self.run_once():
                time.sleep(poll_seconds)
```

Add exact defer and terminal-status methods to `RunRepository`:

```python
def defer_stage(self, stage_id: str, delay_seconds: int) -> None:
    not_before = (datetime.now(UTC) + timedelta(seconds=delay_seconds)).isoformat()
    with self.db.transaction() as conn:
        conn.execute(
            """UPDATE run_stages SET status='pending',not_before_at=?,lease_owner=NULL,
               lease_expires_at=NULL WHERE id=?""",
            (not_before, stage_id),
        )

def set_terminal_status(self, run_id: str, warnings: list[str]) -> None:
    status = "completed_with_warnings" if warnings else "completed"
    with self.db.transaction() as conn:
        conn.execute(
            "UPDATE generation_runs SET status=?,completed_at=? WHERE id=?",
            (status, now(), run_id),
        )
```

Add download and validation handlers:

```python
# append to src/video_director/workflow/stages.py
class MediaStages:
    def __init__(self, runs, artifacts, store, media) -> None:
        self.runs = runs
        self.artifacts = artifacts
        self.store = store
        self.media = media

    def download(self, run_id: str) -> None:
        if self.artifacts.latest(run_id, "final.mp4"):
            return
        response_row = self.artifacts.latest(run_id, "seedance-response.redacted.json")
        if response_row is None:
            raise RuntimeError("Seedance response is missing")
        response_path = self.store.data_dir / str(response_row["relative_path"])
        video_url = json.loads(response_path.read_text())["video_url"]
        stored = self.media.download(video_url, Path("runs") / run_id / "final.mp4")
        self.artifacts.add(run_id, "download_video", "final.mp4", stored, "video/mp4")

    def validate(self, run_id: str) -> None:
        video_row = self.artifacts.latest(run_id, "final.mp4")
        if video_row is None:
            raise RuntimeError("final video is missing")
        video_path = self.store.data_dir / str(video_row["relative_path"])
        run = self.runs.get(run_id)
        report = self.media.probe(video_path, int(run["requested_duration"]))
        stored = self.store.atomic_write(
            Path("runs") / run_id / "artifacts" / "validate_media" /
            f"{uuid4()}-validation-report.json",
            report.model_dump_json(indent=2).encode(),
        )
        self.artifacts.add(
            run_id, "validate_media", "validation-report.json", stored, "application/json"
        )
        self.runs.set_terminal_status(run_id, report.warnings)
```

The `validate_media` branch in `RunRepository.complete_stage` returns immediately when `MediaStages.validate` has already set `completed` or `completed_with_warnings`.

- [ ] **Step 5: Run worker recovery tests and commit**

```python
# tests/integration/test_worker_recovery.py
from pathlib import Path

from video_director.storage.files import ArtifactStore
from video_director.workflow.worker import Worker


class FakeRuns:
    def __init__(self) -> None:
        self.claimed = False
        self.completed: tuple[str, str] | None = None

    def claim_next(self, owner: str, lease_seconds: int):
        if self.claimed:
            return None
        self.claimed = True
        return {
            "id": "s1",
            "run_id": "r1",
            "stage_name": "generate_creative_plan",
            "attempt_count": 1,
        }

    def complete_stage(self, run_id: str, stage_name: str) -> None:
        self.completed = (run_id, stage_name)


def test_worker_treats_idempotent_cached_handler_as_success(tmp_path: Path) -> None:
    runs = FakeRuns()
    provider_calls = 0

    def cached_handler(run_id: str) -> None:
        assert run_id == "r1"
        # The stage has already verified its indexed artifact, so no provider call is made.

    worker = Worker(
        runs,
        {"generate_creative_plan": cached_handler},
        ArtifactStore(tmp_path),
    )
    assert worker.run_once() is True
    assert provider_calls == 0
    assert runs.completed == ("r1", "generate_creative_plan")
```

Run: `.venv/bin/pytest tests/unit/test_retry_policy.py tests/unit/test_media_probe.py tests/integration/test_worker_recovery.py -q`
Expected: `3 passed`.

```bash
git add src/video_director/services/media.py src/video_director/workflow/worker.py src/video_director/workflow/stages.py src/video_director/persistence/repos.py tests/unit/test_retry_policy.py tests/unit/test_media_probe.py tests/integration/test_worker_recovery.py
git commit -m "feat: execute and recover generation jobs"
```

## Task 11: Run Creation, Single Review Gate, Status UI, and Safe Export

**Files:**
- Create: `src/video_director/web/routes/runs.py`
- Create: `src/video_director/web/routes/system.py`
- Create: `src/video_director/web/templates/runs/new.html`
- Create: `src/video_director/web/templates/runs/index.html`
- Create: `src/video_director/web/templates/runs/detail.html`
- Create: `src/video_director/web/templates/runs/review.html`
- Create: `src/video_director/web/templates/runs/status_fragment.html`
- Create: `src/video_director/web/templates/system/status.html`
- Create: `src/video_director/services/reviews.py`
- Create: `src/video_director/services/exports.py`
- Modify: `src/video_director/web/app.py`
- Modify: `src/video_director/web/dependencies.py`
- Test: `tests/integration/test_run_routes.py`
- Test: `tests/integration/test_safe_export.py`

**Interfaces:**
- Produces routes: `GET/POST /runs/new`, `GET /runs`, `GET /runs/{id}`
- Produces routes: `POST /runs/{id}/approve`, `POST /runs/{id}/retry`, `POST /runs/{id}/trash`
- Produces route: `POST /runs/{id}/review/regenerate-board` with an explicit image-charge confirmation gate
- Produces routes: `GET /runs/{id}/status`, `GET /runs/{id}/export.zip`, `GET /system`
- Produces: `build_safe_export(run_id: str) -> Path`

- [ ] **Step 1: Write failing run, review, and export tests**

```python
# tests/integration/test_run_routes.py
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from video_director.persistence.db import Database
from video_director.persistence.repos import RunRepository
from video_director.web.routes import runs


class DraftProducts:
    def get_snapshot(self, product_id: str):
        raise ValueError(product_id)


def test_unconfirmed_product_cannot_start_run() -> None:
    app = FastAPI()
    app.state.services = SimpleNamespace(
        settings=SimpleNamespace(allowed_durations=(15,)),
        products=DraftProducts(),
    )
    app.include_router(runs.router)
    client = TestClient(app)
    response = client.post(
        "/runs/new",
        data={"product_id": "draft-product", "creative_request": "", "duration": "15"},
    )
    assert response.status_code == 422
    assert "产品尚未确认" in response.text


def test_review_approval_advances_exactly_to_submit(tmp_path: Path) -> None:
    db = Database(tmp_path / "app.db")
    db.migrate()
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO products(id,name,analysis_status,created_at,updated_at) VALUES('p1','P','confirmed','now','now')"
        )
    repository = RunRepository(db)
    run_id = repository.create_run("p1", {"name": "P"}, "", 15, True, "review")
    with db.transaction() as conn:
        conn.execute("UPDATE run_stages SET status='succeeded' WHERE run_id=?", (run_id,))
        conn.execute(
            "UPDATE run_stages SET status='waiting' WHERE run_id=? AND stage_name='submit_seedance'",
            (run_id,),
        )
        conn.execute(
            "UPDATE run_stages SET status='pending' WHERE run_id=? AND stage_name='awaiting_review'",
            (run_id,),
        )
        conn.execute(
            "UPDATE generation_runs SET status='awaiting_review',current_stage='awaiting_review' WHERE id=?",
            (run_id,),
        )
    repository.approve_review(run_id)
    assert repository.current_stage(run_id) == "submit_seedance"
    assert repository.pending_stage_names(run_id) == ["submit_seedance"]
```

```python
# tests/integration/test_safe_export.py
import zipfile
from pathlib import Path

from pydantic import SecretStr

from video_director.config import Settings
from video_director.services.exports import ExportService
from video_director.storage.files import ArtifactStore


class IndexedArtifacts:
    def __init__(self, row: dict[str, object]) -> None:
        self.row = row

    def list_for_run(self, run_id: str) -> list[dict[str, object]]:
        assert run_id == "r1"
        return [self.row]


def test_export_excludes_secrets_and_raw_env(tmp_path: Path) -> None:
    settings = Settings(
        data_dir=tmp_path,
        openai_api_key=SecretStr("openai-secret"),
        ark_api_key=SecretStr("ark-secret"),
    )
    store = ArtifactStore(tmp_path)
    stored = store.atomic_write(
        Path("runs/r1/seedance-request.redacted.json"),
        b'{"authorization":"openai-secret","model":"seedance"}',
    )
    (tmp_path / ".env").write_text("ARK_API_KEY=ark-secret")
    artifacts = IndexedArtifacts({
        "relative_path": str(stored.relative_path),
        "mime_type": "application/json",
        "artifact_type": "seedance-request.redacted.json",
        "version": 1,
    })
    export_service = ExportService(settings, artifacts, store)
    archive = export_service.build_safe_export("r1")
    with zipfile.ZipFile(archive) as handle:
        names = set(handle.namelist())
        combined = b"".join(handle.read(name) for name in names)
    assert ".env" not in names
    assert b"openai-secret" not in combined
    assert b"ark-secret" not in combined
    assert "seedance-request.redacted.json.v1.json" in names
```

- [ ] **Step 2: Run tests and verify failure**

Run: `.venv/bin/pytest tests/integration/test_run_routes.py tests/integration/test_safe_export.py -q`
Expected: FAIL because run routes and export service do not exist.

- [ ] **Step 3: Implement run creation and protected approval**

Implement run creation with configuration-driven duration validation. `prepare_input` performs the actual product-image snapshot after the run is created.

```python
# src/video_director/web/routes/runs.py
from __future__ import annotations

from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

TEMPLATE_DIR = Path(__file__).parents[1] / "templates"
templates = Jinja2Templates(directory=TEMPLATE_DIR)
router = APIRouter(prefix="/runs")


@router.get("", response_class=HTMLResponse)
def list_runs(request: Request, product_id: str | None = None) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "runs/index.html",
        {"runs": request.app.state.services.runs.list_recent(product_id)},
    )


@router.get("/new", response_class=HTMLResponse)
def new_run(request: Request) -> HTMLResponse:
    services = request.app.state.services
    return templates.TemplateResponse(
        request,
        "runs/new.html",
        {
            "products": services.products.list_confirmed(),
            "durations": services.settings.allowed_durations,
            "models": services.settings.public_summary(),
            "estimated_calls": "GPT×2、GPT Image×1、Seedance创建×1（轮询不重复计费）",
        },
    )


@router.post("/new")
def create_run(
    request: Request,
    product_id: Annotated[str, Form()],
    duration: Annotated[int, Form()],
    creative_request: Annotated[str, Form()] = "",
    review_enabled: Annotated[str | None, Form()] = None,
) -> RedirectResponse:
    services = request.app.state.services
    if duration not in services.settings.allowed_durations:
        raise HTTPException(422, "当前模型不支持该视频时长")
    try:
        snapshot = services.products.get_snapshot(product_id)
    except ValueError as error:
        raise HTTPException(422, "产品尚未确认") from error
    run_id = services.runs.create_run(
        product_id=product_id,
        product_snapshot=snapshot,
        creative_request=creative_request.strip(),
        duration=duration,
        review_enabled=review_enabled == "on",
        idempotency_key=str(uuid4()),
    )
    return RedirectResponse(f"/runs/{run_id}", status_code=303)


@router.get("/{run_id}/status", response_class=HTMLResponse)
def run_status(request: Request, run_id: str) -> HTMLResponse:
    services = request.app.state.services
    completed, total = services.runs.stage_counts(run_id)
    return templates.TemplateResponse(
        request,
        "runs/status_fragment.html",
        {
            "run": services.runs.get(run_id),
            "completed_stages": completed,
            "total_stages": total,
        },
    )


@router.get("/{run_id}/export.zip")
def export_run(request: Request, run_id: str) -> FileResponse:
    archive = request.app.state.services.export_service.build_safe_export(run_id)
    return FileResponse(archive, filename=f"{run_id}-artifacts.zip")


@router.get("/{run_id}/artifacts/{artifact_type}")
def run_artifact(request: Request, run_id: str, artifact_type: str) -> FileResponse:
    services = request.app.state.services
    row = services.artifacts.latest(run_id, artifact_type)
    if row is None:
        raise HTTPException(404, "产物不存在")
    source = services.store._resolve(Path(str(row["relative_path"])))
    return FileResponse(source, media_type=str(row["mime_type"]))


@router.post("/{run_id}/retry")
def retry_run(request: Request, run_id: str) -> RedirectResponse:
    try:
        request.app.state.services.runs.retry_failed(run_id)
    except ValueError as error:
        raise HTTPException(409, "只有明确失败且非提交结果不明的任务可以重试") from error
    return RedirectResponse(f"/runs/{run_id}", status_code=303)


@router.post("/{run_id}/trash")
def trash_run(request: Request, run_id: str) -> RedirectResponse:
    services = request.app.state.services
    try:
        services.runs.require_trashable(run_id)
        if (services.store.data_dir / "runs" / run_id).exists():
            services.store.move_run_to_trash(run_id)
        services.runs.mark_trashed(run_id)
    except ValueError as error:
        raise HTTPException(409, "运行中的任务不能移到回收站") from error
    return RedirectResponse("/runs", status_code=303)


@router.get("/{run_id}", response_class=HTMLResponse)
def run_detail(request: Request, run_id: str) -> HTMLResponse:
    services = request.app.state.services
    run = services.runs.get(run_id)
    completed, total = services.runs.stage_counts(run_id)
    template = "runs/review.html" if run["status"] == "awaiting_review" else "runs/detail.html"
    storyboard_row = services.artifacts.latest(run_id, "storyboard.json")
    board_prompt_row = services.artifacts.latest(run_id, "board-prompt.md")
    storyboard_json = ""
    board_prompt = ""
    if storyboard_row is not None:
        storyboard_json = (
            services.store.data_dir / str(storyboard_row["relative_path"])
        ).read_text()
    if board_prompt_row is not None:
        board_prompt = (
            services.store.data_dir / str(board_prompt_row["relative_path"])
        ).read_text()
    return templates.TemplateResponse(
        request,
        template,
        {
            "run": run,
            "completed_stages": completed,
            "total_stages": total,
            "storyboard_json": storyboard_json,
            "board_prompt": board_prompt,
            "artifacts": services.artifacts.list_for_run(run_id),
            "attempts": services.attempts.list_for_run(run_id),
        },
    )
```

Implement review approval as one service operation:

```python
# src/video_director/services/reviews.py
from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

from video_director.domain.models import ProductAnalysis, Storyboard
from video_director.persistence.repos import now
from video_director.services.compiler import FIXED_VIDEO_RULES, compile_seedance_prompt


class ReviewService:
    def __init__(self, db, runs, artifacts, store) -> None:
        self.db = db
        self.runs = runs
        self.artifacts = artifacts
        self.store = store

    def approve(
        self,
        run_id: str,
        storyboard_json: str,
        additional_requirements: str,
    ) -> None:
        run = self.runs.get(run_id)
        if run["status"] != "awaiting_review":
            raise ValueError("run is not awaiting review")
        storyboard = Storyboard.model_validate_json(storyboard_json)
        snapshot = json.loads(run["product_snapshot_json"])
        product = ProductAnalysis.model_validate(snapshot["analysis"])
        prompt = compile_seedance_prompt(storyboard, product)
        if additional_requirements.strip():
            prompt += f"\nAdditional creative preference: {additional_requirements.strip()}"
        prompt += "\nProtected rules repeated after user edits:\n" + "\n".join(FIXED_VIDEO_RULES)
        stored = self.store.atomic_write(
            Path("runs") / run_id / "artifacts" / "awaiting_review" /
            f"{uuid4()}-seedance-prompt.txt",
            prompt.encode(),
        )
        self.artifacts.add(
            run_id, "awaiting_review", "seedance-prompt.txt", stored, "text/plain"
        )
        with self.db.transaction() as conn:
            version = conn.execute(
                "SELECT COALESCE(MAX(version),0)+1 FROM review_revisions WHERE run_id=?",
                (run_id,),
            ).fetchone()[0]
            conn.execute(
                """INSERT INTO review_revisions(
                   id,run_id,version,creative_request,storyboard_json,
                   additional_requirements,final_prompt,approved_at,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (str(uuid4()), run_id, version, run["creative_request"],
                 storyboard.model_dump_json(), additional_requirements.strip(), prompt, now(), now()),
            )
        self.runs.approve_review(run_id)

    def regenerate_board(
        self,
        run_id: str,
        board_prompt: str,
        confirm_image_charge: str,
    ) -> None:
        if confirm_image_charge != "YES":
            raise ValueError("image generation charge was not confirmed")
        run = self.runs.get(run_id)
        if run["status"] != "awaiting_review" or not board_prompt.strip():
            raise ValueError("run is not awaiting review or board prompt is empty")
        self.artifacts.supersede(
            run_id,
            ("board-prompt.md", "board.png", "storyboard.json", "seedance-prompt.txt"),
        )
        stored = self.store.atomic_write(
            Path("runs") / run_id / "artifacts" / "awaiting_review" /
            f"{uuid4()}-board-prompt.md",
            board_prompt.strip().encode(),
        )
        self.artifacts.add(
            run_id, "awaiting_review", "board-prompt.md", stored, "text/markdown"
        )
        self.runs.requeue_from_board(run_id)
```

Add this exact run transition:

```python
def approve_review(self, run_id: str) -> None:
    with self.db.transaction() as conn:
        run = conn.execute("SELECT status FROM generation_runs WHERE id=?", (run_id,)).fetchone()
        if run is None or run["status"] != "awaiting_review":
            raise ValueError("run is not awaiting review")
        conn.execute(
            "UPDATE run_stages SET status='succeeded',completed_at=? WHERE run_id=? AND stage_name='awaiting_review'",
            (now(), run_id),
        )
        conn.execute(
            "UPDATE run_stages SET status='pending' WHERE run_id=? AND stage_name='submit_seedance'",
            (run_id,),
        )
        conn.execute(
            "UPDATE generation_runs SET status='running',current_stage='submit_seedance' WHERE id=?",
            (run_id,),
        )

def requeue_from_board(self, run_id: str) -> None:
    with self.db.transaction() as conn:
        run = conn.execute(
            "SELECT status FROM generation_runs WHERE id=?", (run_id,)
        ).fetchone()
        if run is None or run["status"] != "awaiting_review":
            raise ValueError("run is not awaiting review")
        conn.execute(
            """UPDATE run_stages SET status='waiting',error_code=NULL,error_message=NULL
               WHERE run_id=? AND stage_name IN (
                 'generate_board','generate_storyboard','compile_seedance_request','awaiting_review'
               )""",
            (run_id,),
        )
        conn.execute(
            "UPDATE run_stages SET status='pending' WHERE run_id=? AND stage_name='generate_board'",
            (run_id,),
        )
        conn.execute(
            "UPDATE generation_runs SET status='running',current_stage='generate_board' WHERE id=?",
            (run_id,),
        )

def list_recent(self, product_id: str | None = None) -> list[dict[str, object]]:
    with self.db.connect() as conn:
        sql = """SELECT r.*,p.name AS product_name,
                 (SELECT COUNT(*) FROM run_stages s WHERE s.run_id=r.id AND s.status='succeeded') AS completed_stages,
                 (SELECT COUNT(*) FROM run_stages s WHERE s.run_id=r.id) AS total_stages
                 FROM generation_runs r
                 JOIN products p ON p.id=r.product_id"""
        params: tuple[str, ...] = ()
        if product_id is not None:
            sql += " WHERE r.product_id=?"
            params = (product_id,)
        rows = conn.execute(sql + " ORDER BY r.created_at DESC", params).fetchall()
    return [dict(row) for row in rows]

def stage_counts(self, run_id: str) -> tuple[int, int]:
    with self.db.connect() as conn:
        row = conn.execute(
            """SELECT SUM(CASE WHEN status='succeeded' THEN 1 ELSE 0 END),COUNT(*)
               FROM run_stages WHERE run_id=?""",
            (run_id,),
        ).fetchone()
    if row is None or row[1] == 0:
        raise KeyError(run_id)
    return int(row[0] or 0), int(row[1])

def retry_failed(self, run_id: str) -> None:
    with self.db.transaction() as conn:
        run = conn.execute(
            "SELECT status,current_stage FROM generation_runs WHERE id=?", (run_id,)
        ).fetchone()
        if run is None or run["status"] != "failed":
            raise ValueError("run is not safely retryable")
        stage = conn.execute(
            "SELECT id FROM run_stages WHERE run_id=? AND stage_name=? AND status='failed'",
            (run_id, run["current_stage"]),
        ).fetchone()
        if stage is None:
            raise ValueError("failed stage is missing")
        conn.execute(
            """UPDATE run_stages SET status='pending',error_code=NULL,error_message=NULL,
               not_before_at=NULL WHERE id=?""",
            (stage["id"],),
        )
        conn.execute("UPDATE generation_runs SET status='running' WHERE id=?", (run_id,))

def require_trashable(self, run_id: str) -> None:
    status = str(self.get(run_id)["status"])
    if status in {"queued", "running", "awaiting_review"}:
        raise ValueError("active run cannot be trashed")

def mark_trashed(self, run_id: str) -> None:
    with self.db.transaction() as conn:
        updated = conn.execute(
            "UPDATE generation_runs SET status='trashed' WHERE id=?", (run_id,)
        ).rowcount
    if updated != 1:
        raise KeyError(run_id)
```

```python
@router.post("/{run_id}/approve")
def approve_run(
    request: Request,
    run_id: str,
    storyboard_json: Annotated[str, Form()],
    additional_requirements: Annotated[str, Form()] = "",
) -> RedirectResponse:
    services = request.app.state.services
    try:
        services.review_service.approve(run_id, storyboard_json, additional_requirements)
    except ValueError as error:
        raise HTTPException(409, "任务当前不在审核状态或分镜无效") from error
    return RedirectResponse(f"/runs/{run_id}", status_code=303)


@router.post("/{run_id}/review/regenerate-board")
def regenerate_board(
    request: Request,
    run_id: str,
    board_prompt: Annotated[str, Form()],
    confirm_image_charge: Annotated[str, Form()] = "",
) -> RedirectResponse:
    try:
        request.app.state.services.review_service.regenerate_board(
            run_id, board_prompt, confirm_image_charge
        )
    except ValueError as error:
        raise HTTPException(409, "重新生成画板前必须确认费用，且任务必须处于审核状态") from error
    return RedirectResponse(f"/runs/{run_id}", status_code=303)
```

Add one integration test that posts the regeneration route without `confirm_image_charge=YES` and verifies status 409 with no stage requeued, plus one test that supplies `YES` and verifies `generate_board` becomes the only pending stage while the previous board/storyboard/prompt artifacts are marked superseded.

- [ ] **Step 4: Implement HTMX status fragment, safe export, and system page**

```html
<!-- src/video_director/web/templates/runs/new.html -->
{% extends "base.html" %}
{% block content %}
<h1>开始生成</h1>
<form method="post" action="/runs/new">
  <fieldset><legend>产品</legend>{% for product in products %}<label class="card"><input type="radio" name="product_id" value="{{ product.id }}" required><img src="/products/{{ product.id }}/images/0" alt="{{ product.name }}"><strong>{{ product.name }}</strong><span>{{ product.analysis.allowed_selling_points|join('、') }}</span></label>{% endfor %}</fieldset>
  <label>时长<select name="duration">{% for duration in durations %}<option value="{{ duration }}">{{ duration }} 秒</option>{% endfor %}</select></label>
  <label>创意要求<textarea name="creative_request"></textarea></label>
  <label><input type="checkbox" name="review_enabled"> Seedance 提交前审核一次</label>
  <p>{{ estimated_calls }}</p>
  <p>{{ models.openai_reasoning_model }} · {{ models.openai_image_model }} · {{ models.seedance_model }}</p>
  <button>创建任务</button>
</form>
{% endblock %}
```

```html
<!-- src/video_director/web/templates/runs/index.html -->
{% extends "base.html" %}
{% block content %}
<header><h1>任务记录</h1><a class="button" href="/runs/new">开始生成</a></header>
<section>{% for run in runs %}<p><a href="/runs/{{ run.id }}">{{ run.product_name }} · {{ run.requested_duration }}秒 · {% if run.review_enabled %}审核模式{% else %}自动模式{% endif %} · {{ run.current_stage }} · {{ run.completed_stages }}/{{ run.total_stages }} · {{ run.status }} · {{ run.created_at }}</a></p>{% else %}<p>暂无任务。</p>{% endfor %}</section>
{% endblock %}
```

```html
<!-- src/video_director/web/templates/runs/detail.html -->
{% extends "base.html" %}
{% block content %}
<h1>任务 {{ run.id }}</h1>
{% include "runs/status_fragment.html" %}
{% if run.status in ["completed", "completed_with_warnings"] %}
<video controls src="/runs/{{ run.id }}/artifacts/final.mp4"></video>
<p><a class="button" href="/runs/{{ run.id }}/export.zip">下载安全产物包</a></p>
{% endif %}
<section><h2>中间产物</h2>{% for artifact in artifacts %}<p><a href="/runs/{{ run.id }}/artifacts/{{ artifact.artifact_type }}">{{ artifact.stage_name }} · {{ artifact.artifact_type }} · v{{ artifact.version }}</a></p>{% endfor %}</section>
<section><h2>外部调用与错误</h2>{% for attempt in attempts %}<p>{{ attempt.provider }} · {{ attempt.operation }} · {{ attempt.status }} · {{ attempt.external_task_id or '' }} · {{ attempt.error_code or '' }}</p>{% else %}<p>暂无外部调用记录。</p>{% endfor %}</section>
{% if run.status == "failed" %}<form method="post" action="/runs/{{ run.id }}/retry"><button>重试失败阶段</button></form>{% endif %}
{% if run.status not in ["queued", "running", "awaiting_review", "trashed"] %}<form method="post" action="/runs/{{ run.id }}/trash"><button>移到回收站</button></form>{% endif %}
{% endblock %}
```

```html
<!-- src/video_director/web/templates/runs/review.html -->
{% extends "base.html" %}
{% block content %}
<h1>Seedance 提交前审核</h1>
{% include "runs/status_fragment.html" %}
<img src="/runs/{{ run.id }}/artifacts/board.png" alt="角色场景九宫格">
<form method="post" action="/runs/{{ run.id }}/approve">
  <label>分镜 JSON<textarea name="storyboard_json" rows="24" required>{{ storyboard_json }}</textarea></label>
  <label>补充创意要求<textarea name="additional_requirements"></textarea></label>
  <button>确认并提交 Seedance</button>
</form>
<form method="post" action="/runs/{{ run.id }}/review/regenerate-board">
  <label>画板提示词<textarea name="board_prompt" rows="12" required>{{ board_prompt }}</textarea></label>
  <label><input type="checkbox" name="confirm_image_charge" value="YES" required> 我确认这会再次产生一次 GPT Image 费用</label>
  <button>付费重新生成画板</button>
</form>
{% endblock %}
```

```html
<!-- src/video_director/web/templates/runs/status_fragment.html -->
<section id="run-status"
         hx-get="/runs/{{ run.id }}/status"
         hx-trigger="every 3s"
         hx-swap="outerHTML">
  <strong>{{ run.status }}</strong>
  <span>{{ run.current_stage }}</span>
  <progress value="{{ completed_stages }}" max="{{ total_stages }}"></progress>
</section>
```

```html
<!-- src/video_director/web/templates/system/status.html -->
{% extends "base.html" %}
{% block content %}
<h1>系统状态</h1>
<section><h2>配置</h2>{% for key,value in config.items() %}<p>{{ key }}: {{ value }}</p>{% endfor %}</section>
<section><h2>诊断</h2>{% for key,value in doctor.items() %}<p>{{ key }}: {{ value }}</p>{% endfor %}</section>
{% endblock %}
```

Add artifact listing and the safe export implementation:

```python
# append to ArtifactRepository
def list_for_run(self, run_id: str) -> list[dict[str, object]]:
    with self.db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM artifacts WHERE run_id=? ORDER BY created_at,version",
            (run_id,),
        ).fetchall()
    return [dict(row) for row in rows]
```

Add the matching read-only attempt query:

```python
# append to ApiAttemptRepository
def list_for_run(self, run_id: str) -> list[dict[str, object]]:
    with self.db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM api_attempts WHERE run_id=? ORDER BY created_at,attempt_number",
            (run_id,),
        ).fetchall()
    return [dict(row) for row in rows]
```

```python
# src/video_director/services/exports.py
from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

from video_director.storage.redaction import redact


class ExportService:
    def __init__(self, settings, artifacts, store) -> None:
        self.settings = settings
        self.artifacts = artifacts
        self.store = store

    def build_safe_export(self, run_id: str) -> Path:
        secrets = (
            self.settings.openai_api_key.get_secret_value(),
            self.settings.ark_api_key.get_secret_value(),
        )
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for row in self.artifacts.list_for_run(run_id):
                source = self.store._resolve(Path(str(row["relative_path"])))
                payload = source.read_bytes()
                if row["mime_type"] == "application/json":
                    value = redact(json.loads(payload), secrets)
                    payload = json.dumps(value, ensure_ascii=False, indent=2).encode()
                elif str(row["mime_type"]).startswith("text/"):
                    payload = str(redact(payload.decode(), secrets)).encode()
                member = f"{row['artifact_type']}.v{row['version']}{source.suffix}"
                archive.writestr(member, payload)
        stored = self.store.atomic_write(Path("runs") / run_id / "export.zip", output.getvalue())
        return stored.absolute_path
```

The export iterates only registered artifact rows, resolves every source under `data/`, and rewrites JSON/text through `redact`; `.env` has no code path into the archive.

Implement the system route using public summaries only:

```python
# src/video_director/web/routes/system.py
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

templates = Jinja2Templates(directory=Path(__file__).parents[1] / "templates")
router = APIRouter()


@router.get("/system", response_class=HTMLResponse)
def system_status(request: Request) -> HTMLResponse:
    services = request.app.state.services
    context = {
        "config": services.settings.public_summary(),
        "doctor": services.doctor.public_summary(),
    }
    return templates.TemplateResponse(request, "system/status.html", context)
```

Update the application factory so all three route groups are reachable:

```python
# src/video_director/web/app.py
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from video_director.web.dependencies import AppServices
from video_director.web.routes import products, runs, system


def create_app(services: AppServices) -> FastAPI:
    app = FastAPI(title="AI Video Director")
    app.state.services = services
    for router in (products.router, runs.router, system.router):
        app.include_router(router)
    app.mount("/static", StaticFiles(directory=products.STATIC_DIR), name="static")
    return app
```

- [ ] **Step 5: Run tests and commit**

Run: `.venv/bin/pytest tests/integration/test_run_routes.py tests/integration/test_safe_export.py -q`
Expected: all run creation, review approval, paid board-regeneration gate, retry/trash, artifact download, and safe-export tests PASS.

```bash
git add src/video_director/web src/video_director/services src/video_director/persistence/repos.py tests/integration/test_run_routes.py tests/integration/test_safe_export.py
git commit -m "feat: add reviewable generation workspace"
```

## Task 12: CLI, One-Command Launcher, End-to-End Tests, and Operator Documentation

**Files:**
- Create: `src/video_director/cli.py`
- Create: `src/video_director/services/doctor.py`
- Create: `scripts/run.command`
- Create: `README.md`
- Create: `tests/e2e/test_full_local_flow.py`
- Create: `tests/e2e/test_cli.py`
- Create: `tests/e2e/test_paid_smoke_gate.py`
- Create: `tests/e2e/test_real_paid_smoke.py`
- Modify: `pyproject.toml`

**Interfaces:**
- Produces commands: `video-director migrate`, `video-director worker`, `video-director web`, `video-director doctor`
- Produces: `./scripts/run.command` starts migrations, Worker, and Web and stops both cleanly.
- Produces: paid smoke test runs only with `CONFIRM_PAID_SMOKE=YES`.

- [ ] **Step 1: Write failing end-to-end and paid-gate tests**

```python
# tests/e2e/test_cli.py
from video_director.cli import parser


def test_cli_accepts_all_operator_commands() -> None:
    for command in ("migrate", "worker", "web", "doctor"):
        assert parser().parse_args([command]).command == command
```

```python
# tests/e2e/test_paid_smoke_gate.py
import os

import pytest


def test_paid_smoke_is_skipped_without_exact_confirmation() -> None:
    if os.getenv("CONFIRM_PAID_SMOKE") != "YES":
        pytest.skip("paid smoke test requires CONFIRM_PAID_SMOKE=YES")
    assert os.environ["CONFIRM_PAID_SMOKE"] == "YES"
```

```python
# tests/e2e/test_real_paid_smoke.py
import os
import time
from uuid import uuid4

import pytest

from video_director.config import Settings
from video_director.web.dependencies import build_services


@pytest.mark.skipif(
    os.getenv("CONFIRM_PAID_SMOKE") != "YES",
    reason="paid smoke test requires CONFIRM_PAID_SMOKE=YES",
)
def test_real_paid_smoke() -> None:
    product_id = os.environ["PAID_SMOKE_PRODUCT_ID"]
    services = build_services(Settings.load())
    snapshot = services.products.get_snapshot(product_id)
    run_id = services.runs.create_run(
        product_id, snapshot, "paid smoke test", 15, False, str(uuid4())
    )
    deadline = time.monotonic() + 1800
    while time.monotonic() < deadline:
        services.worker.run_once()
        run = services.runs.get(run_id)
        if run["status"] in {
            "completed", "completed_with_warnings", "failed", "submission_unknown"
        }:
            break
        time.sleep(1)
    run = services.runs.get(run_id)
    assert run["status"] in {"completed", "completed_with_warnings"}
    with services.db.connect() as conn:
        count = conn.execute(
            """SELECT COUNT(*) FROM api_attempts
               WHERE run_id=? AND operation='create_video_task'""",
            (run_id,),
        ).fetchone()[0]
    assert count == 1
```

```python
# tests/e2e/test_full_local_flow.py
from pathlib import Path

from video_director.persistence.db import Database
from video_director.persistence.repos import ArtifactRepository, RunRepository
from video_director.storage.files import ArtifactStore
from video_director.workflow.worker import Worker


def test_mocked_full_flow_reaches_completed_without_real_network(tmp_path: Path) -> None:
    database = Database(tmp_path / "app.db")
    database.migrate()
    store = ArtifactStore(tmp_path)
    runs = RunRepository(database)
    artifacts = ArtifactRepository(database)
    with database.transaction() as conn:
        conn.execute(
            "INSERT INTO products(id,name,analysis_status,created_at,updated_at) VALUES('p1','Cup','confirmed','now','now')"
        )
    run_id = runs.create_run(
        "p1", {"name": "Cup", "analysis": {}}, "", 15, False, "mock-e2e"
    )
    seedance_create_calls = 0

    def add(stage: str, name: str, payload: bytes, mime: str) -> None:
        stored = store.atomic_write(Path("runs") / run_id / name, payload)
        artifacts.add(run_id, stage, name, stored, mime)

    def submit_seedance(_: str) -> None:
        nonlocal seedance_create_calls
        seedance_create_calls += 1

    handlers = {
        "prepare_input": lambda _: add("prepare_input", "input-snapshot.json", b"{}", "application/json"),
        "generate_creative_plan": lambda _: add("generate_creative_plan", "creative-plan.json", b"{}", "application/json"),
        "compile_board_prompt": lambda _: add("compile_board_prompt", "board-prompt.txt", b"board", "text/plain"),
        "generate_board": lambda _: add("generate_board", "board.png", b"png", "image/png"),
        "generate_storyboard": lambda _: add("generate_storyboard", "storyboard.json", b"{}", "application/json"),
        "compile_seedance_request": lambda _: add("compile_seedance_request", "seedance-prompt.txt", b"prompt", "text/plain"),
        "submit_seedance": submit_seedance,
        "poll_seedance": lambda _: add("poll_seedance", "seedance-response.redacted.json", b"{}", "application/json"),
        "download_video": lambda _: add("download_video", "final.mp4", b"mock-video", "video/mp4"),
        "validate_media": lambda _: (
            add("validate_media", "validation-report.json", b"{}", "application/json"),
            runs.set_terminal_status(run_id, []),
        ),
    }
    worker = Worker(runs, handlers, store)
    for _ in range(20):
        if not worker.run_once():
            break
    run = runs.get(run_id)
    assert run["status"] == "completed"
    assert artifacts.latest(run_id, "board.png") is not None
    assert artifacts.latest(run_id, "storyboard.json") is not None
    assert artifacts.latest(run_id, "final.mp4") is not None
    assert seedance_create_calls == 1
```

- [ ] **Step 2: Run tests and verify failure**

Run: `.venv/bin/pytest tests/e2e/test_cli.py tests/e2e/test_full_local_flow.py tests/e2e/test_paid_smoke_gate.py -q`
Expected: one FAIL because `video_director.cli` does not exist, the mocked full flow PASS, and the paid gate SKIP.

- [ ] **Step 3: Implement CLI construction without importing secrets into templates**

```python
# src/video_director/services/doctor.py
from __future__ import annotations

import shutil
import time
from pathlib import Path


class Doctor:
    def __init__(self, settings, db) -> None:
        self.settings = settings
        self.db = db

    def public_summary(self) -> dict[str, object]:
        heartbeat = self.settings.data_dir / "worker.heartbeat"
        env_file = Path(".env")
        worker_alive = heartbeat.exists() and time.time() - heartbeat.stat().st_mtime < 10
        env_permissions_secure = (
            not env_file.exists() or env_file.stat().st_mode & 0o077 == 0
        )
        with self.db.connect() as conn:
            database_ok = conn.execute("SELECT 1").fetchone()[0] == 1
        usage = shutil.disk_usage(self.settings.data_dir)
        return {
            "ffmpeg": shutil.which("ffmpeg") is not None,
            "ffprobe": shutil.which("ffprobe") is not None,
            "database": database_ok,
            "worker_alive": worker_alive,
            "env_permissions_secure": env_permissions_secure,
            "disk_free_bytes": usage.free,
        }

    def as_text(self) -> str:
        values = self.public_summary()
        return "\n".join(f"{key}: {value}" for key, value in values.items())
```

Replace the initial `AppServices` dataclass with the complete dependency container and factory:

```python
# src/video_director/web/dependencies.py
from __future__ import annotations

from dataclasses import dataclass

from video_director.config import Settings
from video_director.persistence.db import Database
from video_director.persistence.repos import (
    ApiAttemptRepository,
    ArtifactRepository,
    ProductImageRepository,
    ProductRepository,
    RunRepository,
)
from video_director.providers.openai_images import OpenAIImageProvider
from video_director.providers.openai_reasoning import OpenAIReasoningProvider
from video_director.providers.seedance import SeedanceProvider
from video_director.services.doctor import Doctor
from video_director.services.exports import ExportService
from video_director.services.media import MediaValidator
from video_director.services.products import ProductService
from video_director.services.reviews import ReviewService
from video_director.storage.files import ArtifactStore
from video_director.workflow.stages import MediaStages, PreparationStages, SeedanceStages
from video_director.workflow.worker import Worker


@dataclass
class AppServices:
    settings: Settings
    db: Database
    products: ProductRepository
    product_images: ProductImageRepository
    runs: RunRepository
    artifacts: ArtifactRepository
    attempts: ApiAttemptRepository
    product_service: ProductService
    review_service: ReviewService
    export_service: ExportService
    worker: Worker
    doctor: Doctor
    store: ArtifactStore


def build_services(settings: Settings) -> AppServices:
    db = Database(settings.data_dir / "app.db")
    db.migrate()
    store = ArtifactStore(settings.data_dir)
    products = ProductRepository(db)
    product_images = ProductImageRepository(db, settings.data_dir)
    runs = RunRepository(db)
    artifacts = ArtifactRepository(db)
    attempts = ApiAttemptRepository(db)
    reasoning = OpenAIReasoningProvider(settings)
    images = OpenAIImageProvider(settings)
    seedance_provider = SeedanceProvider(settings)
    product_service = ProductService(products, reasoning)
    preparation = PreparationStages(
        runs, products, product_images, artifacts, store, reasoning, images
    )
    seedance = SeedanceStages(runs, attempts, artifacts, store, seedance_provider)
    media_validator = MediaValidator(store)
    media = MediaStages(runs, artifacts, store, media_validator)
    handlers = {
        "prepare_input": preparation.prepare_input,
        "generate_creative_plan": preparation.generate_creative_plan,
        "compile_board_prompt": preparation.compile_board_prompt,
        "generate_board": preparation.generate_board,
        "generate_storyboard": preparation.generate_storyboard,
        "compile_seedance_request": preparation.compile_seedance_request,
        "submit_seedance": seedance.submit,
        "poll_seedance": seedance.poll,
        "download_video": media.download,
        "validate_media": media.validate,
    }
    worker = Worker(runs, handlers, store)
    return AppServices(
        settings=settings,
        db=db,
        products=products,
        product_images=product_images,
        runs=runs,
        artifacts=artifacts,
        attempts=attempts,
        product_service=product_service,
        review_service=ReviewService(db, runs, artifacts, store),
        export_service=ExportService(settings, artifacts, store),
        worker=worker,
        doctor=Doctor(settings, db),
        store=store,
    )
```

```python
# src/video_director/cli.py
from __future__ import annotations

import argparse

import uvicorn

from video_director.config import Settings
from video_director.persistence.db import Database


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(prog="video-director")
    result.add_argument("command", choices=("migrate", "worker", "web", "doctor"))
    return result


def main() -> None:
    args = parser().parse_args()
    settings = Settings.load()
    database = Database(settings.data_dir / "app.db")
    if args.command == "migrate":
        database.migrate()
        return
    if args.command == "doctor":
        from video_director.web.dependencies import build_services
        print(build_services(settings).doctor.as_text())
        return
    if args.command == "worker":
        from video_director.web.dependencies import build_services
        build_services(settings).worker.run_forever()
        return
    from video_director.web.app import create_app
    from video_director.web.dependencies import build_services

    uvicorn.run(create_app(build_services(settings)), host="127.0.0.1", port=8765)


if __name__ == "__main__":
    main()
```

Add to `pyproject.toml`:

```toml
[project.scripts]
video-director = "video_director.cli:main"
```

- [ ] **Step 4: Implement the launcher and document exact operator commands**

```bash
#!/bin/zsh
# scripts/run.command
set -euo pipefail
cd "${0:A:h}/.."
if [[ ! -x .venv/bin/video-director ]]; then
  echo "Run ./scripts/setup.command first."
  exit 1
fi
.venv/bin/video-director migrate
.venv/bin/video-director doctor
.venv/bin/video-director worker &
worker_pid=$!
cleanup() {
  kill "$worker_pid" 2>/dev/null || true
  wait "$worker_pid" 2>/dev/null || true
}
trap cleanup EXIT INT TERM
open "http://127.0.0.1:8765"
.venv/bin/video-director web
```

`README.md` must include these commands verbatim:

```bash
./scripts/setup.command
cp .env.example .env
chmod 600 .env
./scripts/run.command
.venv/bin/pytest -q
CONFIRM_PAID_SMOKE=YES PAID_SMOKE_PRODUCT_ID=<confirmed-product-id> \
  .venv/bin/pytest tests/e2e/test_real_paid_smoke.py -q
```

The README must state that the last command incurs real GPT, GPT Image and Seedance charges, that Seedance output resolution and frame rate are model results rather than prompt guarantees, and that product identity must be reviewed manually.

- [ ] **Step 5: Run all verification gates**

Run: `.venv/bin/ruff check src tests`
Expected: `All checks passed!`

Run: `.venv/bin/pytest -q`
Expected: all non-paid tests PASS and paid smoke tests SKIP.

Run: `.venv/bin/pytest --cov=video_director --cov-report=term-missing -q`
Expected: at least 85% statement coverage for `config`, `storage`, `domain`, `persistence`, `workflow`, `providers`, `services`, and `web/routes`.

Run: `rg -n 'openai-secret|ark-secret|sk-[A-Za-z0-9]' data src 2>/dev/null`
Expected: no matches.

Run: `git status --short`
Expected: `.env`, `data/`, generated images and videos are absent from output.

- [ ] **Step 6: Manually verify the local UI without paid calls**

Run: `./scripts/run.command`
Expected: browser opens `http://127.0.0.1:8765`; product library, new run, history, detail, review and system status pages load; stopping the command terminates both Web and Worker.

- [ ] **Step 7: Commit the completed local application**

```bash
git add README.md pyproject.toml scripts/run.command src/video_director/cli.py tests/e2e
git commit -m "feat: deliver local product video generator"
```

## Final Execution Checklist

- [ ] Confirm `.env` permissions are `600` and `.env` is ignored.
- [ ] Confirm no real provider call occurs in `pytest -q`.
- [ ] Confirm review mode pauses once and default mode does not pause.
- [ ] Confirm a Seedance external task ID survives Worker restart.
- [ ] Confirm `submission_unknown` cannot be automatically requeued.
- [ ] Confirm a failed media-quality check ends in `completed_with_warnings` without a new generation call.
- [ ] Confirm exported ZIP contains only registered, redacted artifacts.
- [ ] Confirm the existing 15-second Seedance sample passes FFprobe validation.
- [ ] Ask the user before running `CONFIRM_PAID_SMOKE=YES`.
