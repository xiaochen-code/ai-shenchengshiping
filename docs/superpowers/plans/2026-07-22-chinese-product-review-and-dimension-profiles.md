# 中文产品资料与多类型尺寸 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将产品分析 JSON 改为可编辑的中文结构化资料，并让标准、圆形、长柄、扁平、包袋、服装、线材和自定义尺寸从四个产品入口稳定进入新建视频工作流。

**Architecture:** 新增独立的尺寸领域模块，负责预设标签、表单值展开、中文摘要和权威比例约束；数据库仍保存三个标准数值，另存类型、标签和说明。产品资料审核由服务层构造 `ProductAnalysis`，仓储层在单个 SQLite 事务中更新名称、尺寸、分析和确认状态。

**Tech Stack:** Python 3.12, FastAPI, Pydantic, SQLite, Jinja2, vanilla JavaScript, openpyxl, pytest, Ruff

## Global Constraints

- 不增加 GPT、Seedream 或 Seedance 调用，验证全部离线。
- 旧产品默认迁移为 `standard` 和 `[“长”,“宽”,“高”]`，不改变旧数值。
- 旧 CSV/XLSX 表格不含新列时继续按标准长宽高导入。
- 旧任务快照不回写；修改仅影响保存后创建的新任务。
- 高级 JSON 仅读，产品资料不再从浏览器接受任意 JSON。
- 保留原有 `ProductDimensions(length, width, height, unit)` 接口，避免破坏预算和生成校验。

---

## File Structure

- Create `src/video_director/dimension_profiles.py`: 尺寸预设、解析、标准值展开、中文摘要与约束。
- Create `src/video_director/product_review.py`: 中文表单到 `ProductAnalysis` 的解析与校验。
- Modify `src/video_director/schema.sql`, `src/video_director/db.py`: 新增三个尺寸配置列及兼容迁移。
- Modify `src/video_director/catalog.py`, `src/video_director/repos.py`: 传递尺寸配置，原子保存审核，扩展任务快照。
- Modify `src/video_director/services.py`: 中文 GPT 分析规则和尺寸语义输入。
- Modify `src/video_director/importers/catalog_files.py`, `src/video_director/product_folder_import.py`: 表格与 ZIP 导入使用同一尺寸解析器。
- Modify `src/video_director/web.py`: 四个入口收取结构化尺寸，新增原子审核提交。
- Modify `src/video_director/templates/products.html`, `src/video_director/templates/product_import.html`, `src/video_director/static/app.js`, `src/video_director/static/app.css`: 中文结构化审核和动态尺寸组件。
- Modify focused unit/integration tests under `tests/unit/` and `tests/integration/`.

### Task 1: 尺寸预设领域模型

**Files:**
- Create: `src/video_director/dimension_profiles.py`
- Test: `tests/unit/test_dimension_profiles.py`

**Interfaces:**
- Produces: `DimensionSelection`, `DIMENSION_PRESETS`, `parse_dimension_selection(data: Mapping[str, object]) -> DimensionSelection`
- Produces properties: `dimensions: ProductDimensions`, `labels: tuple[str, str, str]`, `summary: str`, `scale_constraint: str`

- [ ] **Step 1: Write failing preset and validation tests**

```python
@pytest.mark.parametrize(
    ("profile", "values", "labels", "expanded"),
    [
        ("standard", (10, 8, 5), ("长", "宽", "高"), (10, 8, 5)),
        ("round", (10, 5, None), ("直径", "直径", "高度"), (10, 10, 5)),
        ("cable", (200, 0.5, None), ("总长", "线径", "线径"), (200, 0.5, 0.5)),
        ("long_tool", (100, 25, 3), ("总长", "最大宽度", "最大厚度"), (100, 25, 3)),
    ],
)
def test_dimension_profiles_expand_values(profile, values, labels, expanded):
    selection = parse_dimension_selection({
        "dimension_profile": profile,
        "dimension_value_1": values[0], "dimension_value_2": values[1],
        "dimension_value_3": values[2], "dimension_unit": "cm",
        "dimension_notes": "",
    })
    assert selection.labels == labels
    assert (selection.dimensions.length, selection.dimensions.width, selection.dimensions.height) == expanded

def test_custom_rejects_duplicate_labels():
    with pytest.raises(ValueError, match="尺寸名称不能重复"):
        parse_dimension_selection({
            "dimension_profile": "custom", "dimension_label_1": "长度",
            "dimension_label_2": "长度", "dimension_label_3": "厚度",
            "dimension_value_1": 1, "dimension_value_2": 2,
            "dimension_value_3": 3, "dimension_unit": "cm",
        })
```

