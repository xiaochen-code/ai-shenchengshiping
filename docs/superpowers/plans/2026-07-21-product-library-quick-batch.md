# Product Library Quick Batch Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let users select several eligible products in the product library, confirm creative preferences and budget on one page, and atomically start an existing batch-video workflow without uploading a brief file.

**Architecture:** Add a focused `QuickBatchService` beside the file-based `BatchService`. It validates product eligibility and pricing without provider calls, then uses one SQLite transaction to create the batch, its directly matched items, existing runs/stages, and run bindings; the current scheduler and result pages continue handling execution, pause/resume, retry, and reconciliation.

**Tech Stack:** Python 3.12, FastAPI, SQLite, Pydantic, Jinja2, vanilla JavaScript/CSS, pytest, Ruff.

## Global Constraints

- Preserve the current CSV/XLSX/DOCX import, SKU matching, review, budget confirmation, scheduler, result, pause/resume, retry, and CSV export paths.
- The quick flow is `product library multi-select -> one confirmation page -> one paid start submit`; no historical-batch copy feature is included.
- Eligible products are unarchived, `analysis_status='confirmed'`, have `confirmed_at`, complete positive dimensions, and at least one image.
- Product IDs are de-duplicated in first-seen order, at least one is required, and the count may not exceed `settings.batch_max_items`.
- Preview and start never trust browser cost fields; start recalculates `settings.estimated_run_cost_cny * selected_count` and rejects a lower budget.
- Concurrency is an integer in `1..settings.global_batch_concurrency`, defaulting to `settings.default_batch_concurrency`.
- Final creative preference is trimmed per-product text when non-empty, otherwise trimmed global text, otherwise the existing empty-string system default.
- `batches.import_type='product_selection'`; each item has `parse_status='parsed'`, `match_status='matched_manual'`, `selected=1`, and a `NormalizedBrief` whose `creative_request` is the resolved preference.
- Batch, items, product snapshots, runs/stages, and item-to-run bindings are created in one database transaction; any failure leaves none of them behind.
- Preview and browser verification must use local fake/offline data and must not call OpenAI or Seedance.

---

### Task 1: Define Quick-Batch Preview and Eligibility

**Files:**
- Create: `src/video_director/quick_batch.py`
- Create: `tests/unit/test_quick_batch.py`

**Interfaces:**
- Consumes: `Database`, `Settings.estimated_run_cost_cny`, `Settings.batch_max_items`, and `Settings.default_batch_concurrency`.
- Produces: `QuickBatchProduct`, `QuickBatchPreview`, `QuickBatchValidationError`, and `QuickBatchService.preview(product_ids: list[str]) -> QuickBatchPreview`.

- [ ] **Step 1: Write failing tests for order-preserving de-duplication and a valid preview**

```python
def test_preview_deduplicates_in_first_seen_order(quick_service, confirmed_products):
    first, second = confirmed_products

    preview = quick_service.preview([second, first, second])

    assert [product.id for product in preview.products] == [second, first]
    assert preview.selected_count == 2
    assert preview.estimated_cost_per_item == quick_service.settings.estimated_run_cost_cny
    assert preview.estimated_total_cost == round(
        2 * quick_service.settings.estimated_run_cost_cny, 2
    )
    assert preview.concurrency_limit == quick_service.settings.default_batch_concurrency
```

- [ ] **Step 2: Write failing parameterized tests for every ineligible state and selection limit**

```python
@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        ("archive", "已归档"),
        ("draft", "待 AI 分析"),
        ("analyzed", "待人工确认"),
        ("remove_dimensions", "待补尺寸"),
        ("remove_images", "缺少图片"),
    ],
)
def test_preview_reports_each_ineligible_product(
    quick_service, product_factory, mutation, message
):
    product_id = product_factory(mutation)

    with pytest.raises(QuickBatchValidationError) as captured:
        quick_service.preview([product_id])

    assert captured.value.issues[0].product_id == product_id
    assert message in captured.value.issues[0].reason


def test_preview_rejects_empty_and_over_limit(quick_service, confirmed_products):
    with pytest.raises(ValueError, match="请至少选择一个可生成产品"):
        quick_service.preview([])
    quick_service.settings = quick_service.settings.model_copy(
        update={"batch_max_items": 1}
    )
    with pytest.raises(ValueError, match="不能超过 1"):
        quick_service.preview(confirmed_products)
```

