# Batch Video Catalog Import Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the first independently testable phase of batch video generation: product families, concrete SKU variants, aliases, standard CSV/XLSX catalog import, and mixed product-image ingestion without changing the existing video workflow.

**Architecture:** Keep SQLite as the source of truth and preserve `products` as the concrete runnable SKU entity. Add additive, repeatable schema migration; parse standard catalog files into strict Pydantic rows; import one row at a time through a focused catalog service; and route manual, ZIP, and HTTPS image inputs through one validated image pipeline. Qdrant, free-form brief parsing, batch matching/review, and batch video scheduling are separate implementation plans that consume the interfaces produced here.

**Tech Stack:** Python 3.12, FastAPI, Pydantic 2, SQLite WAL, Jinja2, Pillow, httpx, openpyxl, pytest, respx, Ruff.

## Global Constraints

- Preserve the current 15-second, 10-stage single-video workflow and its existing routes.
- Preserve existing product IDs, analyses, images, confirmed products, runs, and artifacts during migration.
- Never invent an SKU for a legacy product; migrated products with no SKU remain usable for existing single-run creation but cannot exact-match a catalog SKU.
- A concrete product variant owns its SKU, model, color, variant attributes, analysis, and images; a product family owns only shared identity fields.
- SQL is the only product source of truth; no vector store is introduced in this plan.
- Accept product catalogs only as `.xlsx` or `.csv`; free-form `.docx` belongs to the matching/review phase.
- Document/table upload limit is 20 MB; image ZIP limit is 500 MB; extracted ZIP limit is 1 GB and 2000 files; single-image limit is 20 MB.
- Reject ZIP absolute paths, parent traversal, symlinks, unsupported image types, private-network URLs, cloud metadata URLs, excessive redirects, and oversized responses.
- Product import can contain up to 2000 catalog rows; the 200-item limit applies to future video-task batches, not the product catalog.
- Tests must not call real OpenAI, image-generation, Seedance, or public image services.
- Keep `.env`, `data/`, imported files, downloaded images, reports, `.superpowers/`, user media, and generated videos out of Git.

---

## File Structure

**Create**

- `src/video_director/catalog.py` — catalog row models, SKU normalization, import result types.
- `src/video_director/importers/__init__.py` — import package marker and public exports.
- `src/video_director/importers/catalog_files.py` — standard CSV/XLSX parsing and template generation.
- `src/video_director/catalog_images.py` — shared image decoding, safe ZIP extraction, safe HTTPS fetching.
- `src/video_director/catalog_import.py` — row-isolated product import orchestration and report persistence.
- `src/video_director/templates/product_import.html` — product catalog import and result page.
- `tests/unit/test_catalog_schema.py` — additive migration and legacy backfill tests.
- `tests/unit/test_catalog.py` — normalization, catalog model, repository, and alias tests.
- `tests/unit/test_catalog_files.py` — CSV/XLSX parser and template tests.
- `tests/unit/test_catalog_images.py` — image, ZIP, and HTTPS safety tests.
- `tests/integration/test_catalog_import.py` — import service end-to-end tests with local fakes.

**Modify**

- `pyproject.toml` — add bounded `openpyxl` dependency.
- `.env.example` — document catalog limits and remote-image timeouts.
- `.gitignore` — add `.superpowers/` and spreadsheet/ZIP import-report exclusions without ignoring source fixtures.
- `src/video_director/config.py` — validated catalog and image-ingestion settings.
- `src/video_director/schema.sql` — canonical new-database catalog schema and indexes.
- `src/video_director/db.py` — repeatable migration for existing databases.
- `src/video_director/repos.py` — product-family, SKU, alias, upsert, lookup, snapshot, and image-dedup methods.
- `src/video_director/web.py` — shared image validation, manual SKU fields, import routes, service wiring.
- `src/video_director/templates/products.html` — SKU-aware manual form, product cards, and import entry point.
- `src/video_director/static/app.css` — import summary, row-error, and SKU metadata styles.
- `src/video_director/static/app.js` — catalog/ZIP filename feedback only; no client-side trust decisions.
- `tests/conftest.py` — SKU-capable product fixture while retaining legacy coverage.
- `tests/unit/test_foundation.py` — schema, settings, and snapshot regression assertions.
- `tests/integration/test_web.py` — manual SKU form, template download, and import-route assertions.
- `README.md` — document catalog template, filename convention, limits, and migration behavior.

---

### Task 1: Add a Repeatable Product-Catalog Migration

**Files:**
- Create: `tests/unit/test_catalog_schema.py`
- Modify: `src/video_director/schema.sql:1-23`
- Modify: `src/video_director/db.py:1-43`

**Interfaces:**
- Consumes: existing `Database(path: Path)` and `Database.migrate() -> None`.
- Produces: catalog tables/columns plus a still-idempotent `Database.migrate() -> None` that backfills `family_id` without generating SKU values.

- [ ] **Step 1: Write the failing legacy-migration tests**

```python
# tests/unit/test_catalog_schema.py
import sqlite3
from pathlib import Path

from video_director.db import Database


def create_legacy_database(path: Path) -> None:
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        CREATE TABLE products (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            user_notes TEXT NOT NULL DEFAULT '',
            analysis_json TEXT,
            analysis_status TEXT NOT NULL DEFAULT 'draft',
            confirmed_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        INSERT INTO products(id,name,user_notes,created_at,updated_at)
        VALUES('legacy-product','Pink Dryer','', '2026-07-19', '2026-07-19');
        """
    )
    connection.commit()
    connection.close()


def test_migrate_backfills_family_without_inventing_sku(tmp_path: Path) -> None:
    path = tmp_path / "app.db"
    create_legacy_database(path)

    database = Database(path)
    database.migrate()
    database.migrate()

    with database.connect() as connection:
        product = connection.execute(
            "SELECT family_id,sku,sku_normalized FROM products WHERE id='legacy-product'"
        ).fetchone()
        family = connection.execute(
            "SELECT name FROM product_families WHERE id=?", (product["family_id"],)
        ).fetchone()
    assert product["sku"] is None
    assert product["sku_normalized"] is None
    assert family["name"] == "Pink Dryer"


def test_catalog_indexes_reject_duplicate_normalized_sku(tmp_path: Path) -> None:
    database = Database(tmp_path / "app.db")
    database.migrate()
    with database.transaction() as connection:
        family_id = "family"
        connection.execute(
            "INSERT INTO product_families(id,name,name_normalized,brand,brand_normalized,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
            (family_id, "Dryer", "DRYER", "", "", "now", "now"),
        )
        connection.execute(
            "INSERT INTO products(id,family_id,name,sku,sku_normalized,user_notes,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
            ("one", family_id, "One", "HD-01", "HD01", "", "now", "now"),
        )
        try:
            connection.execute(
                "INSERT INTO products(id,family_id,name,sku,sku_normalized,user_notes,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
                ("two", family_id, "Two", "HD 01", "HD01", "", "now", "now"),
            )
        except sqlite3.IntegrityError:
            pass
        else:
            raise AssertionError("duplicate normalized SKU was accepted")
```

- [ ] **Step 2: Run the migration tests and confirm the red state**

Run: `.venv/bin/pytest tests/unit/test_catalog_schema.py -q`

Expected: FAIL because `product_families`, `family_id`, `sku`, and `sku_normalized` do not exist.

- [ ] **Step 3: Extend the canonical schema**

Put `product_families` before `products`, add nullable catalog fields to `products`, add aliases, and deduplicate product images:

```sql
CREATE TABLE IF NOT EXISTS product_families (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    name_normalized TEXT NOT NULL,
    brand TEXT NOT NULL DEFAULT '',
    brand_normalized TEXT NOT NULL DEFAULT '',
    shared_notes TEXT NOT NULL DEFAULT '',
    shared_selling_points_json TEXT NOT NULL DEFAULT '[]',
    shared_forbidden_claims_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(name_normalized, brand_normalized)
);

CREATE TABLE IF NOT EXISTS products (
    id TEXT PRIMARY KEY,
    family_id TEXT REFERENCES product_families(id),
    name TEXT NOT NULL,
    sku TEXT,
    sku_normalized TEXT,
    model_number TEXT NOT NULL DEFAULT '',
    color TEXT NOT NULL DEFAULT '',
    variant_attributes_json TEXT NOT NULL DEFAULT '{}',
    user_notes TEXT NOT NULL DEFAULT '',
    analysis_json TEXT,
    analysis_status TEXT NOT NULL DEFAULT 'draft',
    confirmed_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS product_aliases (
    id TEXT PRIMARY KEY,
    product_id TEXT NOT NULL REFERENCES products(id),
    alias TEXT NOT NULL,
    alias_normalized TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_products_sku_normalized
ON products(sku_normalized) WHERE sku_normalized IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS ux_product_images_product_sha
ON product_images(product_id, sha256);
```

