# Product Folder Import Implementation Plan
> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 直接升级现有“批量导入产品”页面，以产品文件夹或 ZIP 为主流程，在免费预览表格中统一修正名称、SKU、主图和尺寸后按行导入，保留原 Excel/CSV + ZIP 为折叠备用流程。

**Architecture:** 新增无模型调用的文件夹预览解析器和服务端临时导入会话。预览阶段仅保存受限临时图片和行元数据；确认阶段重新校验客户端编辑并逐行以可恢复单元写入产品库。可选 GPT 产品分析在产品落库后独立排队，默认关闭。

**Tech Stack:** Python 3.12、FastAPI multipart、SQLite、Pydantic、Pillow、Jinja2、pytest、原生 JavaScript/CSS。

## Global Constraints

- 继续使用 `/products/import`，不创建“高级表格导入”路由、导航或第二套入口。
- 每个一级子文件夹对应一个产品；更深层图片仍归属该一级文件夹。
- 文件夹名按第一个 ` - ` 解析为 `SKU - 产品名称`；无分隔符时 SKU 为空、名称为文件夹名。
- 仅接受 PNG/JPEG/WebP；忽略 `.DS_Store`；其他文件形成行级警告。
- 预览不得写入 products，不得调用 GPT 或任何付费 provider。
- 尺寸不由 AI 猜测；长度、宽度、高度必须为正有限数，单位仅 `cm`/`mm`。
- 复用现有 ZIP/图片大小与数量限制，并防路径穿越、符号链接和压缩炸弹。
- 临时会话 ID 必须不可猜；不得把二进制放在 URL、cookie 或隐藏字段。

---

## Task 1: Parse product-folder ZIPs safely into preview rows

**Files:**
- Create: `src/video_director/importers/product_folders.py`
- Modify: `src/video_director/catalog.py`
- Test: `tests/unit/test_product_folders.py`

- [ ] **Step 1: Write failing parser tests**

```python
def test_first_level_folder_is_product_and_nested_images_belong_to_it():
    preview = parse_product_folder_zip(
        make_zip({
            "HD-01 - 粉色吹风机/front.png": png_bytes(),
            "HD-01 - 粉色吹风机/angles/side.webp": webp_bytes(),
            "无SKU产品/main.jpg": jpeg_bytes(),
        }), limits,
    )
    assert [(row.sku, row.name, len(row.images)) for row in preview.rows] == [
        ("HD-01", "粉色吹风机", 2), ("", "无SKU产品", 1)
    ]
```

Also test stable filename sorting, first image as main, `.DS_Store` ignored, unsupported files warned, no-root-image rows rejected, path traversal, absolute paths, symlinks, duplicate normalized paths, oversized images/ZIP/unpacked payload, and invalid image bytes.

- [ ] **Step 2: Run RED tests**

Run: `pytest tests/unit/test_product_folders.py -q`

Expected: FAIL because the parser does not exist.

- [ ] **Step 3: Implement typed preview models and parser**

Define immutable preview data carrying `row_id`, folder path, parsed SKU/name, ordered `ValidatedImage` entries, `main_image_sha256`, warnings, and errors. Reuse `ImageZipLimits` and existing image decoding rules from `catalog_images.py`; do not duplicate looser safety checks.

Expose:

```python
def parse_product_folder_zip(payload: bytes, limits: ImageZipLimits) -> ProductFolderPreview: ...
```

Sort rows and images by normalized POSIX path using case-folded stable ordering. Treat images directly at archive root as a global warning and do not assign them to a product.

- [ ] **Step 4: Run GREEN tests and commit**

Run: `pytest tests/unit/test_product_folders.py tests/unit/test_catalog_images.py -q`

```bash
git add src/video_director/importers/product_folders.py src/video_director/catalog.py tests/unit/test_product_folders.py
git commit -m "feat: parse product folder imports safely"
```

## Task 2: Add opaque server-side preview sessions

**Files:**
- Create: `src/video_director/product_folder_import.py`
- Modify: `src/video_director/config.py`
- Modify: `src/video_director/web.py`
- Test: `tests/integration/test_product_folder_import.py`
- Test: `tests/integration/test_web.py`

- [ ] **Step 1: Write failing session tests**