- [ ] **Step 3: Run the focused tests and verify RED**

Run: `pytest tests/unit/test_quick_batch.py -q`

Expected: FAIL during collection with `ModuleNotFoundError: No module named 'video_director.quick_batch'`.

- [ ] **Step 4: Implement preview types and read-only validation**

```python
@dataclass(frozen=True, slots=True)
class QuickBatchProduct:
    id: str
    sku: str
    name: str
    dimension_label: str
    thumbnail_url: str


@dataclass(frozen=True, slots=True)
class QuickBatchPreview:
    products: tuple[QuickBatchProduct, ...]
    selected_count: int
    estimated_cost_per_item: float
    estimated_total_cost: float
    concurrency_limit: int


@dataclass(frozen=True, slots=True)
class QuickBatchIssue:
    product_id: str
    product_name: str
    reason: str


class QuickBatchValidationError(ValueError):
    def __init__(self, issues: list[QuickBatchIssue]) -> None:
        self.issues = tuple(issues)
        super().__init__("；".join(f"{item.product_name or item.product_id}：{item.reason}" for item in issues))


class QuickBatchService:
    def __init__(self, db: Database, settings: Settings) -> None:
        self.db = db
        self.settings = settings

    def preview(self, product_ids: list[str]) -> QuickBatchPreview:
        unique_ids = list(dict.fromkeys(product_ids))
        if not unique_ids:
            raise ValueError("请至少选择一个可生成产品")
        if len(unique_ids) > self.settings.batch_max_items:
            raise ValueError(f"一次最多选择 {self.settings.batch_max_items} 个产品")
        with self.db.connect() as connection:
            products = self._validated_products(connection, unique_ids)
        per_item = self.settings.estimated_run_cost_cny
        return QuickBatchPreview(
            products=tuple(products),
            selected_count=len(products),
            estimated_cost_per_item=per_item,
            estimated_total_cost=round(len(products) * per_item, 2),
            concurrency_limit=self.settings.default_batch_concurrency,
        )
```

Implement `_validated_products(connection, product_ids)` with one grouped query over `products` and `product_images`, then rebuild rows in `product_ids` order. Report missing IDs as `产品不存在`, check `archived_at`, `analysis_status`, `confirmed_at`, all four dimension columns, and `image_count`; return all issues together through `QuickBatchValidationError`.

- [ ] **Step 5: Run tests and lint, then commit**

Run: `pytest tests/unit/test_quick_batch.py -q && ruff check src/video_director/quick_batch.py tests/unit/test_quick_batch.py`

Expected: all quick-batch unit tests PASS and Ruff exits 0.

```bash
git add src/video_director/quick_batch.py tests/unit/test_quick_batch.py
git commit -m "feat: validate product quick batches"
```

### Task 2: Atomically Create and Bind Quick-Batch Runs

**Files:**
- Modify: `src/video_director/quick_batch.py`
- Modify: `src/video_director/batch_repos.py`
- Modify: `src/video_director/batch_budget.py`
- Modify: `src/video_director/batch_scheduler.py`
- Test: `tests/integration/test_quick_batch_service.py`
- Test: `tests/integration/test_batch_scheduler.py`

**Interfaces:**
- Consumes: `ProductRepository.snapshot_in_transaction(connection, product_id)`, `RunRepository.create_in_transaction(connection, product_id, snapshot, creative_request)`, and Task 1 validation.
- Produces: `QuickBatchService.start(product_ids, global_creative_request, per_product_creative_requests, budget_limit, concurrency_limit) -> str`, returning the new batch ID.

- [ ] **Step 1: Write a failing happy-path test for resolved preferences and existing run creation**

```python
def test_start_creates_bound_runs_with_resolved_preferences(local_system):
    first = local_system.create_confirmed_product()
    second = create_confirmed_product(local_system, sku="TEST-CUP-2", name="Cup 2")
    service = QuickBatchService(
        local_system.services.db,
        local_system.services.settings,
        local_system.services.products,
        local_system.services.runs,
    )
    total = round(2 * local_system.services.settings.estimated_run_cost_cny, 2)

    batch_id = service.start(
        [first, second],
        " 统一偏好 ",
        {first: " 第一条专属偏好 ", second: "   "},
        total,
        2,
    )

    batch = local_system.services.batches.get(batch_id)
    items = local_system.services.batches.list_items(batch_id)
    assert batch["import_type"] == "product_selection"
    assert batch["status"] == "running"
    assert [item["match_status"] for item in items] == ["matched_manual", "matched_manual"]
    assert [NormalizedBrief.model_validate_json(item["normalized_json"]).creative_request for item in items] == ["第一条专属偏好", "统一偏好"]
    assert all(item["selected"] == 1 and item["run_id"] for item in items)
    assert [local_system.services.runs.get(item["run_id"])["creative_request"] for item in items] == ["第一条专属偏好", "统一偏好"]
```