- [ ] **Step 4: Implement additive migration and legacy-family backfill**

Add focused helpers to `Database` and call them after `executescript`:

```python
def _columns(self, connection: sqlite3.Connection, table: str) -> set[str]:
    return {str(row[1]) for row in connection.execute(f"PRAGMA table_info({table})")}

def _migrate_product_catalog(self, connection: sqlite3.Connection) -> None:
    additions = {
        "family_id": "TEXT REFERENCES product_families(id)",
        "sku": "TEXT",
        "sku_normalized": "TEXT",
        "model_number": "TEXT NOT NULL DEFAULT ''",
        "color": "TEXT NOT NULL DEFAULT ''",
        "variant_attributes_json": "TEXT NOT NULL DEFAULT '{}'",
    }
    columns = self._columns(connection, "products")
    for name, declaration in additions.items():
        if name not in columns:
            connection.execute(f"ALTER TABLE products ADD COLUMN {name} {declaration}")

    rows = connection.execute(
        "SELECT id,name,created_at,updated_at FROM products WHERE family_id IS NULL"
    ).fetchall()
    for row in rows:
        normalized = " ".join(str(row["name"]).strip().upper().split())
        family = connection.execute(
            "SELECT id FROM product_families WHERE name_normalized=? AND brand_normalized=''",
            (normalized,),
        ).fetchone()
        if family is None:
            family_id = f"legacy-{row['id']}"
            connection.execute(
                """INSERT INTO product_families(
                   id,name,name_normalized,brand,brand_normalized,created_at,updated_at
                   ) VALUES(?,?,?,?,?,?,?)""",
                (
                    family_id,
                    row["name"],
                    normalized,
                    "",
                    "",
                    row["created_at"],
                    row["updated_at"],
                ),
            )
        else:
            family_id = str(family["id"])
        connection.execute("UPDATE products SET family_id=? WHERE id=?", (family_id, row["id"]))

    connection.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_products_sku_normalized "
        "ON products(sku_normalized) WHERE sku_normalized IS NOT NULL"
    )
    connection.execute(
        """DELETE FROM product_images WHERE rowid NOT IN (
           SELECT MIN(rowid) FROM product_images GROUP BY product_id,sha256
           )"""
    )
    connection.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_product_images_product_sha "
        "ON product_images(product_id,sha256)"
    )

def migrate(self) -> None:
    with self.connect() as connection:
        connection.executescript(
            Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
        )
        self._migrate_product_catalog(connection)
        connection.commit()
```

- [ ] **Step 5: Run migration and existing foundation tests**

Run: `.venv/bin/pytest tests/unit/test_catalog_schema.py tests/unit/test_foundation.py -q`

Expected: all tests PASS; calling `migrate()` twice creates no duplicate family and preserves null legacy SKU.

- [ ] **Step 6: Commit the migration slice**

```bash
git add src/video_director/schema.sql src/video_director/db.py tests/unit/test_catalog_schema.py
git commit -m "feat: add SKU catalog schema"
```

---

### Task 2: Define Catalog Models and Repository Contracts

**Files:**
- Create: `src/video_director/catalog.py`
- Create: `tests/unit/test_catalog.py`
- Modify: `src/video_director/repos.py:1-147`
- Modify: `tests/conftest.py:97-122`
- Modify: `tests/unit/test_foundation.py`

**Interfaces:**
- Consumes: catalog tables from Task 1 and existing `ProductAnalysis`.
- Produces:
  - `normalize_identifier(value: str) -> str`
  - `CatalogRow`
  - `CatalogImportIssue`
  - `CatalogImportReport`
  - `ProductRepository.upsert_catalog_product(row: CatalogRow, *, update_existing: bool = True) -> tuple[str, bool]`
  - `ProductRepository.replace_aliases(product_id: str, aliases: list[str]) -> None`
  - `ProductRepository.find_by_identifier(value: str) -> dict[str, object] | None`

- [ ] **Step 1: Write failing normalization and repository tests**

```python
# tests/unit/test_catalog.py
import json
from pathlib import Path

import pytest

from video_director.catalog import CatalogRow, normalize_identifier
from video_director.db import Database
from video_director.repos import ProductRepository


def repository(tmp_path: Path) -> ProductRepository:
    database = Database(tmp_path / "app.db")
    database.migrate()
    return ProductRepository(database, tmp_path)


def row(**changes) -> CatalogRow:
    values = {
        "source_row": 2,
        "sku": "HD-PINK-01",
        "product_name": "Portable Dryer Pink",
        "family_name": "Portable Dryer",
        "brand": "ORIGO",
        "model_number": "HD01",
        "color": "Pink",
        "variant_attributes": {"voltage": "220V"},
        "family_selling_points": ["便携"],
        "family_forbidden_claims": ["禁止编造功率"],
        "aliases": ["PINK DRYER 01"],
        "image_refs": [],
        "user_notes": "Do not invent wattage",
    }
    return CatalogRow.model_validate(values | changes)


def test_identifier_normalization_is_stable() -> None:
    assert normalize_identifier(" hd＿pink-01 ") == "HDPINK01"


def test_catalog_upsert_is_idempotent_and_snapshot_contains_sku(tmp_path: Path) -> None:
    products = repository(tmp_path)
    product_id, created = products.upsert_catalog_product(row())
    second_id, second_created = products.upsert_catalog_product(row(color="Rose Pink"))
    product = products.get(product_id)

    assert created is True
    assert second_created is False
    assert second_id == product_id
    assert product["color"] == "Rose Pink"
    assert json.loads(str(product["variant_attributes_json"])) == {"voltage": "220V"}


def test_alias_cannot_point_to_two_products(tmp_path: Path) -> None:
    products = repository(tmp_path)
    first, _ = products.upsert_catalog_product(row())
    second, _ = products.upsert_catalog_product(row(sku="HD-RED-01", color="Red", aliases=[]))
    products.replace_aliases(first, ["DRYER-ONE"])
    with pytest.raises(ValueError, match="alias already belongs"):
        products.replace_aliases(second, ["DRYER ONE"])


def test_alias_and_sku_share_one_identifier_namespace(tmp_path: Path) -> None:
    products = repository(tmp_path)
    first, _ = products.upsert_catalog_product(row())
    second, _ = products.upsert_catalog_product(
        row(sku="HD-RED-01", color="Red", aliases=[])
    )
    with pytest.raises(ValueError, match="identifier already belongs"):
        products.replace_aliases(second, ["HD-PINK-01"])
    with pytest.raises(ValueError, match="identifier already belongs"):
        products.upsert_catalog_product(
            row(sku="PINK-DRYER-01", aliases=["RED DRYER"])
        )
```

- [ ] **Step 2: Run the focused tests and confirm the red state**

Run: `.venv/bin/pytest tests/unit/test_catalog.py -q`

Expected: FAIL because `video_director.catalog` and repository catalog methods do not exist.

- [ ] **Step 3: Add strict catalog models and normalization**

```python
# src/video_director/catalog.py
import re
import unicodedata
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


def normalize_identifier(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).strip().upper()
    return re.sub(r"[\s_\-]+", "", normalized)


class CatalogRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_row: int = Field(ge=2)
    sku: str = Field(min_length=1, max_length=128)
    product_name: str = Field(min_length=1, max_length=240)
    family_name: str = Field(min_length=1, max_length=240)
    brand: str = Field(default="", max_length=120)
    model_number: str = Field(default="", max_length=120)
    color: str = Field(default="", max_length=120)
    variant_attributes: dict[str, str] = Field(default_factory=dict)
    family_selling_points: list[str] = Field(default_factory=list)
    family_forbidden_claims: list[str] = Field(default_factory=list)
    aliases: list[str] = Field(default_factory=list)
    image_refs: list[str] = Field(default_factory=list)
    user_notes: str = Field(default="", max_length=4000)

    @field_validator("sku")
    @classmethod
    def sku_must_normalize(cls, value: str) -> str:
        if not normalize_identifier(value):
            raise ValueError("SKU is empty after normalization")
        return value.strip()


class CatalogImportIssue(BaseModel):
    source_row: int
    code: str
    message: str


class CatalogImportItem(BaseModel):
    source_row: int
    sku: str
    product_id: str | None = None
    status: Literal["created", "updated", "invalid", "missing_images"]
    message: str = ""


class CatalogImportReport(BaseModel):
    import_id: str
    created: int = 0
    updated: int = 0
    missing_images: int = 0
    invalid: int = 0
    items: list[CatalogImportItem] = Field(default_factory=list)
    issues: list[CatalogImportIssue] = Field(default_factory=list)
```

