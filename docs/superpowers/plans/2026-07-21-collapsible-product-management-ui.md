# Collapsible Product Management UI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move product dimensions, image replacement, and removal into a polished collapsible management section that matches the existing product-library UI.

**Architecture:** Keep all existing POST routes and data behavior unchanged. Use native `details/summary` in the Jinja product card, existing file-caption JavaScript, and scoped responsive CSS so the interaction works without new client-side state.

**Tech Stack:** Jinja2, HTML5 `details`, existing vanilla JavaScript, CSS, FastAPI TestClient, pytest.

## Global Constraints

- Management is collapsed by default and automatically open only when product dimensions are missing.
- Archived product cards show restore only and never render the management section.
- Dimensions render as `长 × 宽 × 高 + 单位`; mobile layouts collapse to two or one column.
- Native file input remains keyboard-accessible while visually replaced by the project upload-zone treatment.
- Existing routes, confirmation messages, and backend behavior remain unchanged.

---

### Task 1: Render the collapsible management structure

**Files:**
- Modify: `src/video_director/templates/products.html`
- Test: `tests/integration/test_web.py`

**Interfaces:**
- Consumes: existing product fields and POST routes.
- Produces: `.product-management`, `.product-management-summary`, `.dimension-editor`, `.compact-upload-zone`, and `.danger-zone` markup.

- [ ] **Step 1: Write the failing template test**

```python
def test_product_management_is_collapsed_unless_dimensions_are_missing(app_services) -> None:
    client = TestClient(create_app(app_services))
    complete_id = app_services.create_confirmed_product("Complete", [png()])
    missing_id = app_services.products.create("Missing", "", sku="MISSING-SIZE", family_name="Missing")
    page = client.get("/products?workspace=1")
    assert f'id="management-{complete_id}" class="product-management"' in page.text
    assert f'id="management-{missing_id}" class="product-management" open' in page.text
    assert "管理产品资料" in page.text
    assert "替换全部图片" in page.text
    assert "danger-zone" in page.text
```

- [ ] **Step 2: Run the test and verify RED**

Run: `PYTHONPATH=src .venv/bin/pytest tests/integration/test_web.py -k product_management -q`

Expected: FAIL because the management wrapper and new labels do not exist.

- [ ] **Step 3: Replace the exposed controls with native details markup**

```html
<details id="management-{{ product.id }}" class="product-management"{% if not product.dimension_unit %} open{% endif %}>
  <summary class="product-management-summary">
    <span><strong>{{ '请先补充尺寸' if not product.dimension_unit else '管理产品资料' }}</strong><small>尺寸 · 产品图片 · 移除</small></span>
    <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>
  </summary>
  <div class="product-management-content">
    <!-- move the existing dimensions form here and rename its class dimension-editor -->
    <!-- move the existing replace-images form here and use compact-upload-zone -->
    <!-- move the existing remove form into a danger-zone footer -->
  </div>
</details>
```

Keep the exact existing input names, route URLs, required attributes, accepted MIME types, and removal confirmation. Add `data-file-caption="replacement-caption-{{ product.id }}"` to the replacement input and a matching caption element. Do not wrap archived cards because the current `{% if archived_mode %}` branch already separates them.

- [ ] **Step 4: Run the test and verify GREEN**

Run: `PYTHONPATH=src .venv/bin/pytest tests/integration/test_web.py -k product_management -q`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/video_director/templates/products.html tests/integration/test_web.py
git commit -m "feat: collapse product management controls"
```

### Task 2: Match the product-library visual system and verify responsiveness

**Files:**
- Modify: `src/video_director/static/app.css`
- Test: `tests/integration/test_web.py`

**Interfaces:**
- Consumes: markup classes from Task 1 and existing `[data-file-caption]` behavior in `src/video_director/static/app.js`.
- Produces: responsive, themed management controls without new JavaScript.

- [ ] **Step 1: Add a failing style-presence assertion**

```python
def test_product_management_styles_are_served(app_services) -> None:
    client = TestClient(create_app(app_services))
    css = client.get("/static/app.css").text
    for selector in (".product-management", ".dimension-editor", ".compact-upload-zone", ".danger-zone"):
        assert selector in css
```

- [ ] **Step 2: Run the test and verify RED**

Run: `PYTHONPATH=src .venv/bin/pytest tests/integration/test_web.py -k product_management_styles -q`

Expected: FAIL because the new selectors do not exist.

- [ ] **Step 3: Add scoped desktop and mobile styles**

```css
.product-management { margin-top: .9rem; overflow: hidden; border: 1px solid var(--border); border-radius: 12px; background: var(--surface-soft); }
.product-management-summary { display: flex; align-items: center; justify-content: space-between; gap: 1rem; padding: .85rem .95rem; cursor: pointer; list-style: none; }
.product-management-summary span { display: grid; gap: .15rem; }
.product-management-summary small { color: var(--muted); font-size: .7rem; font-weight: 500; }
.product-management-summary svg { width: 16px; transition: transform .2s ease; }
.product-management[open] .product-management-summary svg { transform: rotate(180deg); }
.product-management-content { display: grid; gap: 1rem; padding: 0 .95rem .95rem; border-top: 1px solid var(--border); }
.dimension-editor { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)) auto; gap: .55rem; align-items: end; padding-top: .95rem; }
.dimension-editor .dimension-unit { grid-column: 1 / 2; }
.compact-upload-zone { position: relative; display: grid; min-height: 82px; place-content: center; gap: .25rem; border: 1px dashed var(--border-strong); border-radius: 10px; text-align: center; cursor: pointer; }
.compact-upload-zone input { position: absolute; inset: 0; width: 100%; height: 100%; opacity: 0; cursor: pointer; }
.danger-zone { display: flex; align-items: center; justify-content: space-between; gap: 1rem; padding-top: .9rem; border-top: 1px solid var(--border); }
@media (max-width: 760px) { .dimension-editor { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@media (max-width: 460px) { .dimension-editor { grid-template-columns: 1fr; } .danger-zone { align-items: stretch; flex-direction: column; } }
```

Use existing color variables after checking their actual names; do not introduce a duplicate theme palette. Remove the obsolete `.dimension-form` rules.

- [ ] **Step 4: Run focused and full verification**

Run: `PYTHONPATH=src .venv/bin/pytest tests/integration/test_web.py -q && .venv/bin/ruff check src tests && PYTHONPATH=src .venv/bin/pytest -q`

Expected: all commands pass.

- [ ] **Step 5: Restart and inspect the live page**

Restart the project worker/web process, open `http://127.0.0.1:8765/products?workspace=1`, and verify one complete product is collapsed, one missing-size product is open, file selection updates its caption, and the layout remains aligned at desktop and narrow widths. Do not trigger AI analysis or any paid generation.

- [ ] **Step 6: Commit**

```bash
git add src/video_director/static/app.css tests/integration/test_web.py
git commit -m "style: polish product management controls"
```