- [ ] **Step 2: Write failing tests for server-side budget/concurrency checks and atomic rollback**

```python
def test_start_recalculates_budget_and_checks_concurrency(local_system):
    product_id = local_system.create_confirmed_product()
    service = quick_service(local_system)
    estimate = local_system.services.settings.estimated_run_cost_cny
    with pytest.raises(ValueError, match="低于当前预估"):
        service.start([product_id], "", {}, estimate - 0.01, 1)
    with pytest.raises(ValueError, match="并发"):
        service.start([product_id], "", {}, estimate, 0)


def test_start_rolls_back_batch_items_and_runs_on_binding_failure(local_system, monkeypatch):
    product_id = local_system.create_confirmed_product()
    service = quick_service(local_system)
    monkeypatch.setattr(service.runs, "create_in_transaction", Mock(side_effect=RuntimeError("boom")))

    with pytest.raises(RuntimeError, match="boom"):
        service.start([product_id], "", {}, local_system.services.settings.estimated_run_cost_cny, 1)

    with local_system.services.db.connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM batches WHERE import_type='product_selection'").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM batch_items").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0
```

- [ ] **Step 3: Run focused tests and verify RED**

Run: `pytest tests/integration/test_quick_batch_service.py -q`

Expected: FAIL because `QuickBatchService.start` and its repository dependencies do not exist yet.

- [ ] **Step 4: Implement one-transaction start**

Change the constructor to accept `products: ProductRepository` and `runs: RunRepository`. In `start`, call `_validated_products` again inside `self.db.transaction()`, recalculate cost, validate `isfinite(budget_limit)`, validate integer concurrency, and use this exact preference rule:

```python
global_request = global_creative_request.strip()
request = per_product_creative_requests.get(product_id, "").strip() or global_request
```

Within the same transaction, insert the batch with `status='running'`, current timestamp source name, cost fields and concurrency; for each product insert a `NormalizedBrief` item, direct `product_id`, `matched_manual`, and `selected=1`; snapshot the product, call `runs.create_in_transaction`, and bind `run_id` before moving to the next product. Add transaction-aware helpers rather than nesting repository transactions:

```python
def create_quick_in_transaction(
    self,
    connection: sqlite3.Connection,
    source_name: str,
    estimated_cost_per_item: float,
    estimated_total_cost: float,
    budget_limit: float,
    concurrency_limit: int,
) -> str: ...

def add_quick_item_in_transaction(
    self,
    connection: sqlite3.Connection,
    batch_id: str,
    product_id: str,
    brief: NormalizedBrief,
) -> str: ...

def bind_quick_run_in_transaction(
    self, connection: sqlite3.Connection, item_id: str, run_id: str
) -> None: ...
```

`add_quick_item_in_transaction` must use the same `normalized_json` and SHA-256 rules as `add_item`, but set `match_status='matched_manual'`, `selected=1`, and direct `product_id`. The source locator is `sku` or product name. `create_quick_in_transaction` sets `started_at` and both timestamps to `now()`.

- [ ] **Step 5: Extend existing eligibility allowlists for direct manual matches**

Update these exact SQL/status checks from `('ready','matched_auto')` to `('ready','matched_auto','matched_manual')`:

- `BatchRepository.select_items`
- `BatchBudgetService._preview`
- `BatchBudgetService.eligible_item_ids`
- `BatchScheduler.tick`

Add a scheduler regression that inserts an unbound `matched_manual` item and proves a tick creates one run. This keeps recovery compatible if a quick item is ever persisted before binding by an interrupted older build or repaired database.

- [ ] **Step 6: Run focused and adjacent tests, then commit**

Run: `pytest tests/integration/test_quick_batch_service.py tests/integration/test_batch_scheduler.py tests/unit/test_batch_budget.py -q && ruff check src/video_director/quick_batch.py src/video_director/batch_repos.py src/video_director/batch_budget.py src/video_director/batch_scheduler.py tests/integration/test_quick_batch_service.py tests/integration/test_batch_scheduler.py`