- [ ] **Step 4: Implement family/SKU upsert, alias replacement, lookup, and snapshot fields**

Extend `ProductRepository` with exact normalized identifiers. Keep `create(name, user_notes)` backward-compatible by making new fields keyword-only. Alias validation stays in the same transaction as the SKU upsert, so a conflict rolls the entire row back:

```python
import sqlite3

from video_director.catalog import CatalogRow, normalize_identifier


def create(
    self,
    name: str,
    user_notes: str,
    *,
    sku: str | None = None,
    family_name: str | None = None,
    brand: str = "",
    model_number: str = "",
    color: str = "",
    variant_attributes: dict[str, str] | None = None,
    family_selling_points: list[str] | None = None,
    family_forbidden_claims: list[str] | None = None,
) -> str:
    if sku is None:
        return self._create_legacy_product(name, user_notes, family_name or name)
    row = CatalogRow(
        source_row=2,
        sku=sku,
        product_name=name,
        family_name=family_name or name,
        brand=brand,
        model_number=model_number,
        color=color,
        variant_attributes=variant_attributes or {},
        family_selling_points=family_selling_points or [],
        family_forbidden_claims=family_forbidden_claims or [],
        user_notes=user_notes,
    )
    product_id, _ = self.upsert_catalog_product(row, update_existing=False)
    return product_id

def _upsert_family(
    self,
    connection: sqlite3.Connection,
    family_name: str,
    brand: str,
    selling_points: list[str],
    forbidden_claims: list[str],
    timestamp: str,
) -> tuple[str, bool]:
    family_name_normalized = " ".join(family_name.strip().upper().split())
    brand_normalized = " ".join(brand.strip().upper().split())
    selling_points_json = json.dumps(
        selling_points, ensure_ascii=False, sort_keys=True
    )
    forbidden_claims_json = json.dumps(
        forbidden_claims, ensure_ascii=False, sort_keys=True
    )
    family = connection.execute(
        """SELECT id,name,brand,shared_selling_points_json,
           shared_forbidden_claims_json FROM product_families
           WHERE name_normalized=? AND brand_normalized=?""",
        (family_name_normalized, brand_normalized),
    ).fetchone()
    if family is not None:
        family_id = str(family["id"])
        if not selling_points:
            selling_points_json = str(family["shared_selling_points_json"])
        if not forbidden_claims:
            forbidden_claims_json = str(family["shared_forbidden_claims_json"])
        changed = any(
            (
                family["name"] != family_name,
                family["brand"] != brand,
                family["shared_selling_points_json"] != selling_points_json,
                family["shared_forbidden_claims_json"] != forbidden_claims_json,
            )
        )
        connection.execute(
            """UPDATE product_families SET name=?,brand=?,
               shared_selling_points_json=?,shared_forbidden_claims_json=?,
               updated_at=? WHERE id=?""",
            (
                family_name,
                brand,
                selling_points_json,
                forbidden_claims_json,
                timestamp,
                family_id,
            ),
        )
        if changed:
            connection.execute(
                """UPDATE products SET
                   analysis_status=CASE
                       WHEN analysis_json IS NOT NULL THEN 'analyzed' ELSE 'draft' END,
                   confirmed_at=NULL,updated_at=? WHERE family_id=?""",
                (timestamp, family_id),
            )
        return family_id, changed
    family_id = str(uuid.uuid4())
    connection.execute(
        """INSERT INTO product_families(
           id,name,name_normalized,brand,brand_normalized,
           shared_selling_points_json,shared_forbidden_claims_json,
           created_at,updated_at
           ) VALUES(?,?,?,?,?,?,?,?,?)""",
        (
            family_id,
            family_name,
            family_name_normalized,
            brand,
            brand_normalized,
            selling_points_json,
            forbidden_claims_json,
            timestamp,
            timestamp,
        ),
    )
    return family_id, False

def _replace_aliases(
    self,
    connection: sqlite3.Connection,
    product_id: str,
    aliases: list[str],
) -> None:
    normalized = [
        (alias.strip(), normalize_identifier(alias))
        for alias in aliases
        if alias.strip()
    ]
    if any(not value for _, value in normalized):
        raise ValueError("alias is empty after normalization")
    for alias, alias_normalized in normalized:
        sku_owner = connection.execute(
            "SELECT id FROM products WHERE sku_normalized=?",
            (alias_normalized,),
        ).fetchone()
        if sku_owner is not None and sku_owner["id"] != product_id:
            raise ValueError(f"identifier already belongs to another product: {alias}")
        owner = connection.execute(
            "SELECT product_id FROM product_aliases WHERE alias_normalized=?",
            (alias_normalized,),
        ).fetchone()
        if owner is not None and owner["product_id"] != product_id:
            raise ValueError(f"alias already belongs to another product: {alias}")
    connection.execute("DELETE FROM product_aliases WHERE product_id=?", (product_id,))
    for alias, alias_normalized in dict.fromkeys(normalized):
        connection.execute(
            """INSERT INTO product_aliases(
               id,product_id,alias,alias_normalized,created_at
               ) VALUES(?,?,?,?,?)""",
            (str(uuid.uuid4()), product_id, alias, alias_normalized, now()),
        )

def upsert_catalog_product(
    self,
    row: CatalogRow,
    *,
    update_existing: bool = True,
) -> tuple[str, bool]:
    sku_normalized = normalize_identifier(row.sku)
    timestamp = now()
    with self.db.transaction() as connection:
        family_id, family_changed = self._upsert_family(
            connection,
            row.family_name,
            row.brand,
            row.family_selling_points,
            row.family_forbidden_claims,
            timestamp,
        )
        existing = connection.execute(
            """SELECT id,family_id,name,user_notes,model_number,color,
               variant_attributes_json FROM products WHERE sku_normalized=?""",
            (sku_normalized,),
        ).fetchone()
        alias_owner = connection.execute(
            "SELECT product_id FROM product_aliases WHERE alias_normalized=?",
            (sku_normalized,),
        ).fetchone()
        if alias_owner is not None and (
            existing is None or alias_owner["product_id"] != existing["id"]
        ):
            raise ValueError(
                f"identifier already belongs to another product: {row.sku}"
            )
        if existing is not None and not update_existing:
            raise ValueError(f"SKU already exists: {row.sku}")
        attributes = json.dumps(row.variant_attributes, ensure_ascii=False, sort_keys=True)
        if existing is None:
            product_id = str(uuid.uuid4())
            connection.execute(
                """INSERT INTO products(
                   id,family_id,name,sku,sku_normalized,model_number,color,
                   variant_attributes_json,user_notes,created_at,updated_at
                   ) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (product_id, family_id, row.product_name, row.sku, sku_normalized,
                 row.model_number, row.color, attributes, row.user_notes, timestamp, timestamp),
            )
            created = True
        else:
            product_id = str(existing["id"])
            identity_changed = any(
                (
                    existing["family_id"] != family_id,
                    family_changed,
                    existing["name"] != row.product_name,
                    existing["user_notes"] != row.user_notes,
                    existing["model_number"] != row.model_number,
                    existing["color"] != row.color,
                    existing["variant_attributes_json"] != attributes,
                )
            )
            connection.execute(
                """UPDATE products SET family_id=?,name=?,sku=?,sku_normalized=?,model_number=?,color=?,
                   variant_attributes_json=?,user_notes=?,
                   analysis_status=CASE
                       WHEN ? AND analysis_json IS NOT NULL THEN 'analyzed'
                       WHEN ? THEN 'draft' ELSE analysis_status END,
                   confirmed_at=CASE WHEN ? THEN NULL ELSE confirmed_at END,
                   updated_at=? WHERE id=?""",
                (
                    family_id,
                    row.product_name,
                    row.sku,
                    sku_normalized,
                    row.model_number,
                    row.color,
                    attributes,
                    row.user_notes,
                    identity_changed,
                    identity_changed,
                    identity_changed,
                    timestamp,
                    product_id,
                ),
            )
            created = False
        self._replace_aliases(connection, product_id, row.aliases)
        return product_id, created

def replace_aliases(self, product_id: str, aliases: list[str]) -> None:
    with self.db.transaction() as connection:
        if connection.execute("SELECT 1 FROM products WHERE id=?", (product_id,)).fetchone() is None:
            raise ValueError("product not found")
        self._replace_aliases(connection, product_id, aliases)

def _create_legacy_product(
    self,
    name: str,
    user_notes: str,
    family_name: str,
) -> str:
    product_id = str(uuid.uuid4())
    timestamp = now()
    with self.db.transaction() as connection:
        family_id, _ = self._upsert_family(
            connection,
            family_name,
            "",
            [],
            [],
            timestamp,
        )
        connection.execute(
            """INSERT INTO products(
               id,family_id,name,sku,sku_normalized,user_notes,created_at,updated_at
               ) VALUES(?,?,?,?,?,?,?,?)""",
            (
                product_id,
                family_id,
                name.strip(),
                None,
                None,
                user_notes.strip(),
                timestamp,
                timestamp,
            ),
        )
    return product_id

def find_by_identifier(self, value: str) -> dict[str, object] | None:
    normalized = normalize_identifier(value)
    with self.db.connect() as connection:
        row = connection.execute(
            "SELECT * FROM products WHERE sku_normalized=?", (normalized,)
        ).fetchone()
        if row is None:
            row = connection.execute(
                """SELECT p.* FROM product_aliases a
                   JOIN products p ON p.id=a.product_id WHERE a.alias_normalized=?""",
                (normalized,),
            ).fetchone()
    return dict(row) if row is not None else None

def list_all(self) -> list[dict[str, object]]:
    with self.db.connect() as connection:
        rows = connection.execute(
            """SELECT p.*,f.name AS family_name,f.brand AS family_brand,
               COUNT(i.id) AS image_count
               FROM products p
               LEFT JOIN product_families f ON f.id=p.family_id
               LEFT JOIN product_images i ON i.product_id=p.id
               GROUP BY p.id ORDER BY p.updated_at DESC"""
        ).fetchall()
    return [dict(row) for row in rows]

def snapshot(self, product_id: str) -> dict[str, object]:
    product = self.get(product_id)
    if product["analysis_status"] != "confirmed":
        raise ValueError("product is not confirmed")
    with self.db.connect() as connection:
        family = connection.execute(
            "SELECT * FROM product_families WHERE id=?",
            (product["family_id"],),
        ).fetchone()
    if family is None:
        raise ValueError("product family not found")
    return {
        "id": product["id"],
        "family_id": product["family_id"],
        "name": product["name"],
        "sku": product["sku"],
        "model_number": product["model_number"],
        "color": product["color"],
        "variant_attributes": json.loads(str(product["variant_attributes_json"])),
        "family": {
            "name": family["name"],
            "brand": family["brand"],
            "shared_selling_points": json.loads(
                str(family["shared_selling_points_json"])
            ),
            "shared_forbidden_claims": json.loads(
                str(family["shared_forbidden_claims_json"])
            ),
        },
        "user_notes": product["user_notes"],
        "analysis": json.loads(str(product["analysis_json"])),
        "confirmed_at": product["confirmed_at"],
    }
```

