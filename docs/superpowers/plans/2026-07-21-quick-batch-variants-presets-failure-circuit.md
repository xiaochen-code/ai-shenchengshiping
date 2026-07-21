# Quick Batch Variants, Character/Scene Presets, and Failure Circuit Implementation Plan
> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让单条生成和快速批量生成接收人物与固定场景，支持每个产品生成 1–10 个独立视频，并在连续 3 个视频失败时自动暂停批次且保留可定位原因。

**Architecture:** 保持现有 `runs → stages` 工作流不变，把每个视频变体展开为独立 `batch_item + run`。人物、场景以 run 快照进入所有提示词编译阶段；成功后才写入通用预设库。失败熔断由 `BatchScheduler.reconcile()` 基于首次终态转换幂等计数。

**Tech Stack:** Python 3.12、FastAPI、SQLite、Pydantic、Jinja2、pytest、原生 JavaScript/CSS。

## Global Constraints

- 不改变当前模型链：GPT-5.6 Luna 文本、`gpt-image-2` 视觉画板、Seedance 2.0 Mini 视频。
- 数量范围 1–10；总视频任务不得超过 `settings.batch_max_items`（当前 200）。
- `submission_unknown` 视为失败且绝不自动重试；失败任务不阻塞后续任务。
- 人物和场景仅在 run 成功为 `completed` 或 `completed_with_warnings` 后保存为预设。
- 数据库迁移只做 additive migration；不删除或重建用户数据。
- 测试不得调用付费模型；浏览器验收覆盖桌面和 390px。

---

## Task 1: Add persistence contracts and additive migrations

**Files:**
- Modify: `src/video_director/schema.sql`
- Modify: `src/video_director/db.py`
- Modify: `src/video_director/repos.py`
- Create: `src/video_director/prompt_presets.py`
- Test: `tests/unit/test_batch_orchestration_schema.py`
- Create: `tests/unit/test_prompt_presets.py`

- [ ] **Step 1: Write failing schema tests**

```python
def test_variant_prompt_and_circuit_columns_exist(local_system):
    with local_system.services.db.connect() as connection:
        run_columns = {row[1] for row in connection.execute("PRAGMA table_info(runs)")}
        batch_columns = {row[1] for row in connection.execute("PRAGMA table_info(batches)")}
        item_columns = {row[1] for row in connection.execute("PRAGMA table_info(batch_items)")}
    assert {"character_prompt", "fixed_scene_prompt"} <= run_columns
    assert {"consecutive_failure_count", "auto_paused_at", "auto_pause_reason"} <= batch_columns
    assert "terminal_counted_at" in item_columns

def test_prompt_preset_soft_delete_allows_recreation(local_system):
    repo = PromptPresetRepository(local_system.services.db)
    first = repo.remember("character", "主角", " 穆斯林卡通女性 ")
    assert repo.remember("character", "重复", "穆斯林卡通女性") == first
    repo.delete(first)
    assert repo.remember("character", "主角 2", "穆斯林卡通女性") != first
```

- [ ] **Step 2: Run RED tests**

Run: `pytest tests/unit/test_batch_orchestration_schema.py tests/unit/test_prompt_presets.py -q`

Expected: FAIL because the new columns, table, and repository do not exist.

- [ ] **Step 3: Implement the minimal schema and repository**

Add `prompt_presets(id, kind, label, value, value_sha256, created_at, last_used_at, deleted_at)`, an active partial unique index on `(kind, value_sha256)`, and the specified run/batch/item columns. Extend `Database.migrate()` with `_migrate_generation_controls()` that checks `PRAGMA table_info` before each `ALTER TABLE`.

Implement this stable interface:

```python
PresetKind = Literal["character", "scene"]

class PromptPresetRepository:
    def list_active(self, kind: PresetKind) -> list[dict[str, object]]: ...
    def remember(self, kind: PresetKind, label: str, value: str) -> str: ...
    def delete(self, preset_id: str) -> None: ...
```

Normalize with `value.strip()`, reject blank values, hash UTF-8 text with SHA-256, and update `last_used_at` when an active duplicate is remembered.

- [ ] **Step 4: Extend run creation snapshots**

Add keyword-only arguments to both `RunRepository.create()` and `create_in_transaction()`:

```python
character_prompt: str = "",
fixed_scene_prompt: str = "",
```

Store trimmed values in `runs`; preserve all current call sites through defaults.

- [ ] **Step 5: Run GREEN tests**