Expected: all selected tests PASS and Ruff exits 0.

```bash
git add src/video_director/quick_batch.py src/video_director/batch_repos.py src/video_director/batch_budget.py src/video_director/batch_scheduler.py tests/integration/test_quick_batch_service.py tests/integration/test_batch_scheduler.py
git commit -m "feat: create product quick batches atomically"
```

### Task 3: Add Product-Library Selection Mode

**Files:**
- Modify: `src/video_director/web.py`
- Modify: `src/video_director/templates/products.html`
- Modify: `src/video_director/static/app.css`
- Modify: `src/video_director/static/app.js`
- Test: `tests/integration/test_web.py`

**Interfaces:**
- Consumes: product rows from `ProductRepository.list_all()` and `Settings.estimated_run_cost_cny`.
- Produces: `/products?workspace=1&select=1` with server-rendered eligibility reasons and a POST form to `/batches/quick/confirm` containing repeated `product_ids` fields.

- [ ] **Step 1: Write failing web tests for entering selection mode and disabled reasons**

```python
def test_product_library_selection_mode_marks_eligible_and_ineligible_products(local_system):
    eligible = local_system.create_confirmed_product()
    missing_dimensions = local_system.services.products.create(
        "No Size", "", sku="NO-SIZE", family_name="Test"
    )
    client = TestClient(create_app(local_system.services))

    page = client.get("/products?workspace=1&select=1")

    assert page.status_code == 200
    assert 'action="/batches/quick/confirm"' in page.text
    assert f'value="{eligible}"' in page.text
    assert f'value="{missing_dimensions}"' in page.text
    assert "待补尺寸" in page.text
    assert "批量制作视频" in page.text
    assert "取消选择" in page.text
```

- [ ] **Step 2: Run the web test and verify RED**

Run: `pytest tests/integration/test_web.py::test_product_library_selection_mode_marks_eligible_and_ineligible_products -q`

Expected: FAIL because selection controls and the quick-confirm form are absent.

- [ ] **Step 3: Add server-rendered selection metadata and markup**

In `products_page`, compute `selection_mode = workspace and request.query_params.get("select") == "1"`; for every row add `quick_batch_eligible: bool` and `quick_batch_reason: str` using the same ordered reason rules as Task 1. Pass `selection_mode` and cost context to the template.

In the workspace header add:

```html
<a class="button button-secondary" href="/products?workspace=1&select=1">批量选择</a>
```

Wrap the product grid and sticky bar in one form. In selection mode add a checkbox to every card, disable it for ineligible rows, show `quick_batch_reason`, add `data-selectable-product`, and prevent card action links/forms/details from being interactive. Submit repeated `product_ids` values only for checked boxes.

- [ ] **Step 4: Add sticky cost updates and accessible card interaction**

Implement one delegated script in `app.js`:

```javascript
const selectionForm = document.querySelector("[data-quick-batch-selection]");
if (selectionForm) {
  const boxes = [...selectionForm.querySelectorAll('input[name="product_ids"]:not(:disabled)')];
  const count = selectionForm.querySelector("[data-selection-count]");
  const total = selectionForm.querySelector("[data-selection-total]");
  const submit = selectionForm.querySelector('[type="submit"]');
  const perItem = Number(selectionForm.dataset.estimatedCostPerItem);
  const refresh = () => {
    const selected = boxes.filter((box) => box.checked).length;
    count.textContent = String(selected);
    total.textContent = (selected * perItem).toFixed(2);
    submit.disabled = selected === 0;
  };
  boxes.forEach((box) => box.addEventListener("change", refresh));
  refresh();
}
```

Add CSS for a non-jumping selection border, top-left checkbox, selected state, ineligible overlay/reason, and a fixed bottom action bar with safe-area padding. At `max-width: 760px`, stack cost copy above the buttons and keep the primary button full width.

- [ ] **Step 5: Run web tests and lint, then commit**

Run: `pytest tests/integration/test_web.py -q && ruff check src/video_director/web.py tests/integration/test_web.py`

Expected: all Web tests PASS and Ruff exits 0.

```bash
git add src/video_director/web.py src/video_director/templates/products.html src/video_director/static/app.css src/video_director/static/app.js tests/integration/test_web.py
git commit -m "feat: select products for quick batches"
```