This legacy branch exists only for migrated callers and regression tests; the web route in Task 6 rejects missing SKU for new products.

- [ ] **Step 5: Update fixtures and run repository regression tests**

Change the confirmed-product fixture to pass a deterministic SKU:

```python
product_id = services.products.create(
    name,
    "No unsupported claims",
    sku=f"TEST-{name.upper().replace(' ', '-')}",
    family_name=name,
)
```

Run: `.venv/bin/pytest tests/unit/test_catalog.py tests/unit/test_foundation.py tests/integration/test_web.py -q`

Expected: all focused tests PASS and existing single-run creation remains valid.

- [ ] **Step 6: Commit the catalog domain slice**

```bash
git add src/video_director/catalog.py src/video_director/repos.py tests/unit/test_catalog.py tests/conftest.py tests/unit/test_foundation.py
git commit -m "feat: add SKU catalog domain"
```

---

### Task 3: Parse Standard CSV/XLSX Catalog Files and Generate a Template

**Files:**
- Create: `src/video_director/importers/__init__.py`
- Create: `src/video_director/importers/catalog_files.py`
- Create: `tests/unit/test_catalog_files.py`
- Modify: `pyproject.toml`
- Modify: `src/video_director/config.py`
- Modify: `.env.example`

**Interfaces:**
- Consumes: `CatalogRow` and `Settings.catalog_import_max_rows`.
- Produces:
  - `parse_catalog_file(filename: str, payload: bytes, max_bytes: int, max_rows: int) -> tuple[list[CatalogRow], list[CatalogImportIssue]]`
  - `build_catalog_template() -> bytes`

- [ ] **Step 1: Add failing parser and template tests**

```python
# tests/unit/test_catalog_files.py
from io import BytesIO

from openpyxl import load_workbook

from video_director.importers.catalog_files import build_catalog_template, parse_catalog_file


def test_csv_parser_isolates_bad_rows() -> None:
    payload = (
        "SKU,产品名称,系列,品牌,型号,颜色,规格JSON,系列共用卖点,系列禁用声明,别名,图片,产品备注\n"
        'HD-PINK-01,粉色吹风机,便携吹风机,ORIGO,HD01,粉色,"{""voltage"":""220V""}",便携,禁止编造功率,PINK-DRYER,HD-PINK-01__01.png,禁止编造功率\n'
        ",缺少 SKU,便携吹风机,ORIGO,,,,,,,,\n"
    ).encode("utf-8-sig")
    rows, issues = parse_catalog_file("catalog.csv", payload, 20 * 1024 * 1024, 2000)
    assert [row.sku for row in rows] == ["HD-PINK-01"]
    assert [(issue.source_row, issue.code) for issue in issues] == [(3, "invalid_row")]


def test_xlsx_template_contains_exact_headers() -> None:
    workbook = load_workbook(BytesIO(build_catalog_template()), read_only=True)
    headers = [cell.value for cell in next(workbook.active.iter_rows())]
    assert headers == [
        "SKU",
        "产品名称",
        "系列",
        "品牌",
        "型号",
        "颜色",
        "规格JSON",
        "系列共用卖点",
        "系列禁用声明",
        "别名",
        "图片",
        "产品备注",
    ]
```

- [ ] **Step 2: Run tests and confirm missing parser failures**

Run: `.venv/bin/pytest tests/unit/test_catalog_files.py -q`

Expected: FAIL because the importer module and `openpyxl` dependency do not exist.

- [ ] **Step 3: Add bounded dependency and settings**

Add to `pyproject.toml` dependencies:

```toml
"openpyxl>=3.1,<4",
```

Add to `Settings`:

```python
catalog_document_max_bytes: int = Field(default=20 * 1024 * 1024, ge=1024)
catalog_import_max_rows: int = Field(default=2000, ge=1, le=10000)
catalog_zip_max_bytes: int = Field(default=500 * 1024 * 1024, ge=1024)
catalog_unpacked_max_bytes: int = Field(default=1024 * 1024 * 1024, ge=1024)
catalog_max_files: int = Field(default=2000, ge=1, le=10000)
catalog_image_max_bytes: int = Field(default=20 * 1024 * 1024, ge=1024)
catalog_image_timeout_seconds: int = Field(default=15, ge=1, le=120)
catalog_image_max_redirects: int = Field(default=3, ge=0, le=5)
```

Append matching defaults to `.env.example`:

```dotenv
CATALOG_DOCUMENT_MAX_BYTES=20971520
CATALOG_IMPORT_MAX_ROWS=2000
CATALOG_ZIP_MAX_BYTES=524288000
CATALOG_UNPACKED_MAX_BYTES=1073741824
CATALOG_MAX_FILES=2000
CATALOG_IMAGE_MAX_BYTES=20971520
CATALOG_IMAGE_TIMEOUT_SECONDS=15
CATALOG_IMAGE_MAX_REDIRECTS=3
```

Run: `.venv/bin/pip install -e '.[dev]'`

Expected: install succeeds and `openpyxl` imports inside the virtual environment.

- [ ] **Step 4: Implement strict header mapping, row isolation, and template output**

Use this exact public shape in `catalog_files.py`:

```python
import csv
import json
from io import BytesIO, StringIO
from pathlib import Path

from openpyxl import Workbook, load_workbook
from pydantic import ValidationError

from video_director.catalog import CatalogImportIssue, CatalogRow

HEADERS = (
    "SKU",
    "产品名称",
    "系列",
    "品牌",
    "型号",
    "颜色",
    "规格JSON",
    "系列共用卖点",
    "系列禁用声明",
    "别名",
    "图片",
    "产品备注",
)


def _split(value: object) -> list[str]:
    return [part.strip() for part in str(value or "").replace("；", "|").replace(";", "|").split("|") if part.strip()]


def _row(source_row: int, values: dict[str, object]) -> CatalogRow:
    attributes_raw = str(values.get("规格JSON") or "{}").strip()
    attributes = json.loads(attributes_raw)
    if not isinstance(attributes, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in attributes.items()):
        raise ValueError("规格JSON必须是字符串键值对象")
    return CatalogRow(
        source_row=source_row,
        sku=str(values.get("SKU") or "").strip(),
        product_name=str(values.get("产品名称") or "").strip(),
        family_name=str(values.get("系列") or values.get("产品名称") or "").strip(),
        brand=str(values.get("品牌") or "").strip(),
        model_number=str(values.get("型号") or "").strip(),
        color=str(values.get("颜色") or "").strip(),
        variant_attributes=attributes,
        family_selling_points=_split(values.get("系列共用卖点")),
        family_forbidden_claims=_split(values.get("系列禁用声明")),
        aliases=_split(values.get("别名")),
        image_refs=_split(values.get("图片")),
        user_notes=str(values.get("产品备注") or "").strip(),
    )


def parse_catalog_file(filename: str, payload: bytes, max_bytes: int, max_rows: int) -> tuple[list[CatalogRow], list[CatalogImportIssue]]:
    if len(payload) > max_bytes:
        raise ValueError("产品目录文件超过大小上限")
    suffix = Path(filename).suffix.lower()
    if suffix == ".csv":
        reader = csv.DictReader(StringIO(payload.decode("utf-8-sig")))
        headers = [str(value or "").strip() for value in (reader.fieldnames or [])]
        records = list(reader)
    elif suffix == ".xlsx":
        sheet = load_workbook(BytesIO(payload), read_only=True, data_only=True).active
        raw = list(sheet.iter_rows(values_only=True))
        if not raw:
            raise ValueError("产品目录为空")
        headers = [str(value or "").strip() for value in raw[0]]
        records = [dict(zip(headers, values)) for values in raw[1:]]
    else:
        raise ValueError("只支持 .csv 和 .xlsx 产品目录")
    if headers != list(HEADERS):
        raise ValueError(f"产品目录表头必须是: {' | '.join(HEADERS)}")
    if len(records) > max_rows:
        raise ValueError("产品目录行数超过上限")
    rows: list[CatalogRow] = []
    issues: list[CatalogImportIssue] = []
    for source_row, values in enumerate(records, 2):
        try:
            rows.append(_row(source_row, values))
        except (ValueError, json.JSONDecodeError, ValidationError) as error:
            issues.append(CatalogImportIssue(source_row=source_row, code="invalid_row", message=str(error)))
    return rows, issues


def build_catalog_template() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "产品目录"
    sheet.append(HEADERS)
    sheet.append(
        [
            "HD-PINK-01",
            "粉色吹风机",
            "便携吹风机",
            "ORIGO",
            "HD01",
            "粉色",
            '{"voltage":"220V"}',
            "便携",
            "禁止编造功率",
            "PINK-DRYER",
            "HD-PINK-01__01.png",
            "禁止编造未提供参数",
        ]
    )
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()
```

- [ ] **Step 5: Run parser, settings, and lint checks**

Run: `.venv/bin/pytest tests/unit/test_catalog_files.py tests/unit/test_foundation.py -q`

Expected: all tests PASS.

Run: `.venv/bin/ruff check src/video_director/importers src/video_director/catalog.py tests/unit/test_catalog_files.py`

Expected: exit 0 with no diagnostics.

- [ ] **Step 6: Commit the parser slice**

```bash
git add pyproject.toml .env.example src/video_director/config.py src/video_director/importers tests/unit/test_catalog_files.py
git commit -m "feat: parse product catalog files"
```

---

### Task 4: Unify Manual, ZIP, and HTTPS Product Images Safely

**Files:**
- Create: `src/video_director/catalog_images.py`
- Create: `tests/unit/test_catalog_images.py`
- Modify: `src/video_director/web.py:137-154`
- Modify: `src/video_director/repos.py:43-73`

**Interfaces:**
- Consumes: Task 3 image limits and `normalize_identifier()`.
- Produces:
  - `ValidatedImage`
  - `ImageZipContents`
  - `validate_image(payload: bytes, max_bytes: int) -> ValidatedImage`
  - `read_image_zip(payload: bytes, limits: ImageZipLimits) -> ImageZipContents`
  - `SafeImageFetcher.fetch(url: str) -> ValidatedImage`
  - idempotent `ProductRepository.add_image(product_id, relative_path, mime_type, width, height, size_bytes, sha256, sort_order) -> str`

- [ ] **Step 1: Write failing image security tests**

```python
# tests/unit/test_catalog_images.py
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
    fetcher = SafeImageFetcher(httpx.Client(), max_bytes=20_000_000, timeout_seconds=15, max_redirects=3)
    with pytest.raises(ValueError, match="public HTTPS"):
        fetcher.fetch("http://127.0.0.1/product.png")


@respx.mock
def test_fetcher_revalidates_redirect_target() -> None:
    respx.get("https://93.184.216.34/product.png").mock(
        return_value=httpx.Response(302, headers={"Location": "https://127.0.0.1/private.png"})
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
```

- [ ] **Step 2: Run tests and confirm the red state**

Run: `.venv/bin/pytest tests/unit/test_catalog_images.py -q`

Expected: FAIL because `catalog_images.py` does not exist.

- [ ] **Step 3: Implement one shared image validator and ZIP reader**

```python
# src/video_director/catalog_images.py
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
    return ValidatedImage(payload, mime_type, width, height, suffix, hashlib.sha256(payload).hexdigest())


def read_image_zip(
    payload: bytes,
    limits: ImageZipLimits,
) -> ImageZipContents:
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
            if (
                not info.filename
                or "\\" in info.filename
                or path.is_absolute()
                or ".." in path.parts
            ):
                raise ValueError("unsafe ZIP path")
            mode = info.external_attr >> 16
            if stat.S_ISLNK(mode):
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
            order = int(match.group("order") or 0)
            image = validate_image(archive.read(info), limits.image_bytes)
            if info.filename in by_name:
                raise ValueError(f"ZIP 包含重复图片路径: {info.filename}")
            by_name[info.filename] = image
            mapped[sku].append((order, image))
    return ImageZipContents(
        by_sku={
            sku: [image for _, image in sorted(images, key=lambda item: item[0])]
            for sku, images in mapped.items()
        },
        by_name=by_name,
    )
```

- [ ] **Step 4: Implement safe HTTPS fetching with redirect revalidation**

Use constructor injection so tests can pass a mock client and deterministic resolver. Validate the original URL and every redirect target before requesting it:

```python
class SafeImageFetcher:
    def __init__(
        self,
        client: httpx.Client,
        max_bytes: int,
        timeout_seconds: int,
        max_redirects: int,
        resolver: Callable[[str], list[str]] | None = None,
    ) -> None:
        self.client = client
        self.max_bytes = max_bytes
        self.timeout_seconds = timeout_seconds
        self.max_redirects = max_redirects
        self.resolver = resolver or self._resolve

    @staticmethod
    def _resolve(hostname: str) -> list[str]:
        return sorted(
            {
                str(item[4][0])
                for item in socket.getaddrinfo(
                    hostname,
                    None,
                    type=socket.SOCK_STREAM,
                )
            }
        )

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
                "GET",
                request_url,
                headers={"Accept": "image/*", "Host": host_header},
                follow_redirects=False,
                timeout=self.timeout_seconds,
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
                        declared_size = int(content_length)
                    except ValueError as error:
                        raise ValueError("图片响应 Content-Length 无效") from error
                    if declared_size > self.max_bytes:
                        raise ValueError("远程图片超过大小上限")
                chunks: list[bytes] = []
                received = 0
                for chunk in response.iter_bytes():
                    received += len(chunk)
                    if received > self.max_bytes:
                        raise ValueError("远程图片超过大小上限")
                    chunks.append(chunk)
                return validate_image(b"".join(chunks), self.max_bytes)
        raise ValueError("图片地址重定向次数超过上限")
```