```python
def test_preview_creates_no_products_and_calls_no_provider(local_system, monkeypatch):
    before = len(local_system.services.products.list_all())
    session = local_system.services.product_folder_importer.preview(zip_payload())
    assert len(local_system.services.products.list_all()) == before
    assert session.id and len(session.id) >= 32
```

Test unknown/expired session rejection, expiry cleanup, ownership only through the unguessable ID, and that rendered forms contain row metadata but no image binary.

- [ ] **Step 2: Run RED tests**

Run: `pytest tests/integration/test_product_folder_import.py tests/integration/test_web.py -q`

Expected: FAIL because importer/session routes are absent.

- [ ] **Step 3: Implement temporary session storage**

Store sessions under the existing artifact root at `catalog-import-previews/{random_token}/`. Generate `random_token = secrets.token_urlsafe(32)`. Persist validated images and `manifest.json` atomically. Add a bounded TTL setting and delete expired directories only under this exact prefix after validating the resolved target path.

Expose:

```python
class ProductFolderImporter:
    def preview(self, payload: bytes) -> ProductFolderImportSession: ...
    def get_preview(self, session_id: str) -> ProductFolderImportSession: ...
    def cleanup_expired(self) -> int: ...
```

- [ ] **Step 4: Add preview endpoints**

Keep GET `/products/import`. Add POST `/products/import/folder-preview` for a ZIP upload and GET `/products/import/previews/{session_id}/images/{sha256}` for validated temporary thumbnails. The browser directory picker posts files to the same preview endpoint using normalized relative paths; server rebuilds an equivalent in-memory ZIP or passes a typed file list to the same parser rules.

- [ ] **Step 5: Run GREEN tests and commit**

Run: `pytest tests/integration/test_product_folder_import.py tests/integration/test_web.py -q`

```bash
git add src/video_director/product_folder_import.py src/video_director/config.py src/video_director/web.py tests/integration/test_product_folder_import.py tests/integration/test_web.py
git commit -m "feat: add server-side product import previews"
```

## Task 3: Validate edited rows and commit partial successes safely

**Files:**
- Modify: `src/video_director/product_folder_import.py`
- Modify: `src/video_director/repos.py`
- Modify: `src/video_director/web.py`
- Test: `tests/integration/test_product_folder_import.py`

- [ ] **Step 1: Write failing validation and partial-success tests**

```python
def test_confirm_imports_valid_rows_and_keeps_invalid_rows_for_correction(local_system):
    session = preview_three_rows(local_system)
    result = local_system.services.product_folder_importer.confirm(
        session.id,
        edits=[valid_row("a"), duplicate_sku_row("b"), valid_row("c")],
    )
    assert [item.status for item in result.items] == ["created", "invalid", "created"]
    assert result.session_id == session.id
```

Also test required name, optional but unique SKU within request and active database, positive finite dimensions, `cm/mm`, valid main-image membership, removed rows ignored, and one filesystem/DB failure not rolling back successful rows.

- [ ] **Step 2: Run RED tests**

Run: `pytest tests/integration/test_product_folder_import.py -q`

Expected: FAIL because confirm is absent.

- [ ] **Step 3: Implement authoritative server validation**

Define a Pydantic edit model containing `row_id`, `name`, `sku`, optional complete dimensions, `main_image_sha256`, and `removed`. Reject partial dimensions. Normalize SKU with the existing `normalize_identifier()` and check duplicates before writes.

- [ ] **Step 4: Implement recoverable per-row writes**

For each valid row: create a draft product, copy its chosen main image first then remaining images in stable order, and record result. Use a row-local database transaction and a row-local staging directory. On failure, delete only that row’s staged files and remove/rollback its draft record; never touch another row. Do not use the current catalog upsert behavior for blank SKU rows—create new drafts explicitly.

- [ ] **Step 5: Preserve invalid rows for correction**

POST `/products/import/folder-confirm` returns the same preview page with per-row errors and already-entered values. Delete a temporary row only after successful import or explicit removal; delete the session when no unresolved rows remain.

- [ ] **Step 6: Run GREEN tests and commit**

Run: `pytest tests/integration/test_product_folder_import.py tests/integration/test_catalog_import.py -q`

```bash
git add src/video_director/product_folder_import.py src/video_director/repos.py src/video_director/web.py tests/integration/test_product_folder_import.py
git commit -m "feat: import corrected product folder rows"
```

## Task 4: Replace the existing import page with folder-first preview UX