### Task 4: Add One-Page Confirmation and Start Routes

**Files:**
- Modify: `src/video_director/web.py`
- Create: `src/video_director/templates/quick_batch_confirm.html`
- Modify: `src/video_director/static/app.css`
- Test: `tests/integration/test_quick_batch_web.py`

**Interfaces:**
- Consumes: `QuickBatchService.preview(...)` and `QuickBatchService.start(...)` from Tasks 1-2.
- Produces: `POST /batches/quick/confirm`, `POST /batches/quick/start`, and `GET /batches/quick/confirm -> /products?workspace=1&select=1`.

- [ ] **Step 1: Write failing tests for confirmation rendering and GET redirect**

```python
def test_quick_confirm_get_redirects_and_post_renders_one_page(local_system):
    product_id = local_system.create_confirmed_product()
    client = TestClient(create_app(local_system.services))

    redirected = client.get("/batches/quick/confirm", follow_redirects=False)
    page = client.post("/batches/quick/confirm", data={"product_ids": product_id})

    assert redirected.status_code == 303
    assert redirected.headers["location"] == "/products?workspace=1&select=1"
    assert page.status_code == 200
    assert "统一创意偏好" in page.text
    assert "单独创意偏好" in page.text
    assert "预算上限" in page.text
    assert "确认并开始生成 1 条" in page.text
    assert local_system.services.runs.list_recent() == []
```

- [ ] **Step 2: Write failing tests for empty selection, invalid products, and one-submit start**

```python
def test_quick_start_uses_override_and_redirects_to_existing_results(local_system):
    product_id = local_system.create_confirmed_product()
    services = local_system.services
    client = TestClient(create_app(services))

    response = client.post(
        "/batches/quick/start",
        data={
            "product_ids": product_id,
            "global_creative_request": "统一偏好",
            f"creative_request__{product_id}": "专属偏好",
            "budget_limit": str(services.settings.estimated_run_cost_cny),
            "concurrency_limit": "1",
        },
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"].endswith("/results")
    run = services.runs.list_recent()[0]
    assert run["creative_request"] == "专属偏好"
```

Also assert both POST routes return 422 with `请至少选择一个可生成产品` for no IDs, invalid preview renders every `QuickBatchValidationError.issue`, budget tampering creates zero new batches/runs, and concurrency values `0` and `global+1` create zero new batches/runs.

- [ ] **Step 3: Run route tests and verify RED**

Run: `pytest tests/integration/test_quick_batch_web.py -q`

Expected: FAIL with 404 responses because the quick routes do not exist.

- [ ] **Step 4: Wire the service and implement routes**

Add `quick_batch: QuickBatchService` to `Services`; construct it in `build_services(db, settings, products, runs)`. Define routes before `/batches/{batch_id}/...` dynamic routes:

```python
@router.get("/batches/quick/confirm")
def quick_batch_confirm_get() -> RedirectResponse:
    return RedirectResponse("/products?workspace=1&select=1", status_code=303)


@router.post("/batches/quick/confirm", response_class=HTMLResponse)
def quick_batch_confirm(
    request: Request,
    product_ids: Annotated[list[str] | None, Form()] = None,
) -> HTMLResponse:
    preview = request.app.state.services.quick_batch.preview(product_ids or [])
    return templates.TemplateResponse(
        request,
        "quick_batch_confirm.html",
        {"preview": preview, "global_creative_request": "", "overrides": {}},
    )
```

For start, extract override fields from `await request.form()` by exact key prefix `creative_request__`, call `start`, and redirect to `/batches/{batch_id}/results`. Catch validation errors as 422; re-render the confirmation page when enough valid product context remains, otherwise render a concise 422 error page listing all issues and a link back to selection mode.

- [ ] **Step 5: Build the confirmation template and responsive layout**

The template must include one `<form action="/batches/quick/start">`, repeated hidden `product_ids`, product thumbnail/SKU/name/dimensions, a global textarea with placeholder `为每个产品自动生成新场景和新钩子`, per-product `<details>` textareas named `creative_request__{{ product.id }}`, number inputs for budget/concurrency, per-item/total estimate, and exactly one paid submit button:

```html
<button class="button button-primary" type="submit">
  确认并开始生成 {{ preview.selected_count }} 条 · 预计 ¥{{ '%.2f'|format(preview.estimated_total_cost) }}
</button>
```