- [ ] **Step 5: Delegate the existing web validator and make image inserts idempotent**

Replace `web.decode_image()` with this adapter and call it with `services.settings.catalog_image_max_bytes`:

```python
def decode_image(payload: bytes, max_bytes: int) -> tuple[str, int, int, str]:
    try:
        image = validate_image(payload, max_bytes)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return image.mime_type, image.width, image.height, image.suffix
```

Make `ProductRepository.add_image()` return the existing row when the same product already owns the same SHA-256:

```python
def add_image(
    self,
    product_id: str,
    relative_path: Path,
    mime_type: str,
    width: int,
    height: int,
    size_bytes: int,
    sha256: str,
    sort_order: int,
) -> str:
    with self.db.transaction() as connection:
        existing = connection.execute(
            "SELECT id FROM product_images WHERE product_id=? AND sha256=?",
            (product_id, sha256),
        ).fetchone()
        if existing is not None:
            return str(existing["id"])
        image_id = str(uuid.uuid4())
        connection.execute(
            """INSERT INTO product_images(
               id,product_id,relative_path,sort_order,mime_type,width,height,
               size_bytes,sha256,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (
                image_id,
                product_id,
                str(relative_path),
                sort_order,
                mime_type,
                width,
                height,
                size_bytes,
                sha256,
                now(),
            ),
        )
    return image_id
```

- [ ] **Step 6: Run security and existing upload tests**

Run: `.venv/bin/pytest tests/unit/test_catalog_images.py tests/integration/test_web.py::test_product_requires_a_decodable_image -q`

Expected: all tests PASS without external network access.

Run: `.venv/bin/ruff check src/video_director/catalog_images.py src/video_director/web.py src/video_director/repos.py tests/unit/test_catalog_images.py`

Expected: exit 0.

- [ ] **Step 7: Commit the image-ingestion slice**

```bash
git add src/video_director/catalog_images.py src/video_director/web.py src/video_director/repos.py tests/unit/test_catalog_images.py tests/integration/test_web.py
git commit -m "feat: secure product image imports"
```

---

### Task 5: Import Catalog Rows with Per-Row Isolation and Persistent Reports

**Files:**
- Create: `src/video_director/catalog_import.py`
- Create: `tests/integration/test_catalog_import.py`

**Interfaces:**
- Consumes: parser, image mapping/fetcher, product repository, and `ArtifactStore` from Tasks 2–4.
- Produces:
  - `CatalogImporter.import_files(catalog_name: str, catalog_payload: bytes, image_zip_payload: bytes | None) -> CatalogImportReport`
  - report file at `data/catalog-imports/<import_id>/report.json`

- [ ] **Step 1: Write failing row-isolation and idempotency tests**

```python
# tests/integration/test_catalog_import.py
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
```

- [ ] **Step 2: Run tests and confirm missing service failures**

Run: `.venv/bin/pytest tests/integration/test_catalog_import.py -q`

Expected: FAIL because `CatalogImporter` and `services.catalog_importer` do not exist.

- [ ] **Step 3: Implement import orchestration with row-local errors**

Create the service with this complete row-isolated implementation:

```python
# src/video_director/catalog_import.py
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
    def __init__(
        self,
        products: ProductRepository,
        store: ArtifactStore,
        settings: Settings,
        image_fetcher: SafeImageFetcher,
    ) -> None:
        self.products = products
        self.store = store
        self.settings = settings
        self.image_fetcher = image_fetcher

    def import_files(
        self,
        catalog_name: str,
        catalog_payload: bytes,
        image_zip_payload: bytes | None,
    ) -> CatalogImportReport:
        import_id = str(uuid.uuid4())
        rows, issues = parse_catalog_file(
            catalog_name,
            catalog_payload,
            self.settings.catalog_document_max_bytes,
            self.settings.catalog_import_max_rows,
        )
        zip_contents = (
            read_image_zip(image_zip_payload, self._zip_limits())
            if image_zip_payload
            else ImageZipContents(by_sku={}, by_name={})
        )
        report = CatalogImportReport(
            import_id=import_id,
            issues=list(issues),
            invalid=len(issues),
            items=[
                CatalogImportItem(
                    source_row=issue.source_row,
                    sku="",
                    status="invalid",
                    message=issue.message,
                )
                for issue in issues
            ],
        )
        for row in rows:
            self._import_row(row, self._row_zip_images(row, zip_contents), report)
        relative = Path("catalog-imports") / import_id / "report.json"
        self.store.atomic_write(relative, report.model_dump_json(indent=2).encode("utf-8"))
        return report

    def _zip_limits(self) -> ImageZipLimits:
        return ImageZipLimits(
            compressed_bytes=self.settings.catalog_zip_max_bytes,
            unpacked_bytes=self.settings.catalog_unpacked_max_bytes,
            file_count=self.settings.catalog_max_files,
            image_bytes=self.settings.catalog_image_max_bytes,
        )

    def _save_image(
        self,
        product_id: str,
        image: ValidatedImage,
        sort_order: int,
    ) -> str:
        relative = (
            Path("products")
            / product_id
            / f"{image.sha256}{image.suffix}"
        )
        stored = self.store.atomic_write(relative, image.payload)
        return self.products.add_image(
            product_id,
            relative,
            image.mime_type,
            image.width,
            image.height,
            stored.size_bytes,
            stored.sha256,
            sort_order,
        )

    def _row_zip_images(
        self,
        row: CatalogRow,
        contents: ImageZipContents,
    ) -> list[ValidatedImage]:
        explicit: list[ValidatedImage] = []
        for reference in row.image_refs:
            if reference.lower().startswith("https://"):
                continue
            normalized = PurePosixPath(reference.strip().replace("\\", "/")).as_posix()
            image = contents.by_name.get(normalized)
            if image is not None:
                explicit.append(image)
        if explicit:
            return explicit
        return list(contents.by_sku.get(normalize_identifier(row.sku), []))

    def _import_row(
        self,
        row: CatalogRow,
        zip_images: list[ValidatedImage],
        report: CatalogImportReport,
    ) -> None:
        try:
            product_id, created = self.products.upsert_catalog_product(row)
        except (ValueError, sqlite3.IntegrityError) as error:
            report.invalid += 1
            report.issues.append(
                CatalogImportIssue(
                    source_row=row.source_row,
                    code="catalog_conflict",
                    message=str(error),
                )
            )
            report.items.append(
                CatalogImportItem(
                    source_row=row.source_row,
                    sku=row.sku,
                    status="invalid",
                    message=str(error),
                )
            )
            return

        images = list(zip_images)
        image_errors: list[str] = []
        for reference in row.image_refs:
            if not reference.lower().startswith("https://"):
                continue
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
            report.issues.append(
                CatalogImportIssue(
                    source_row=row.source_row,
                    code="image_error",
                    message=message,
                )
            )
        has_images = bool(self.products.image_paths(product_id))
        if not has_images:
            report.missing_images += 1
            report.items.append(
                CatalogImportItem(
                    source_row=row.source_row,
                    sku=row.sku,
                    product_id=product_id,
                    status="missing_images",
                    message="未找到可用产品图片",
                )
            )
            return

        if created:
            report.created += 1
            status = "created"
        else:
            report.updated += 1
            status = "updated"
        report.items.append(
            CatalogImportItem(
                source_row=row.source_row,
                sku=row.sku,
                product_id=product_id,
                status=status,
                message="；".join(image_errors),
            )
        )
```

The deterministic SHA-256 filename makes a re-import overwrite the same file instead of creating an orphan; the repository unique index prevents duplicate rows. Alias conflicts roll back inside `upsert_catalog_product()`, while image failures preserve valid metadata and appear in the report.

- [ ] **Step 4: Wire the importer into the testable service graph**

Add this field to `Services`, then create it in `build_services()` before the return:

```python
catalog_importer: CatalogImporter
```

```python
image_fetcher = SafeImageFetcher(
    httpx.Client(
        follow_redirects=False,
        trust_env=False,
        limits=httpx.Limits(max_keepalive_connections=0),
    ),
    max_bytes=settings.catalog_image_max_bytes,
    timeout_seconds=settings.catalog_image_timeout_seconds,
    max_redirects=settings.catalog_image_max_redirects,
)
catalog_importer = CatalogImporter(products, store, settings, image_fetcher)
worker = Worker(runs, handlers.mapping(), store, settings.worker_lease_seconds)
return Services(
    settings=settings,
    db=db,
    store=store,
    products=products,
    runs=runs,
    artifacts=artifacts,
    attempts=attempts,
    product_service=ProductService(products, openai),
    worker=worker,
    catalog_importer=catalog_importer,
)
```