- [ ] **Step 2: Run tests and verify they fail because the module is absent**

Run: `pytest tests/unit/test_dimension_profiles.py -q`

Expected: collection error containing `No module named 'video_director.dimension_profiles'`.

- [ ] **Step 3: Implement the dimension model and every preset**

Implement an immutable `DimensionSelection` which normalizes `mm|cm`, rejects non-positive or non-finite values, supplies preset labels, expands `round` and `cable`, and requires three unique non-empty custom labels. Generate summaries such as `圆形产品：直径 10 cm，高度 5 cm` and append escaped user notes to `scale_constraint`.

- [ ] **Step 4: Run focused tests**

Run: `pytest tests/unit/test_dimension_profiles.py -q`

Expected: all tests pass.

- [ ] **Step 5: Commit**

```bash
git add src/video_director/dimension_profiles.py tests/unit/test_dimension_profiles.py
git commit -m "feat: add product dimension profiles"
```

### Task 2: 持久化尺寸配置并扩展快照

**Files:**
- Modify: `src/video_director/schema.sql`
- Modify: `src/video_director/db.py`
- Modify: `src/video_director/catalog.py`
- Modify: `src/video_director/repos.py`
- Test: `tests/integration/test_db.py`
- Test: `tests/integration/test_repositories.py`

**Interfaces:**
- Consumes: `DimensionSelection` from Task 1
- Produces: optional `CatalogRow.dimension_profile`, `dimension_labels`, `dimension_notes`
- Produces: `ProductRepository.set_dimension_selection(product_id: str, selection: DimensionSelection) -> None`
- Produces snapshot keys: `dimension_profile`, `dimension_labels`, `dimension_notes`, `dimension_summary`

- [ ] **Step 1: Add failing migration and repository tests**

```python
def test_product_migration_adds_dimension_profile(database):
    columns = {row["name"] for row in database.connection().execute("PRAGMA table_info(products)")}
    assert {"dimension_profile", "dimension_labels_json", "dimension_notes"} <= columns

def test_snapshot_contains_dimension_semantics(product_repo, confirmed_product):
    product_repo.set_dimension_selection(confirmed_product, parse_dimension_selection({
        "dimension_profile": "round", "dimension_value_1": 10,
        "dimension_value_2": 5, "dimension_unit": "cm",
    }))
    snapshot = product_repo.snapshot(confirmed_product)
    assert snapshot["dimension_profile"] == "round"
    assert snapshot["dimension_labels"] == ["直径", "直径", "高度"]
    assert "直径 10 cm" in snapshot["dimension_summary"]
```

- [ ] **Step 2: Run focused tests and confirm missing-column/key failures**

Run: `pytest tests/integration/test_db.py tests/integration/test_repositories.py -q`

Expected: failures mention missing `dimension_profile` or snapshot key.

- [ ] **Step 3: Add schema defaults, idempotent migration, repository reads/writes**

Add exact defaults `standard`, `[“长”,“宽”,“高”]`, and empty notes. Extend `CatalogRow` with backward-compatible defaults. Store labels with `json.dumps(..., ensure_ascii=False)` and derive `dimension_summary` by rehydrating `DimensionSelection` from stored rows.

- [ ] **Step 4: Run focused tests**

Run: `pytest tests/unit/test_catalog.py tests/integration/test_db.py tests/integration/test_repositories.py -q`

Expected: all tests pass.

- [ ] **Step 5: Commit**

```bash
git add src/video_director/schema.sql src/video_director/db.py src/video_director/catalog.py src/video_director/repos.py tests/unit/test_catalog.py tests/integration/test_db.py tests/integration/test_repositories.py
git commit -m "feat: persist dimension semantics"
```