**Files:**
- Modify: `src/video_director/templates/product_import.html`
- Modify: `src/video_director/static/app.css`
- Modify: `src/video_director/static/app.js`
- Modify: `src/video_director/web.py`
- Test: `tests/integration/test_web.py`

- [ ] **Step 1: Write failing page assertions**

Assert the existing page contains folder chooser, ZIP chooser, preview action, stats, editable rows, main-image control, bulk unit/same-size/clear/remove actions, and a collapsed “使用表格导入” containing the existing Excel/CSV + ZIP fields and template links. Assert there is no new top-level import nav or advanced route.

- [ ] **Step 2: Run RED tests**

Run: `pytest tests/integration/test_web.py -q`

Expected: FAIL because the old page is table-first.

- [ ] **Step 3: Implement the folder-first page**

Use `<input type="file" webkitdirectory multiple>` for local folders and a separate `.zip` input. Render summary counts for valid/problem rows, total images, and optional analysis estimate. The editable table exposes thumbnail/main image, name, SKU, image count, L/W/H/unit, and row status/reason.

- [ ] **Step 4: Add bulk operations without bypassing server validation**

JavaScript may fill unit/dimensions, clear dimensions, or mark rows removed, but confirm submits every row to the authoritative server validator. Keep stable `row_id` keys; never trust array position.

- [ ] **Step 5: Preserve the old importer in place**

Keep POST `/products/import` and both template downloads unchanged. Move their form beneath a collapsed `<details>` labeled “使用表格导入”; do not rename or delete compatibility routes.

- [ ] **Step 6: Verify responsive layout**

At 390px, show each row as a readable card or horizontally scrollable table with sticky product identity, full-width action buttons, and no clipped inputs. Reuse the project’s current white cards, fine borders, radius, muted labels, and purple primary action.

- [ ] **Step 7: Run GREEN tests and commit**

Run: `pytest tests/integration/test_web.py tests/integration/test_catalog_import.py -q`

```bash
git add src/video_director/templates/product_import.html src/video_director/static/app.css src/video_director/static/app.js src/video_director/web.py tests/integration/test_web.py
git commit -m "feat: make product import folder first"
```

## Task 5: Add opt-in post-import GPT product analysis

**Files:**
- Modify: `src/video_director/product_folder_import.py`
- Modify: `src/video_director/web.py`
- Modify: `src/video_director/templates/product_import.html`
- Test: `tests/integration/test_product_folder_import.py`

- [ ] **Step 1: Write failing opt-in tests**

Test default unchecked creates draft products and no analysis jobs. Test checked queues analysis only for successfully imported products, displays the configured estimate before confirmation, and reports queue failures without deleting drafts.

- [ ] **Step 2: Run RED tests**

Run: `pytest tests/integration/test_product_folder_import.py -q`

Expected: FAIL because confirmation has no analysis option.

- [ ] **Step 3: Queue analysis independently**

After all row imports finish, enqueue product-analysis work only when `analyze_after_import=true`. Catch queue errors per product and append them to the import report. Never call GPT synchronously inside preview or confirmation.

- [ ] **Step 4: Complete verification**

Run: `pytest -q`

Expected: all tests pass with only the already-known Starlette warning.

Run: `rg -n "TODO|FIXME|placeholder|pass #|NotImplemented" src/video_director tests`

Expected: no newly introduced placeholder implementation.

Use the local browser against `127.0.0.1:8765` to verify folder upload, ZIP upload, preview editing, partial error correction, collapsed table import, and 390px layout. Use fake fixtures only; do not trigger paid analysis.

- [ ] **Step 5: Commit**

```bash
git add src/video_director/product_folder_import.py src/video_director/web.py src/video_director/templates/product_import.html tests/integration/test_product_folder_import.py
git commit -m "feat: optionally queue analysis after folder import"
```

## Final Spec-Coverage Review

- [ ] Confirm the original `/products/import` is upgraded in place and old Excel/CSV + ZIP remains available only as the collapsed fallback.
- [ ] Confirm first-level folder grouping, filename parsing, image ordering, warnings, and safety limits.
- [ ] Confirm preview is free, creates no product, performs no provider call, and keeps binary data server-side.
- [ ] Confirm editable dimensions are never AI-guessed and all validation is repeated server-side.
- [ ] Confirm partial successes survive row failures and failed rows remain correctable.
- [ ] Confirm optional analysis defaults off and its failures never remove imported drafts.