Import `httpx`, `CatalogImporter`, and `SafeImageFetcher` at module scope. Unit tests use `respx` for HTTPS; the integration catalog tests supply only ZIP images, so no live network request occurs.

- [ ] **Step 5: Run import integration and regression tests**

Run: `.venv/bin/pytest tests/integration/test_catalog_import.py tests/integration/test_web.py tests/integration/test_workflow.py -q`

Expected: all tests PASS; no live network or model calls occur.

- [ ] **Step 6: Commit the import-service slice**

```bash
git add src/video_director/catalog_import.py src/video_director/web.py tests/integration/test_catalog_import.py
git commit -m "feat: import SKU product catalogs"
```

---

### Task 6: Add Product Import Routes and SKU-Aware Catalog UI

**Files:**
- Create: `src/video_director/templates/product_import.html`
- Modify: `src/video_director/web.py:156-246`
- Modify: `src/video_director/templates/products.html:34-149`
- Modify: `src/video_director/static/app.css`
- Modify: `src/video_director/static/app.js`
- Modify: `tests/integration/test_web.py`

**Interfaces:**
- Consumes: `CatalogImporter`, `build_catalog_template()`, and SKU-capable repository methods.
- Produces:
  - `GET /products/import`
  - `GET /products/import/template.xlsx`
  - `POST /products/import`
  - manual `POST /products` fields for SKU/family/model/color.

- [ ] **Step 1: Write failing route and UI tests**

```python
def test_catalog_import_page_and_template(app_services) -> None:
    client = TestClient(create_app(app_services))
    page = client.get("/products/import")
    template = client.get("/products/import/template.xlsx")
    assert page.status_code == 200
    assert "批量导入产品" in page.text
    assert 'accept=".xlsx,.csv"' in page.text
    assert 'accept=".zip"' in page.text
    assert template.status_code == 200
    assert template.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )


def test_manual_product_requires_sku(app_services, png_bytes) -> None:
    client = TestClient(create_app(app_services))
    response = client.post(
        "/products",
        data={"name": "Pink Dryer", "family_name": "Portable Dryer", "sku": ""},
        files=[("images", ("product.png", png_bytes, "image/png"))],
    )
    assert response.status_code == 422


def test_catalog_post_renders_import_summary(app_services) -> None:
    client = TestClient(create_app(app_services))
    response = client.post(
        "/products/import",
        files={"catalog_file": ("catalog.csv", one_row_catalog("HD-PINK-01"), "text/csv")},
    )
    assert response.status_code == 200
    assert "新增 1" in response.text
    assert "HD-PINK-01" in response.text
```

- [ ] **Step 2: Run route tests and confirm the red state**

Run: `.venv/bin/pytest tests/integration/test_web.py -q`

Expected: new route tests FAIL with 404 or missing form fields; existing tests remain visible in the same output.

- [ ] **Step 3: Add import and template routes**

```python
@router.get("/products/import", response_class=HTMLResponse)
def product_import_page(request: Request) -> HTMLResponse:
    services: Services = request.app.state.services
    return templates.TemplateResponse(
        request,
        "product_import.html",
        {"report": None, "limits": services.settings},
    )


@router.get("/products/import/template.xlsx")
def product_import_template() -> Response:
    return Response(
        build_catalog_template(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="product-catalog-template.xlsx"'},
    )


@router.post("/products/import", response_class=HTMLResponse)
async def import_products(
    request: Request,
    catalog_file: Annotated[UploadFile, File()],
    image_zip: Annotated[UploadFile | None, File()] = None,
) -> HTMLResponse:
    catalog_payload = await catalog_file.read()
    zip_payload = await image_zip.read() if image_zip and image_zip.filename else None
    try:
        report = request.app.state.services.catalog_importer.import_files(
            catalog_file.filename or "catalog.csv", catalog_payload, zip_payload
        )
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return templates.TemplateResponse(
        request,
        "product_import.html",
        {"report": report, "limits": request.app.state.services.settings},
    )
```

- [ ] **Step 4: Make manual product creation SKU-aware**

Replace the current handler signature and pre-insert section; retain the existing image-storage loop after `product_id` is created:

```python
@router.post("/products")
async def create_product(
    request: Request,
    name: Annotated[str, Form()],
    sku: Annotated[str, Form()],
    family_name: Annotated[str, Form()],
    brand: Annotated[str, Form()] = "",
    model_number: Annotated[str, Form()] = "",
    color: Annotated[str, Form()] = "",
    user_notes: Annotated[str, Form()] = "",
    images: Annotated[list[UploadFile], File()] = [],
) -> RedirectResponse:
    services: Services = request.app.state.services
    if not name.strip() or not sku.strip() or not family_name.strip() or not images:
        raise HTTPException(422, "产品名称、SKU、系列和图片必填")
    decoded: list[tuple[bytes, str, int, int, str]] = []
    for upload in images:
        payload = await upload.read()
        decoded.append(
            (
                payload,
                *decode_image(payload, services.settings.catalog_image_max_bytes),
            )
        )
    try:
        product_id = services.products.create(
            name.strip(),
            user_notes,
            sku=sku.strip(),
            family_name=family_name.strip(),
            brand=brand.strip(),
            model_number=model_number.strip(),
            color=color.strip(),
        )
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
```

Add these inputs before the existing notes and upload controls in `products.html`, and add an import entry point to the panel heading:

```html
<a class="button button-secondary" href="/products/import">批量导入产品</a>
<label class="field">
  <span>SKU <em>*</em></span>
  <input name="sku" placeholder="例如：HD-PINK-01" required>
</label>
<label class="field">
  <span>系列 <em>*</em></span>
  <input name="family_name" placeholder="例如：便携吹风机" required>
</label>
<label class="field">
  <span>品牌</span>
  <input name="brand" placeholder="例如：ORIGO">
</label>
<label class="field">
  <span>型号</span>
  <input name="model_number" placeholder="例如：HD01">
</label>
<label class="field">
  <span>颜色</span>
  <input name="color" placeholder="例如：粉色">
</label>
```

- [ ] **Step 5: Build the import result page and product-card metadata**

Create the result page with the exact form, limit copy, summary, and per-row table:

```html
{% extends "base.html" %}
{% block title %}批量导入产品 · AI Video Studio{% endblock %}
{% block content %}
<header class="page-heading">
  <div><span class="eyebrow">PRODUCT IMPORT</span><h1>批量导入产品</h1></div>
  <a class="button button-secondary" href="/products/import/template.xlsx">下载 XLSX 模板</a>
</header>
<section class="panel">
  <form class="import-grid" method="post" action="/products/import" enctype="multipart/form-data">
    <label class="upload-zone">
      <input type="file" name="catalog_file" accept=".xlsx,.csv" required
             data-file-caption="catalog-caption" data-empty-caption="请选择目录文件">
      <strong>产品目录（必填）</strong>
      <small id="catalog-caption">请选择目录文件</small>
    </label>
    <label class="upload-zone">
      <input type="file" name="image_zip" accept=".zip"
             data-file-caption="zip-caption" data-empty-caption="未选择图片 ZIP">
      <strong>产品图片 ZIP（可选）</strong>
      <small id="zip-caption">未选择图片 ZIP</small>
    </label>
    <div class="field-wide import-help">
      图片命名：&lt;SKU&gt;__&lt;order&gt;.png；目录最大
      {{ limits.catalog_document_max_bytes // 1024 // 1024 }} MB，ZIP 最大
      {{ limits.catalog_zip_max_bytes // 1024 // 1024 }} MB。文件只保存在本机。
    </div>
    <div class="form-actions field-wide">
      <a class="button button-ghost" href="/products">返回产品库</a>
      <button class="button button-primary" type="submit">开始导入</button>
    </div>
  </form>
</section>
{% if report %}
<section class="import-summary" aria-label="导入结果">
  <article><strong>{{ report.created }}</strong><span>新增</span></article>
  <article><strong>{{ report.updated }}</strong><span>更新</span></article>
  <article><strong>{{ report.missing_images }}</strong><span>缺少图片</span></article>
  <article><strong>{{ report.invalid }}</strong><span>无效</span></article>
</section>
<section class="panel table-scroll">
  <table class="import-table">
    <thead><tr><th>源行</th><th>SKU</th><th>状态</th><th>说明</th><th>产品</th></tr></thead>
    <tbody>
    {% for item in report.items %}
      <tr class="{% if item.status == 'invalid' %}row-error{% endif %}">
        <td>{{ item.source_row }}</td><td>{{ item.sku or '—' }}</td>
        <td>{{ item.status }}</td><td>{{ item.message or '—' }}</td>
        <td>{% if item.product_id %}<a href="/products#product-{{ item.product_id }}">查看</a>{% else %}—{% endif %}</td>
      </tr>
    {% endfor %}
    </tbody>
  </table>
</section>
{% endif %}
{% endblock %}
```