Run: `pytest tests/unit/test_batch_orchestration_schema.py tests/unit/test_prompt_presets.py tests/integration/test_workflow.py -q`

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add src/video_director/schema.sql src/video_director/db.py src/video_director/repos.py src/video_director/prompt_presets.py tests/unit/test_batch_orchestration_schema.py tests/unit/test_prompt_presets.py
git commit -m "feat: add generation prompt and circuit persistence"
```

## Task 2: Expand quick batches into independent per-product variants

**Files:**
- Modify: `src/video_director/quick_batch.py`
- Modify: `src/video_director/batches.py`
- Modify: `src/video_director/web.py`
- Test: `tests/unit/test_quick_batch.py`
- Test: `tests/integration/test_quick_batch_service.py`
- Test: `tests/integration/test_quick_batch_web.py`

- [ ] **Step 1: Write failing service tests**

```python
def test_start_expands_product_quantities_into_independent_runs(local_system):
    product_id = local_system.create_confirmed_product()
    service = quick_service(local_system)
    batch_id = service.start(
        [product_id], "", {},
        3 * local_system.services.settings.estimated_run_cost_cny, 2,
        default_variant_count=3, per_product_variant_counts={},
        global_character_prompt="穆斯林卡通女性",
        global_fixed_scene_prompt="明亮客厅",
        per_product_character_prompts={}, per_product_fixed_scene_prompts={},
        start_key="three-variants",
    )
    items = local_system.services.batches.list_items(batch_id)
    assert len(items) == 3
    briefs = [NormalizedBrief.model_validate_json(str(item["normalized_json"])) for item in items]
    assert [brief.raw_fields["variant_index"] for brief in briefs] == [1, 2, 3]
    assert all(brief.raw_fields["variant_count"] == 3 for brief in briefs)
```

Also test: default and override bounds, expanded total > 200 rejection, cost from video total, fixed-scene variation directive, and same `start_key` with changed quantity/prompt rejected without writes.

- [ ] **Step 2: Run RED tests**

Run: `pytest tests/unit/test_quick_batch.py tests/integration/test_quick_batch_service.py -q`

Expected: FAIL on missing arguments and one-item-per-product behavior.

- [ ] **Step 3: Implement preview and start expansion**

Extend `QuickBatchPreview` with `product_count`, `video_count`, and resolved quantities. Extend `preview()` and `start()` with the arguments used by the test. Resolve each product using:

```python
count = per_product_variant_counts.get(product.id, default_variant_count)
character = per_product_character_prompts.get(product.id, "").strip() or global_character_prompt.strip()
scene = per_product_fixed_scene_prompts.get(product.id, "").strip() or global_fixed_scene_prompt.strip()
```

For every `variant_index in range(1, count + 1)`, create a unique item with `source_locator=f"{sku_or_name} · 变体 {variant_index}/{count}"`, raw fields for product/variant metadata, and an independent waiting run. Add a compact creative directive that varies hook/action/camera; when scene is fixed, preserve the main environment while varying subarea/composition/action/camera.

- [ ] **Step 4: Include all new controls in idempotency hashing**

Canonical JSON must include default count, sorted per-product counts, global/per-product character prompts, and global/per-product scene prompts. Preserve product selection order and normalized trimmed text.

- [ ] **Step 5: Update web parsing and validation tests**

Accept form fields `default_variant_count`, `variant_count__{id}`, `global_character_prompt`, `character_prompt__{id}`, `global_fixed_scene_prompt`, and `fixed_scene_prompt__{id}`. Return 422 with a Chinese reason for invalid values; keep the start key behavior unchanged.

- [ ] **Step 6: Run GREEN tests**

Run: `pytest tests/unit/test_quick_batch.py tests/integration/test_quick_batch_service.py tests/integration/test_quick_batch_web.py -q`

Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add src/video_director/quick_batch.py src/video_director/batches.py src/video_director/web.py tests/unit/test_quick_batch.py tests/integration/test_quick_batch_service.py tests/integration/test_quick_batch_web.py
git commit -m "feat: generate multiple variants per batch product"
```

## Task 3: Propagate character and fixed scene through the generation chain

**Files:**
- Modify: `src/video_director/compiler.py`
- Modify: `src/video_director/workflow.py`
- Modify: `src/video_director/web.py`
- Modify: `src/video_director/templates/run_new.html`
- Test: `tests/unit/test_compiler.py`
- Test: `tests/integration/test_workflow.py`
- Test: `tests/integration/test_web.py`

- [ ] **Step 1: Write failing prompt propagation tests**

```python
def test_compiled_prompts_include_character_and_scene_snapshots():
    prompt = compile_creative_plan_prompt(
        snapshot, "突出便携", character_prompt="穆斯林卡通女性",
        fixed_scene_prompt="明亮客厅",
    )
    assert "人物设定：穆斯林卡通女性" in prompt
    assert "固定场景：明亮客厅" in prompt
```

