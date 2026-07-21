# Product Asset Lifecycle Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add mandatory product dimensions, safe whole-set image replacement, and archive-or-delete product removal without changing historical task inputs.

**Architecture:** SQLite remains the source of truth. `ProductRepository` owns dimension validation, image-record replacement, reference-aware removal, and active/archived filtering; the web layer validates uploads and presents POST-only controls. Confirmed product snapshots carry dimensions through the existing workflow, while historical run files and snapshots remain immutable.

**Tech Stack:** Python 3.12, FastAPI, Pydantic 2, SQLite, Jinja2, Pillow, Qdrant client, pytest.

## Global Constraints

- Product dimensions are three positive finite numbers plus a unit restricted to `mm` or `cm`; the UI defaults to `cm`.
- Missing dimensions block AI analysis, confirmation, and creation of new video tasks in both UI and backend.
- Changing dimensions or replacing images clears prior analysis and confirmation and marks the vector index pending.
- User-entered dimensions are authoritative; AI output must preserve the exact values and unit.
- Existing runs retain their stored snapshot and copied `data/runs/<run_id>/inputs/` files.
- Referenced products are archived; only products with no `runs` or `batch_items` references are physically deleted.
- No operation deletes historical runs, batches, artifacts, or provider tasks.

---

### Task 1: Persist and validate product dimensions and archive state

**Files:**
- Modify: `src/video_director/db.py`
- Modify: `src/video_director/catalog.py`
- Modify: `src/video_director/repos.py`
- Test: `tests/unit/test_catalog_schema.py`
- Test: `tests/unit/test_foundation.py`

**Interfaces:**
- Produces: `ProductDimensions(length: float, width: float, height: float, unit: Literal["mm", "cm"])`.
- Produces: `ProductRepository.set_dimensions(product_id: str, dimensions: ProductDimensions) -> None`.
- Produces: `ProductRepository.has_dimensions(product_id: str) -> bool`.

- [ ] **Step 1: Write failing schema and repository tests**

```python
def test_setting_dimensions_resets_analysis(database):
    products = ProductRepository(database)
    product_id = products.create("Cup", "", sku="CUP-1", family_name="Cup")
    products.set_dimensions(product_id, ProductDimensions(length=25, width=8, height=10, unit="cm"))
    product = products.get(product_id)
    assert (product["dimension_length"], product["dimension_width"], product["dimension_height"], product["dimension_unit"]) == (25, 8, 10, "cm")
    assert product["analysis_status"] == "draft"
    assert product["analysis_json"] is None

@pytest.mark.parametrize("value", [0, -1, float("inf"), float("nan")])
def test_dimensions_require_positive_finite_values(value):
    with pytest.raises(ValidationError):
        ProductDimensions(length=value, width=8, height=10, unit="cm")
```

- [ ] **Step 2: Run tests and verify RED**

Run: `.venv/bin/pytest tests/unit/test_catalog_schema.py tests/unit/test_foundation.py -q`

Expected: collection/import failure because `ProductDimensions` and dimension columns do not exist.

- [ ] **Step 3: Add model, migration, and repository methods**

```python
class ProductDimensions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    length: float = Field(gt=0, allow_inf_nan=False)
    width: float = Field(gt=0, allow_inf_nan=False)
    height: float = Field(gt=0, allow_inf_nan=False)
    unit: Literal["mm", "cm"]
```

Add these migrations in `Database._migrate_product_catalog`:

```python
"dimension_length": "REAL",
"dimension_width": "REAL",
"dimension_height": "REAL",
"dimension_unit": "TEXT",
"archived_at": "TEXT",
```

Add to `ProductRepository`:

```python
def set_dimensions(self, product_id: str, dimensions: ProductDimensions) -> None:
    with self.db.transaction() as connection:
        changed = connection.execute(
            """UPDATE products SET dimension_length=?,dimension_width=?,dimension_height=?,
               dimension_unit=?,analysis_json=NULL,analysis_status='draft',confirmed_at=NULL,
               index_status='pending',updated_at=? WHERE id=?""",
            (dimensions.length, dimensions.width, dimensions.height, dimensions.unit, now(), product_id),
        ).rowcount
    if changed != 1:
        raise ValueError("product not found")

def has_dimensions(self, product_id: str) -> bool:
    product = self.get(product_id)
    return all(product[key] is not None for key in (
        "dimension_length", "dimension_width", "dimension_height", "dimension_unit"
    ))
```

- [ ] **Step 4: Run tests and verify GREEN**

Run: `.venv/bin/pytest tests/unit/test_catalog_schema.py tests/unit/test_foundation.py -q`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/video_director/db.py src/video_director/catalog.py src/video_director/repos.py tests/unit/test_catalog_schema.py tests/unit/test_foundation.py
git commit -m "feat: persist product dimensions and archive state"
```

### Task 2: Carry authoritative dimensions through analysis and generation

**Files:**
- Modify: `src/video_director/models.py`
- Modify: `src/video_director/services.py`
- Modify: `src/video_director/repos.py`
- Modify: `src/video_director/workflow.py`
- Modify: `src/video_director/compiler.py`
- Test: `tests/unit/test_foundation.py`
- Test: `tests/unit/test_compiler.py`
- Test: `tests/integration/test_workflow.py`
- Test: `tests/conftest.py`

**Interfaces:**
- Consumes: `ProductDimensions` and product dimension columns from Task 1.
- Produces: `ProductAnalysis.dimensions: ProductDimensions` and `ProductAnalysis.scale_constraints: list[str]`.

- [ ] **Step 1: Write failing analysis and prompt-flow tests**

```python
def test_product_analysis_receives_authoritative_dimensions(local_system):
    product_id = local_system.create_product_with_dimensions(25, 8, 10, "cm")
    local_system.services.product_service.analyze(product_id, local_system.services.products.image_paths(product_id))
    _, _, text, _ = local_system.openai.structured_calls[-1]
    assert "25 × 8 × 10 cm" in text

def test_video_prompt_contains_dimensions():
    prompt = compile_seedance_prompt(storyboard(), product_analysis(), "")
    assert "产品尺寸：25×8×10cm" in prompt