Use a two-column desktop layout with the product list on the left and a sticky settings card on the right; collapse to one column below 900px. Reuse current panel, field, button, status, and product-thumbnail tokens rather than adding a separate visual system.

- [ ] **Step 6: Run route and orchestration regressions, then commit**

Run: `pytest tests/integration/test_quick_batch_web.py tests/integration/test_batch_orchestration_web.py tests/integration/test_batch_review_web.py -q && ruff check src/video_director/web.py src/video_director/quick_batch.py tests/integration/test_quick_batch_web.py`

Expected: all selected tests PASS and Ruff exits 0.

```bash
git add src/video_director/web.py src/video_director/templates/quick_batch_confirm.html src/video_director/static/app.css tests/integration/test_quick_batch_web.py
git commit -m "feat: confirm and start quick batches"
```

### Task 5: Reframe File Upload as Advanced Import and Verify the Full Flow

**Files:**
- Modify: `src/video_director/templates/batch_new.html`
- Modify: `src/video_director/templates/products.html`
- Modify: `README.md`
- Test: `tests/integration/test_quick_batch_web.py`
- Test: `tests/integration/test_batch_review_web.py`

**Interfaces:**
- Consumes: the complete quick-batch flow and the unchanged file-import route.
- Produces: final navigation/copy, documented behavior, and fresh full-suite evidence.

- [ ] **Step 1: Add a failing copy/navigation regression**

```python
def test_file_batch_page_is_preserved_as_advanced_import(local_system):
    client = TestClient(create_app(local_system.services))

    page = client.get("/batches/new")
    products = client.get("/products?workspace=1")

    assert page.status_code == 200
    assert "高级文件导入" in page.text
    assert "CSV" in page.text and "XLSX" in page.text and "DOCX" in page.text
    assert "/batches/new" in products.text
```

- [ ] **Step 2: Update copy without changing file-import behavior**

Change the batch page title/header to `高级文件导入`, explain that it is for externally prepared briefs and SKU review, and keep the same form action, accepted extensions, template download, parsing limits, and `解析并匹配 SKU` button. In the product-library header/navigation, label its link `高级文件导入` while keeping `/batches/new`.

- [ ] **Step 3: Document the two batch entry paths and safety semantics**

Add a concise README section covering:

- product-library quick selection eligibility;
- global/per-product preference precedence;
- server-side budget and concurrency checks;
- atomic all-or-nothing start;
- existing advanced file import for external briefs;
- no provider calls during selection or confirmation.

- [ ] **Step 4: Run targeted tests and static checks**

Run: `pytest tests/unit/test_quick_batch.py tests/integration/test_quick_batch_service.py tests/integration/test_quick_batch_web.py tests/integration/test_batch_review_web.py tests/integration/test_batch_orchestration_web.py tests/integration/test_batch_scheduler.py -q`

Expected: all selected tests PASS.

Run: `ruff check src tests && git diff --check`

Expected: both commands exit 0 with no diagnostics.

- [ ] **Step 5: Run the complete offline regression suite**

Run: `pytest -q`

Expected: all offline tests PASS; the explicitly paid smoke test remains skipped unless its opt-in environment is present.

- [ ] **Step 6: Verify desktop and mobile UI without paid calls**

Start the local app with fake/offline providers, then verify in the browser:

1. Desktop `/products?workspace=1&select=1`: eligible card selection, ineligible reasons, selected count, total cost, cancel, and disabled/enabled primary action.
2. Desktop confirmation: product identity, dimensions, preference override, estimate, concurrency, and one paid action.
3. Mobile widths near 390px: no horizontal overflow, sticky bar remains usable, and confirmation controls remain readable.
4. Submit only in the fake/offline environment; confirm redirect to the existing result page and correct run/product links.

Record the tested routes and viewport widths in the final handoff; do not add screenshot artifacts to Git unless requested.

- [ ] **Step 7: Commit the final copy and documentation**

```bash
git add src/video_director/templates/batch_new.html src/video_director/templates/products.html README.md tests/integration/test_quick_batch_web.py tests/integration/test_batch_review_web.py
git commit -m "docs: finish product quick batch flow"
```

## Completion Boundary

This plan is complete when product-library selection can atomically launch existing batch runs with correct product snapshots and creative preferences; advanced file import and all existing batch operations still pass. Saving selection drafts, copying historical batches, editing invalid products inside the confirmation page, and changing the 10-stage generation pipeline remain out of scope.