Add workflow assertions that the same snapshots reach creative plan, `gpt-image-2` visual board, storyboard, and final Seedance submission prompt. Use fake providers only.

- [ ] **Step 2: Run RED tests**

Run: `pytest tests/unit/test_compiler.py tests/integration/test_workflow.py -q`

Expected: FAIL because compiler functions only accept creative preference.

- [ ] **Step 3: Add explicit prompt sections**

Thread `character_prompt` and `fixed_scene_prompt` from the claimed run into compiler functions. Empty values omit their sections. Non-empty values add labeled, bounded sections and instruct downstream stages to preserve identity and the main environment without inventing product facts.

- [ ] **Step 4: Add the single-generation controls**

Update `/runs/new` GET to load active character and scene presets and POST to accept `character_prompt` and `fixed_scene_prompt`. The UI uses a select-or-type combobox pattern; leaving both blank retains automatic defaults.

- [ ] **Step 5: Run GREEN tests**

Run: `pytest tests/unit/test_compiler.py tests/integration/test_workflow.py tests/integration/test_web.py -q`

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add src/video_director/compiler.py src/video_director/workflow.py src/video_director/web.py src/video_director/templates/run_new.html tests/unit/test_compiler.py tests/integration/test_workflow.py tests/integration/test_web.py
git commit -m "feat: pass character and scene through generation"
```

## Task 4: Save successful prompts as reusable presets

**Files:**
- Modify: `src/video_director/workflow.py`
- Modify: `src/video_director/web.py`
- Modify: `src/video_director/templates/run_new.html`
- Modify: `src/video_director/templates/quick_batch_confirm.html`
- Test: `tests/integration/test_workflow.py`
- Test: `tests/integration/test_web.py`

- [ ] **Step 1: Write failing lifecycle tests**

Test that failed and `submission_unknown` runs create no presets; `completed` and `completed_with_warnings` remember both non-empty snapshots exactly once. Test soft-delete endpoints and that old run snapshots remain unchanged.

- [ ] **Step 2: Run RED tests**

Run: `pytest tests/integration/test_workflow.py tests/integration/test_web.py -q`

Expected: FAIL because completion does not remember presets.

- [ ] **Step 3: Remember presets only at successful terminalization**

At the single code path that marks a run successful, call `PromptPresetRepository.remember()` for non-empty character and scene snapshots in the same local transaction where practical. Never save on task creation or provider submission.

- [ ] **Step 4: Expose preset deletion safely**

Add POST `/prompt-presets/{preset_id}/delete` with a validated `return_to` restricted to `/runs/new` or `/batches/quick/confirm`. Render the approved predefined “穆斯林卡通女性” option with its full respectful prompt as a built-in choice, not as an automatically persisted database row.

- [ ] **Step 5: Run GREEN tests and commit**

Run: `pytest tests/integration/test_workflow.py tests/integration/test_web.py -q`

```bash
git add src/video_director/workflow.py src/video_director/web.py src/video_director/templates/run_new.html src/video_director/templates/quick_batch_confirm.html tests/integration/test_workflow.py tests/integration/test_web.py
git commit -m "feat: remember successful character and scene presets"
```

## Task 5: Add per-item failure isolation and the three-failure circuit breaker

**Files:**
- Modify: `src/video_director/batch_scheduler.py`
- Modify: `src/video_director/batch_repos.py`
- Modify: `src/video_director/web.py`
- Test: `tests/integration/test_batch_scheduler.py`
- Test: `tests/integration/test_batch_recovery.py`
- Test: `tests/integration/test_batch_orchestration_web.py`

- [ ] **Step 1: Write failing reconciliation tests**

```python
def test_three_consecutive_failures_auto_pause_and_do_not_double_count(local_system):
    batch_id, run_ids = make_waiting_quick_batch(local_system, count=5)
    for run_id in run_ids[:3]:
        mark_run_failed(local_system, run_id, stage="generate_visual_board")
        local_system.services.batch_scheduler.reconcile()
        local_system.services.batch_scheduler.reconcile()
    batch = local_system.services.batches.get(batch_id)
    assert batch["status"] == "paused"
    assert batch["consecutive_failure_count"] == 3
    assert batch["auto_pause_reason"]