### Task 3: 原子保存中文产品资料

**Files:**
- Create: `src/video_director/product_review.py`
- Modify: `src/video_director/repos.py`
- Modify: `src/video_director/web.py`
- Test: `tests/unit/test_product_review.py`
- Test: `tests/integration/test_web.py`

**Interfaces:**
- Consumes: `parse_dimension_selection`
- Produces: `parse_product_review(form: Mapping[str, object], current: ProductAnalysis) -> ProductReview`
- Produces: `ProductRepository.review_and_confirm(product_id: str, review: ProductReview) -> None`
- HTTP: `POST /products/{product_id}/confirm` accepts named form fields and returns 303 or Chinese 422

- [ ] **Step 1: Write failing parser, successful save, and rollback tests**

```python
def test_review_builds_chinese_scale_constraint(existing_analysis):
    review = parse_product_review(valid_review_form(profile="round"), existing_analysis)
    assert review.analysis.category == "不锈钢食品容器"
    assert review.analysis.scale_constraints == [
        "圆形产品：直径 10 cm，高度 5 cm；人物手持和场景比例必须遵守该尺寸。"
    ]

def test_invalid_review_does_not_partially_update(client, product_repo, product_id):
    before = product_repo.get(product_id)
    response = client.post(f"/products/{product_id}/confirm", data={"product_name": "新名称"})
    assert response.status_code == 422
    assert product_repo.get(product_id)["name"] == before["name"]
```

- [ ] **Step 2: Run focused tests and verify parser/repository method failures**

Run: `pytest tests/unit/test_product_review.py tests/integration/test_web.py -q`

Expected: failures identify absent `parse_product_review` and no atomic review method.

- [ ] **Step 3: Implement normalized line lists and one-transaction save**

Parse newline-separated fields with trim, empty removal, stable deduplication, and minimum-field checks. Always replace `scale_constraints` with `DimensionSelection.scale_constraint`. In one `BEGIN IMMEDIATE` transaction update product name, three standard values, profile, labels JSON, notes, analysis JSON, `status='confirmed'`, and timestamps; validate everything before opening the transaction.

- [ ] **Step 4: Run focused tests**

Run: `pytest tests/unit/test_product_review.py tests/integration/test_web.py -q`

Expected: all product review and rollback tests pass.

- [ ] **Step 5: Commit**

```bash
git add src/video_director/product_review.py src/video_director/repos.py src/video_director/web.py tests/unit/test_product_review.py tests/integration/test_web.py
git commit -m "feat: save structured product reviews atomically"
```

### Task 4: 改造产品库和单产品添加界面

**Files:**
- Modify: `src/video_director/templates/products.html`
- Modify: `src/video_director/static/app.js`
- Modify: `src/video_director/static/app.css`
- Modify: `src/video_director/web.py`
- Test: `tests/integration/test_web.py`

**Interfaces:**
- Consumes: `POST /products/{id}/confirm` fields from Task 3
- Produces: reusable markup contract `[data-dimension-profile]`, `[data-dimension-value]`, `[data-dimension-label]`, `[data-dimension-summary]`

- [ ] **Step 1: Add failing HTML contract tests**

```python
def test_products_page_uses_structured_chinese_review(client, analyzed_product):
    html = client.get("/products").text
    assert "产品资料与卖点" in html
    assert '产品类别' in html and '允许使用的卖点' in html
    assert 'name="analysis_json"' not in html
    assert "高级 JSON（仅读）" in html

def test_create_product_accepts_round_dimensions(client, image_file):
    response = client.post("/products", data={
        "name": "圆盒", "dimension_profile": "round",
        "dimension_value_1": "10", "dimension_value_2": "5",
        "dimension_unit": "cm",
    }, files={"images": image_file})
    assert response.status_code == 303
```

- [ ] **Step 2: Run the two tests and verify old raw-JSON/fixed-LWH markup fails**

Run: `pytest tests/integration/test_web.py -q -k 'structured_chinese_review or create_product_accepts_round'`