```

- [ ] **Step 2: Run tests and verify RED**

Run: `.venv/bin/pytest tests/unit/test_foundation.py tests/unit/test_compiler.py tests/integration/test_workflow.py -q`

Expected: FAIL because analysis schema and prompts do not contain dimensions.

- [ ] **Step 3: Add dimensions to analysis, snapshots, and prompts**

```python
class ProductAnalysis(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dimensions: ProductDimensions
    scale_constraints: list[str] = Field(min_length=1)
    # retain every existing field unchanged
```

In `ProductService.analyze`, reject missing dimensions, append `Product dimensions (authoritative; return unchanged): {length} × {width} × {height} {unit}` to the model input, and reject a returned `result.dimensions` unequal to the stored `ProductDimensions` before saving.

In `ProductRepository.snapshot_in_transaction`, add:

```python
"dimensions": {
    "length": product["dimension_length"], "width": product["dimension_width"],
    "height": product["dimension_height"], "unit": product["dimension_unit"],
},
```

In `StageHandlers.generate_creative_plan`, include `产品尺寸（权威事实）` in input text. In `compile_board_prompt` add `【产品尺寸与比例】...`; in `_render_seedance_prompt` add `产品尺寸：...` before the shot lines. Add a compact dimension rule to `STORYBOARD_INSTRUCTIONS` via the creative plan JSON and product facts already passed by `workflow.generate_storyboard`.

- [ ] **Step 4: Update all test factories with exact dimensions**

```python
dimensions=ProductDimensions(length=25, width=8, height=10, unit="cm"),
scale_constraints=["人物手持时保持约25厘米长度的真实比例"],
```

- [ ] **Step 5: Run tests and verify GREEN**

Run: `.venv/bin/pytest tests/unit/test_foundation.py tests/unit/test_compiler.py tests/integration/test_workflow.py -q`

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add src/video_director/models.py src/video_director/services.py src/video_director/repos.py src/video_director/workflow.py src/video_director/compiler.py tests/unit/test_foundation.py tests/unit/test_compiler.py tests/integration/test_workflow.py tests/conftest.py
git commit -m "feat: carry product dimensions through generation"
```

### Task 3: Add dimensions to manual creation and catalog imports

**Files:**
- Modify: `src/video_director/catalog.py`
- Modify: `src/video_director/importers/catalog_files.py`
- Modify: `src/video_director/repos.py`
- Modify: `src/video_director/templates/products.html`
- Modify: `src/video_director/templates/product_import.html`
- Modify: `src/video_director/web.py`
- Test: `tests/unit/test_catalog_files.py`
- Test: `tests/integration/test_catalog_import.py`
- Test: `tests/integration/test_web.py`

**Interfaces:**
- Consumes: `ProductDimensions` and `ProductRepository.set_dimensions`.
- Produces: `POST /products/{product_id}/dimensions`.

- [ ] **Step 1: Write failing web and import tests**

```python
def test_product_requires_dimensions_before_analysis(app_services):
    client = TestClient(create_app(app_services))
    product_id = app_services.products.create("Cup", "", sku="CUP-1", family_name="Cup")
    response = client.post(f"/products/{product_id}/analyze")
    assert response.status_code == 422
    assert "请先填写产品长、宽、高和单位" in response.text

def test_dimension_route_resets_analysis(app_services):
    client = TestClient(create_app(app_services))
    product_id = app_services.create_confirmed_product("Cup", [png()])
    response = client.post(f"/products/{product_id}/dimensions", data={"length": "25", "width": "8", "height": "10", "unit": "cm"}, follow_redirects=False)
    assert response.status_code == 303
    assert app_services.products.get(product_id)["analysis_status"] == "draft"
```

- [ ] **Step 2: Run tests and verify RED**

Run: `.venv/bin/pytest tests/unit/test_catalog_files.py tests/integration/test_catalog_import.py tests/integration/test_web.py -q`

Expected: FAIL because fields, route, and import headers do not exist.

- [ ] **Step 3: Add form fields, route, and backend gates**

Extend `create_product` with four required form fields and pass a `ProductDimensions` instance to `set_dimensions`. Add:

```python
@router.post("/products/{product_id}/dimensions")
def update_product_dimensions(request: Request, product_id: str,
    length: Annotated[float, Form()], width: Annotated[float, Form()],
    height: Annotated[float, Form()], unit: Annotated[str, Form()]) -> RedirectResponse:
    try:
        dimensions = ProductDimensions(length=length, width=width, height=height, unit=unit)
        request.app.state.services.products.set_dimensions(product_id, dimensions)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return RedirectResponse(f"/products?workspace=1#product-{product_id}", status_code=303)
```

Gate `analyze_product`, `confirm_product`, and `ProductRepository.snapshot` with the exact missing-dimensions message.

- [ ] **Step 4: Extend catalog headers and parser**

Add `长度`, `宽度`, `高度`, `尺寸单位` to `HEADERS`; parse all four together into `CatalogRow.dimensions: ProductDimensions | None`. Update both XLSX samples and guidance. Keep simple imports valid but leave imported products in “待补尺寸” until updated.

- [ ] **Step 5: Run tests and verify GREEN**

Run: `.venv/bin/pytest tests/unit/test_catalog_files.py tests/integration/test_catalog_import.py tests/integration/test_web.py -q`

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add src/video_director/catalog.py src/video_director/importers/catalog_files.py src/video_director/repos.py src/video_director/templates/products.html src/video_director/templates/product_import.html src/video_director/web.py tests/unit/test_catalog_files.py tests/integration/test_catalog_import.py tests/integration/test_web.py
git commit -m "feat: require dimensions before product analysis"
```

### Task 4: Replace a product's complete image set safely

**Files:**
- Modify: `src/video_director/repos.py`
- Modify: `src/video_director/web.py`
- Modify: `src/video_director/templates/products.html`
- Modify: `src/video_director/static/app.css`
- Test: `tests/unit/test_foundation.py`
- Test: `tests/integration/test_web.py`

**Interfaces:**
- Produces: `ProductRepository.replace_images(product_id: str, images: list[StoredFile metadata]) -> list[Path]` returning obsolete relative paths only after transaction commit.
- Produces: `POST /products/{product_id}/images/replace`.

- [ ] **Step 1: Write failing replacement tests**

```python
def test_replace_images_resets_analysis_and_preserves_run_inputs(app_services):
    product_id = app_services.create_confirmed_product("Cup", [png()])
    run_id = app_services.runs.create(product_id, app_services.products.snapshot(product_id), "")
    app_services.worker.run_once()
    old_run_input = next((app_services.settings.data_dir / "runs" / run_id / "inputs").iterdir()).read_bytes()
    client = TestClient(create_app(app_services))
    replacement = image_bytes("blue")
    response = client.post(f"/products/{product_id}/images/replace", files=[("images", ("new.png", replacement, "image/png"))])
    assert response.status_code == 200
    assert app_services.products.get(product_id)["analysis_status"] == "draft"
    assert next((app_services.settings.data_dir / "runs" / run_id / "inputs").iterdir()).read_bytes() == old_run_input
```

- [ ] **Step 2: Run test and verify RED**

Run: `.venv/bin/pytest tests/integration/test_web.py -k replace_images -q`

Expected: FAIL with 404 for the missing route.

- [ ] **Step 3: Implement validate-first whole-set replacement**

Decode every upload before changing storage. Write new files under `products/<product_id>/` with new UUID names, then call a repository transaction that deletes old `product_images`, inserts every new record, and resets analysis. Only after commit unlink obsolete files; on transaction failure unlink the newly written files and preserve old records/files.

Add a multipart form to each product card with `multiple required`, label “更换图片”, and `onsubmit`/shared JS confirmation text “将整组替换现有图片，并要求重新分析，是否继续？”.

- [ ] **Step 4: Run tests and verify GREEN**

Run: `.venv/bin/pytest tests/unit/test_foundation.py tests/integration/test_web.py -q`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/video_director/repos.py src/video_director/web.py src/video_director/templates/products.html src/video_director/static/app.css tests/unit/test_foundation.py tests/integration/test_web.py
git commit -m "feat: safely replace product image sets"
```

### Task 5: Archive referenced products and delete unused products

**Files:**
- Modify: `src/video_director/product_index.py`
- Modify: `src/video_director/repos.py`
- Modify: `src/video_director/web.py`
- Modify: `src/video_director/templates/products.html`
- Modify: `src/video_director/static/app.css`
- Test: `tests/unit/test_product_index.py`
- Test: `tests/unit/test_foundation.py`
- Test: `tests/integration/test_web.py`

**Interfaces:**
- Produces: `ProductRemoval(mode: Literal["deleted", "archived"], obsolete_paths: tuple[Path, ...])`.
- Produces: `ProductRepository.remove(product_id: str) -> ProductRemoval`.
- Produces: `ProductRepository.restore(product_id: str) -> None`.
- Produces: `VectorTransport.delete(product_id: str) -> None` and `ProductVectorIndex.delete(product_id: str) -> None`.
- Produces: POST routes `/products/{product_id}/remove` and `/products/{product_id}/restore`.

- [ ] **Step 1: Write failing lifecycle tests**

```python
def test_remove_unused_product_deletes_it(products):
    product_id = products.create("Cup", "", sku="CUP-1", family_name="Cup")
    assert products.remove(product_id).mode == "deleted"
    with pytest.raises(ValueError, match="product not found"):
        products.get(product_id)

def test_remove_referenced_product_archives_and_restore_recovers(products, runs):
    product_id = confirmed_product(products)
    runs.create(product_id, products.snapshot(product_id), "")
    assert products.remove(product_id).mode == "archived"
    assert product_id not in {row["id"] for row in products.list_all()}
    products.restore(product_id)
    assert product_id in {row["id"] for row in products.list_all()}
```

- [ ] **Step 2: Run tests and verify RED**

Run: `.venv/bin/pytest tests/unit/test_foundation.py tests/unit/test_product_index.py tests/integration/test_web.py -k 'remove or archive or restore' -q`

Expected: FAIL because lifecycle methods/routes do not exist.

- [ ] **Step 3: Implement reference-aware repository lifecycle**

Add this immutable result type:

```python
@dataclass(frozen=True)
class ProductRemoval:
    mode: Literal["deleted", "archived"]
    obsolete_paths: tuple[Path, ...] = ()
```

Within one transaction, test `EXISTS` against both `runs` and `batch_items`. If referenced, set `archived_at=now()` and `index_status='pending'`, then return `ProductRemoval("archived")`. Otherwise collect image paths, delete aliases and images, delete product, and delete its family only when no product references it; after commit return `ProductRemoval("deleted", tuple(paths))`. Filter `list_all`, `list_confirmed`, `index_records`, identifier lookup, and matcher-facing queries with `archived_at IS NULL`; add `list_archived()`.

- [ ] **Step 4: Add vector deletion and POST routes**

```python
def delete(self, product_id: str) -> None:
    self.client.delete(
        collection_name=self.collection,
        points_selector=models.PointIdsList(points=[product_id]),
        wait=True,
    )
```

The web route calls repository removal first, then best-effort vector deletion using the same exception set as confirmation. It unlinks returned unused image paths for physical deletion, redirects with `result=deleted|archived`, and never accepts a deletion mode from the form.

- [ ] **Step 5: Add archive UI and confirmations**

Add a danger button “移除产品”; use confirmation text explaining that referenced products will be archived. Add `?archived=1` to show `list_archived()` and a POST restore button. Default product lists and selectors remain active-only.

- [ ] **Step 6: Run tests and verify GREEN**

Run: `.venv/bin/pytest tests/unit/test_foundation.py tests/unit/test_product_index.py tests/integration/test_web.py -q`

Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add src/video_director/product_index.py src/video_director/repos.py src/video_director/web.py src/video_director/templates/products.html src/video_director/static/app.css tests/unit/test_product_index.py tests/unit/test_foundation.py tests/integration/test_web.py
git commit -m "feat: archive or delete products safely"
```

### Task 6: Full regression and running-service verification

**Files:**
- Modify if required by failures: only files already listed in Tasks 1–5.

**Interfaces:**
- Consumes all prior task interfaces.
- Produces a verified local service with migrated schema.

- [ ] **Step 1: Run formatting and full automated checks**

Run: `.venv/bin/ruff check src tests && .venv/bin/pytest -q`

Expected: zero Ruff violations and zero failed tests.

- [ ] **Step 2: Restart the local worker/web process to apply the migration**

Stop only the existing project process listening on `127.0.0.1:8765`, then run `./scripts/run.command`. Do not kill unrelated Python processes.

- [ ] **Step 3: Verify live endpoints without paid calls**

Run: `curl -fsS http://127.0.0.1:8765/products?workspace=1 >/dev/null && curl -fsS http://127.0.0.1:8765/runs >/dev/null`

Expected: both commands exit 0; do not click AI analysis or create a paid generation task.

- [ ] **Step 4: Inspect the final diff and status**

Run: `git diff --check && git status --short`

Expected: no whitespace errors; only intentional tracked changes and the user's pre-existing untracked files remain.

- [ ] **Step 5: Commit any test-driven corrections**

```bash
git add src tests
git commit -m "test: verify product asset lifecycle"
```

Skip this commit when Step 1 required no corrections.