```

Also test success resets the counter, active queued/running jobs continue, waiting jobs do not activate while auto-paused, manual pause does not reset, and “检查后继续批次” resets then schedules waiting work.

- [ ] **Step 2: Run RED tests**

Run: `pytest tests/integration/test_batch_scheduler.py tests/integration/test_batch_recovery.py -q`

Expected: FAIL because terminal transitions are not counted.

- [ ] **Step 3: Implement idempotent terminal counting**

In `reconcile()`, select stage/error context and update each terminal item only when `terminal_counted_at IS NULL`. Set the timestamp atomically. Success sets `consecutive_failure_count=0`; failure or `submission_unknown` increments it. At 3, set `status='paused'`, `auto_paused_at`, `paused_at`, and a human-readable `auto_pause_reason`. Do not cancel already active runs.

- [ ] **Step 4: Implement explicit circuit resume**

Add `resume_after_failures(batch_id)` that requires an auto-paused batch, clears count and auto-pause fields, changes status to running, and calls `tick()`. Keep the existing manual resume semantics separate.

- [ ] **Step 5: Verify failure isolation**

Ensure a terminal failed item frees a concurrency slot and the next waiting run starts on the following scheduler tick. Preserve manual retry; never auto-retry `submission_unknown`.

- [ ] **Step 6: Run GREEN tests and commit**

Run: `pytest tests/integration/test_batch_scheduler.py tests/integration/test_batch_recovery.py tests/integration/test_batch_orchestration_web.py -q`

```bash
git add src/video_director/batch_scheduler.py src/video_director/batch_repos.py src/video_director/web.py tests/integration/test_batch_scheduler.py tests/integration/test_batch_recovery.py tests/integration/test_batch_orchestration_web.py
git commit -m "feat: pause batches after three consecutive failures"
```

## Task 6: Finish batch/single UI, result details, and CSV

**Files:**
- Modify: `src/video_director/templates/quick_batch_confirm.html`
- Modify: `src/video_director/templates/batch_result.html`
- Modify: `src/video_director/templates/run_new.html`
- Modify: `src/video_director/static/app.css`
- Modify: `src/video_director/static/app.js`
- Modify: `src/video_director/web.py`
- Test: `tests/integration/test_quick_batch_web.py`
- Test: `tests/integration/test_batch_orchestration_web.py`

- [ ] **Step 1: Write failing page and CSV assertions**

Assert labels for product count/video count, global and per-product quantities, person/scene overrides, live total price, variant `i/N`, failed stage/reason, last three failures, and the circuit-resume button. Assert CSV includes `variant_index`, `variant_count`, `failure_stage`, and `failure_reason`.

- [ ] **Step 2: Run RED tests**

Run: `pytest tests/integration/test_quick_batch_web.py tests/integration/test_batch_orchestration_web.py -q`

Expected: FAIL on missing controls and columns.

- [ ] **Step 3: Implement the approved interface**

Use collapsed per-product override panels. Show “已选产品 N 个 / 将生成 M 条视频”, cost `M × estimated_run_cost_cny`, and keep concurrency clearly labeled as simultaneous jobs, not video count. Display waiting/completed/failed/active counts and the latest three failure cards.

- [ ] **Step 4: Add responsive behavior**

At 390px, stack inputs and summary cards, keep labels visible, make tables horizontally scrollable, and preserve a full-width primary submit button. No new visual system; reuse current spacing, radius, border, purple accent, and typography tokens.

- [ ] **Step 5: Run complete verification**

Run: `pytest -q`

Expected: all tests pass with only the already-known Starlette warning.

Run: `rg -n "TODO|FIXME|placeholder|pass #|NotImplemented" src/video_director tests`

Expected: no newly introduced placeholder implementation.

Use the local browser against `127.0.0.1:8765` to verify `/batches/quick/confirm`, `/runs/new`, and a result page at desktop and 390px. Do not submit a paid generation.

- [ ] **Step 6: Commit**

```bash
git add src/video_director/templates/quick_batch_confirm.html src/video_director/templates/batch_result.html src/video_director/templates/run_new.html src/video_director/static/app.css src/video_director/static/app.js src/video_director/web.py tests/integration/test_quick_batch_web.py tests/integration/test_batch_orchestration_web.py
git commit -m "feat: complete batch variant and prompt controls"
```

## Final Spec-Coverage Review

- [ ] Confirm quantity defaults, overrides, 1–10 bounds, 200-task ceiling, cost math, and idempotency coverage.
- [ ] Confirm character/scene precedence and propagation through all four generation layers.
- [ ] Confirm presets are saved only after successful terminal states and can be soft-deleted.
- [ ] Confirm failed items expose exact stage/reason, release slots, and do not block later items.
- [ ] Confirm three consecutive failures pause only new scheduling and explicit continue resets the circuit.
- [ ] Confirm existing one-video behavior remains identical when all new fields are blank/default 1.