Give each product card `id="product-{{ product.id }}"` and replace the unconditional thumbnail with this branch:

```html
{% if product.image_count %}
<img src="/products/{{ product.id }}/thumbnail" alt="{{ product.name }} 产品图" loading="lazy">
{% else %}
<span class="mini-empty">缺少图片，请用相同 SKU 重新导入图片 ZIP</span>
{% endif %}
```

Add this metadata block below the title. Legacy products keep their current controls and show “待补 SKU”:

```html
<div class="product-catalog-meta">
  <span class="sku-chip">{{ product.sku or '待补 SKU' }}</span>
  <span>{{ product.family_name or product.name }}</span>
  {% if product.model_number %}<span>型号 {{ product.model_number }}</span>{% endif %}
  {% if product.color %}<span>{{ product.color }}</span>{% endif %}
</div>
```

- [ ] **Step 6: Add only the CSS/JS needed for the import page**

Append these styles:

```css
.import-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 1rem; padding: 1.25rem; }
.import-grid .upload-zone input[type="file"] { position: absolute; inset: 0; width: 100%; height: 100%; opacity: 0; cursor: pointer; }
.import-help { color: var(--muted); font-size: .75rem; line-height: 1.7; }
.import-summary { display: grid; grid-template-columns: repeat(4, 1fr); gap: 1rem; margin: 1rem 0; }
.import-summary article { padding: 1rem; border: 1px solid var(--border); border-radius: 12px; background: var(--surface); }
.import-summary strong, .import-summary span { display: block; }
.import-summary strong { font-size: 1.4rem; }
.import-summary span { margin-top: .3rem; color: var(--muted); font-size: .72rem; }
.import-table { width: 100%; border-collapse: collapse; }
.import-table th, .import-table td { padding: .75rem; border-bottom: 1px solid var(--border); text-align: left; font-size: .72rem; }
.import-table th { color: var(--subtle); background: var(--surface-soft); }
.import-table .row-error { background: rgba(240, 68, 56, .07); }
.product-catalog-meta { display: flex; gap: .4rem; flex-wrap: wrap; margin: .65rem 0; color: var(--muted); font-size: .68rem; }
.sku-chip { padding: .22rem .45rem; border-radius: 999px; color: #d6d3ff; background: rgba(99, 91, 255, .18); font: 700 .65rem/1 monospace; }
@media (max-width: 760px) { .import-grid { grid-template-columns: 1fr; } .import-summary { grid-template-columns: 1fr 1fr; } }
```

Append this filename-only enhancement; server-side code remains authoritative:

```javascript
document.querySelectorAll("[data-file-caption]").forEach((input) => {
  input.addEventListener("change", () => {
    const caption = document.getElementById(input.dataset.fileCaption);
    if (!caption) return;
    caption.textContent = input.files.length
      ? input.files[0].name
      : input.dataset.emptyCaption;
  });
});
```

- [ ] **Step 7: Run web and accessibility-facing regression tests**

Run: `.venv/bin/pytest tests/integration/test_web.py tests/integration/test_catalog_import.py -q`

Expected: all tests PASS, existing cost copy remains unchanged, and current product/run pages still render.

Run: `.venv/bin/ruff check src tests`

Expected: exit 0.

- [ ] **Step 8: Commit the web slice**

```bash
git add src/video_director/web.py src/video_director/templates/product_import.html src/video_director/templates/products.html src/video_director/static/app.css src/video_director/static/app.js tests/integration/test_web.py
git commit -m "feat: add product catalog import UI"
```

---

### Task 7: Document, Verify, and Freeze the Phase-1 Contracts

**Files:**
- Modify: `.gitignore`
- Modify: `README.md`
- Modify: `tests/unit/test_foundation.py`

**Interfaces:**
- Consumes: every Task 1–6 interface.
- Produces: documented Phase-1 operator workflow and a green baseline for the matching/review implementation plan.

- [ ] **Step 1: Add the final contract assertions**

Add assertions that a confirmed product snapshot includes SKU identity and that legacy products still migrate without SKU:

```python
def test_confirmed_catalog_product_snapshot_locks_variant_identity(app_services, png_bytes) -> None:
    product_id = app_services.create_confirmed_product("Pink Dryer", [png_bytes])
    snapshot = app_services.products.snapshot(product_id)
    assert snapshot["sku"].startswith("TEST-")
    assert snapshot["family_id"]
    assert "variant_attributes" in snapshot
    assert snapshot["family"]["name"] == "Pink Dryer"
    assert "shared_selling_points" in snapshot["family"]
```

- [ ] **Step 2: Update Git exclusions and operator documentation**

Append only these generated/local patterns to `.gitignore`; do not add broad `*.xlsx`, `*.csv`, or `*.zip` rules that would hide test fixtures:

```gitignore
.superpowers/
data/catalog-imports/
catalog-import-*.xlsx
catalog-import-*.csv
catalog-images-*.zip
```

Add this operator section to `README.md`:

```markdown
## 批量导入产品目录

在“产品库 → 批量导入产品”下载 XLSX 模板，或上传同表头的 UTF-8 CSV。表头顺序固定为：

`SKU | 产品名称 | 系列 | 品牌 | 型号 | 颜色 | 规格JSON | 系列共用卖点 | 系列禁用声明 | 别名 | 图片 | 产品备注`

- SKU、产品名称和系列必填；同一标准化 SKU 会更新原产品，不会新建副本。
- 多个别名或图片引用用 `|` 分隔；别名和 SKU 共用唯一标识空间。
- ZIP 图片使用 `<SKU>.<ext>` 或 `<SKU>__<order>.<ext>`，支持 PNG、JPEG、WebP。
- 图片 URL 只接受可公开访问的 HTTPS 地址；内网、回环、链路本地、元数据地址和超限重定向会被拒绝。
- 目录最大 20 MB、2000 行；ZIP 最大 500 MB、解压后最大 1 GB/2000 文件；单图最大 20 MB。
- 旧产品不会被伪造 SKU，页面显示“待补 SKU”，仍可继续使用原有单条视频流程。
- 导入只建立产品资料。制作视频前仍需完成 AI 产品分析并人工确认；缺少图片的 SKU 请使用相同 SKU 重新导入。
```

- [ ] **Step 3: Run the complete offline verification suite**

Run: `.venv/bin/ruff check src tests`

Expected: exit 0 with no diagnostics.

Run: `.venv/bin/pytest -q`

Expected: all offline tests PASS; the paid smoke test remains skipped unless its explicit confirmation variables are present.

Run: `.venv/bin/video-director doctor`

Expected: database migration succeeds, safe configuration summary prints, and no secret value appears.

- [ ] **Step 4: Inspect the final Git scope**

Run: `git status --short && git diff --check`

Expected: only Phase-1 source, tests, dependency metadata, documentation, and intended config examples are modified; `.env`, `data/`, `.superpowers/`, user images, videos, databases, and ZIP uploads are absent.

- [ ] **Step 5: Commit the verified Phase-1 deliverable**

```bash
git add .gitignore README.md tests/unit/test_foundation.py
git commit -m "docs: document SKU catalog imports"
```

---

## Phase Boundary and Next Plans

This plan ends with a working product catalog that supports product families, concrete SKU variants, aliases, standard CSV/XLSX metadata, local ZIP images, HTTPS images, manual upload, migration, and import reports. It deliberately does not add Qdrant or create batch video runs.

After this plan passes its complete verification suite, create and review these dependent implementation plans in order:

1. `docs/superpowers/plans/2026-07-19-batch-video-matching-review.md` — free-form Word/Excel brief parsing, Qdrant indexing/recall, deterministic rules, LLM evidence review, confidence tiers, and manual matching UI.
2. `docs/superpowers/plans/2026-07-19-batch-video-orchestration.md` — selected/all launch, estimated batch budget, global and per-batch concurrency, run linking, pause/resume, CSV results, timeout recovery, and fault-injection tests.