Expected: both tests fail on old markup/fields.

- [ ] **Step 3: Build the structured cards and reusable dimension controller**

Render basic information, appearance, selling-point restrictions, dimensions, and a collapsed read-only `<pre>` JSON block. Replace separate dimension-save form with the same review form. In JavaScript retain entered values when switching presets, hide only the unused third value for `round|cable`, require custom labels, and update a visible semantic summary before save.

- [ ] **Step 4: Run web tests and static checks**

Run: `pytest tests/integration/test_web.py -q && ruff check src/video_director/web.py tests/integration/test_web.py`

Expected: tests pass and Ruff prints `All checks passed!`.

- [ ] **Step 5: Commit**

```bash
git add src/video_director/templates/products.html src/video_director/static/app.js src/video_director/static/app.css src/video_director/web.py tests/integration/test_web.py
git commit -m "feat: add Chinese product review interface"
```

### Task 5: 统一 ZIP 与表格批量导入尺寸

**Files:**
- Modify: `src/video_director/product_folder_import.py`
- Modify: `src/video_director/importers/catalog_files.py`
- Modify: `src/video_director/templates/product_import.html`
- Modify: `src/video_director/web.py`
- Modify: `src/video_director/static/app.js`
- Test: `tests/integration/test_product_folder_import.py`
- Test: `tests/integration/test_catalog_import.py`

**Interfaces:**
- Consumes: `parse_dimension_selection`
- Produces spreadsheet columns: `尺寸类型`, `尺寸名称1`, `尺寸名称2`, `尺寸名称3`, `尺寸说明`
- Preserves old columns: `长度`, `宽度`, `高度`, `尺寸单位`

- [ ] **Step 1: Add failing compatibility and profile tests**

```python
def test_old_catalog_without_profile_defaults_to_standard():
    rows, issues = parse_catalog_file("old.csv", OLD_CSV, 100_000, 100)
    assert not issues
    assert rows[0].dimension_profile == "standard"
    assert rows[0].dimension_labels == ["长", "宽", "高"]

def test_round_catalog_expands_diameter_and_allows_blank_third_value():
    rows, issues = parse_catalog_file("round.csv", ROUND_CSV, 100_000, 100)
    assert not issues
    assert rows[0].dimensions.model_dump() == {
        "length": 10.0, "width": 10.0, "height": 5.0, "unit": "cm"
    }

def test_folder_import_persists_row_profile(product_folder_importer, round_edits):
    result = product_folder_importer.confirm(round_edits["session_id"], round_edits["rows"])
    product = product_repo.get(result.items[0]["product_id"])
    assert product["dimension_profile"] == "round"
```

- [ ] **Step 2: Run import tests and confirm missing profile support**

Run: `pytest tests/integration/test_catalog_import.py tests/integration/test_product_folder_import.py -q`

Expected: new profile assertions fail while legacy tests remain green.

- [ ] **Step 3: Route every import through the shared parser**

Extend both templates with the five new Chinese columns and a guidance sheet listing all eight enum values. Map blank profiles to `standard`; map old values to the shared `dimension_value_1..3` contract; allow the third value blank only for `round|cable`. In ZIP preview add a global profile/unit selector and row-level override, then persist the returned `DimensionSelection` with product creation.

- [ ] **Step 4: Run all import tests**

Run: `pytest tests/integration/test_catalog_import.py tests/integration/test_product_folder_import.py -q`

Expected: all tests pass, including old-template compatibility.

- [ ] **Step 5: Commit**

```bash
git add src/video_director/product_folder_import.py src/video_director/importers/catalog_files.py src/video_director/templates/product_import.html src/video_director/web.py src/video_director/static/app.js tests/integration/test_product_folder_import.py tests/integration/test_catalog_import.py
git commit -m "feat: support dimension profiles in product imports"
```

### Task 6: 将中文尺寸和卖点稳定传入生成链路

**Files:**
- Modify: `src/video_director/services.py`
- Modify: `src/video_director/compiler.py`
- Modify: `src/video_director/workflow.py`
- Test: `tests/unit/test_services.py`
- Test: `tests/unit/test_compiler.py`
- Test: `tests/integration/test_web.py`

**Interfaces:**
- Consumes snapshot keys from Task 2
- Produces Chinese analysis prompt requirements and semantic dimension lines in creative-plan, board, storyboard, and Seedance prompts

- [ ] **Step 1: Add failing prompt propagation tests**

```python
def test_product_analysis_prompt_requests_chinese_and_preserves_visible_brand(fake_openai, product):
    service.analyze(product["id"], product["image_paths"])
    prompt = fake_openai.last_input_text
    assert "默认使用简体中文" in prompt
    assert "品牌、型号和图片中可见文字保留原文" in prompt
    assert "圆形产品：直径 10 cm，高度 5 cm" in prompt

def test_seedance_prompt_contains_semantic_dimensions_and_confirmed_selling_points(run):
    prompt = compile_seedance_prompt(run)
    assert "总长 100 cm，最大宽度 25 cm，最大厚度 3 cm" in prompt
    assert "允许卖点：分离式上盖" in prompt
    assert "禁止宣称：不得声称完全密封" in prompt
```

- [ ] **Step 2: Run focused service/workflow tests and verify semantic lines are absent**

Run: `pytest tests/unit/test_services.py tests/unit/test_compiler.py tests/integration/test_web.py -q`

Expected: failures show old English analysis rules or numeric-only dimensions.

- [ ] **Step 3: Update prompts without adding model calls**

Require simplified Chinese for reviewable fields, preserve visible brand/model text, forbid unsupported selling points, and pass the profile summary plus `allowed_selling_points`/`forbidden_claims` through the existing creative-plan, board, storyboard, and Seedance prompt compilers. Continue attaching the existing board and original product image; do not introduce another stage.

- [ ] **Step 4: Run workflow tests**

Run: `pytest tests/unit/test_services.py tests/unit/test_compiler.py tests/integration/test_web.py -q`

Expected: all selected tests pass.

- [ ] **Step 5: Commit**

```bash
git add src/video_director/services.py src/video_director/compiler.py src/video_director/workflow.py tests/unit/test_services.py tests/unit/test_compiler.py tests/integration/test_web.py
git commit -m "feat: propagate semantic product dimensions"
```

### Task 7: 全量回归、界面验收与上线

**Files:**
- Modify only files required to correct regressions found by the commands below
- Verify: entire repository

**Interfaces:**
- Consumes all prior tasks
- Produces a clean main-branch-ready implementation with no paid API calls

- [ ] **Step 1: Run the complete automated suite**

Run: `pytest -q`

Expected: all tests pass; the existing explicitly skipped test may remain skipped.

- [ ] **Step 2: Run lint**

Run: `ruff check src tests`

Expected: `All checks passed!`.

- [ ] **Step 3: Start an isolated local server and perform offline page checks**

Run the project’s existing local start command on an unused port with a temporary SQLite/artifact directory. Open `/products` and `/products/import`; verify the Chinese review cards, all eight dimension choices, round/cable two-value behavior, custom three-label validation, read-only advanced JSON, and ZIP global/row override. Submit only local forms using fixture images; do not click “重新分析” or create a generation task.

- [ ] **Step 4: Verify database and new-task snapshot offline**

Create one round and one long-tool fixture product through repository/web tests, then assert stored profile/labels/notes, generated Chinese `scale_constraints`, and new snapshot fields. Confirm an old schema database migrates without changing its three numeric dimensions.

- [ ] **Step 5: Review the diff for accidental scope expansion**

Run: `git status --short && git diff --stat main...HEAD && git diff --check`

Expected: only planned source/test/docs files appear; `git diff --check` has no output. Preserve all pre-existing untracked user files.

- [ ] **Step 6: Commit final regression corrections**

```bash
git add src tests
git commit -m "test: verify structured product dimensions"
```

- [ ] **Step 7: Merge to main and restart the existing backend**

Use `superpowers:finishing-a-development-branch` to merge the reviewed worktree branch into `main`. Restart the project’s existing backend process, verify `GET http://127.0.0.1:8765/health` returns success, and report that only newly created tasks receive the new snapshot.
