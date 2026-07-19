# Batch Video Orchestration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn reviewed batch items into budget-checked, concurrency-limited, restart-safe existing video runs with pause/resume, retry, progress, and CSV export.

**Architecture:** A batch scheduler sits before the existing `RunRepository` and never changes its 10-stage semantics. SQLite transactions bind each selected `batch_item` to at most one run; the scheduler fills available global and per-batch slots, while existing Worker leases and provider idempotency continue to execute each run safely.

**Tech Stack:** Python 3.12, FastAPI, SQLite, existing Worker/RunRepository, pytest, Ruff.

## Global Constraints

- Existing 15-second, 10-stage workflow, ¥5 per-run profile, leases, retries, and `submission_unknown` semantics remain unchanged.
- A batch has at most 200 items and default concurrency `2`; global active run concurrency also defaults to `2`.
- Only reviewed/auto-matched items whose concrete SKU is confirmed and has at least one image may be selected.
- Start recalculates current estimated cost server-side; selected count × estimate must not exceed the supplied batch budget.
- `batch_items.run_id` is unique and immutable after binding; repeated start/retry cannot create duplicate paid runs.
- Pause prevents new run creation but does not cancel already submitted or active provider work.
- `submission_unknown` is never automatically retried.
- CSV export is UTF-8 with BOM and contains source, SKU, match, run, stage/error, cost estimate, and final video URL.
- Tests use existing fake providers and never submit paid requests.

---

### Task 1: Extend Batch Scheduling Schema and Contracts

**Files:** Modify `src/video_director/schema.sql`, `src/video_director/db.py`, `src/video_director/batches.py`, `src/video_director/batch_repos.py`; create `tests/unit/test_batch_orchestration_schema.py`.

- [ ] Write RED tests for additive migration, unique `run_id`, legal batch states, selected flags, and idempotent binding.
- [ ] Add batch columns `estimated_cost_per_item`, `estimated_total_cost`, `budget_limit`, `concurrency_limit DEFAULT 2`, `started_at`, `paused_at`, `completed_at`; add item columns `selected`, `generation_status`, `run_id UNIQUE`, `generation_error_code`, `generation_error_message`.
- [ ] Implement `select_items`, `bind_run`, `set_batch_state`, and status aggregation transactions.
- [ ] Run schema/catalog regressions and Ruff; commit `feat: add batch scheduling state`.

### Task 2: Validate Eligibility and Batch Budgets

**Files:** Create `src/video_director/batch_budget.py`, `tests/unit/test_batch_budget.py`; modify `src/video_director/config.py`, `.env.example`.

- [ ] Write RED tests for missing image, unconfirmed SKU, non-ready match, empty selection, current per-run budget profile, exact total calculation, and budget rejection.
- [ ] Add `global_batch_concurrency=2` (`ge=1, le=16`) and `default_batch_concurrency=2` (`ge=1, le=16`).
- [ ] Implement `BatchBudgetService.preview(batch_id, item_ids) -> BatchStartPreview` and `confirm(..., budget_limit)`, using `Settings.assert_budget_profile()` and `estimated_run_cost_cny`.
- [ ] Run focused/foundation tests and Ruff; commit `feat: validate batch video budgets`.

### Task 3: Create Runs Idempotently Under Concurrency Limits

**Files:** Create `src/video_director/batch_scheduler.py`, `tests/integration/test_batch_scheduler.py`; modify `src/video_director/batch_repos.py`, `src/video_director/repos.py`, `src/video_director/web.py`.

- [ ] Write RED tests for default global/batch limit 2, two scheduler instances racing, repeated ticks, paused batches, and restart with existing bindings.
- [ ] Implement one SQLite transaction that claims eligible unbound items, creates existing runs/stages, and binds `run_id`; count `queued`/`running` runs globally before filling slots.
- [ ] Preserve `product_snapshot_json` at bind time and never create a run for an invalid item.
- [ ] Run scheduler/workflow tests and Ruff; commit `feat: schedule batch video runs`.

### Task 4: Reconcile Progress, Pause/Resume, and Safe Retry

**Files:** Modify `src/video_director/batch_scheduler.py`, `src/video_director/batch_repos.py`; create `tests/integration/test_batch_recovery.py`.

- [ ] Write RED tests mapping run terminal states to items/batches, pause behavior, resume filling slots, failed-item retry, and explicit rejection of automatic `submission_unknown` retry.
- [ ] Implement `reconcile()`, `pause()`, `resume()`, and `retry_failed_item()`; retries use existing `RunRepository.manual_retry()` on the same run.
- [ ] Recompute batch `completed`, `partially_failed`, or `failed` without rolling back successful items.
- [ ] Run recovery/workflow tests and Ruff; commit `feat: recover batch video scheduling`.

### Task 5: Add Start Confirmation, Results, and CSV Export UI

**Files:** Modify `src/video_director/web.py`, `src/video_director/templates/batch_review.html`, `src/video_director/templates/base.html`, `src/video_director/static/app.css`; create `src/video_director/templates/batch_result.html`, `tests/integration/test_batch_orchestration_web.py`.

- [ ] Write RED route tests for selected/all preview, server-side budget confirmation, start, pause/resume, retry, result progress, existing run links, and UTF-8 BOM CSV.
- [ ] Add preview/confirm endpoints that display selected count, estimated per-item/total cost, budget limit, concurrency, and mandatory second submit.
- [ ] Add result page and export with no secret/provider request data.
- [ ] Run Web/scheduler/workflow tests and Ruff; commit `feat: add batch generation controls`.

### Task 6: Integrate Scheduler Loop and Complete Fault Verification

**Files:** Modify `src/video_director/cli.py`, `src/video_director/web.py`, `README.md`; create `tests/integration/test_batch_faults.py`.

- [ ] Write RED tests for scheduler tick before worker tick, database restart recovery, duplicate HTTP submissions, one item failure not blocking siblings, and global limit shared across batches.
- [ ] Run scheduler reconciliation/fill from the existing worker loop without changing stage claim semantics; expose a one-shot CLI tick for operations and tests.
- [ ] Document budget semantics, pause limitations, retry safety, CSV export, and restart behavior.
- [ ] Run `ruff check src tests`, `pytest -q`, `video-director doctor`, `git status --short`, and `git diff --check`.
- [ ] Commit `feat: complete batch video orchestration` only after fresh full verification.

## Completion Boundary

This plan completes the confirmed first release: product catalog import, brief parsing and SKU review, selected/all budgeted launch, concurrency 2, pause/resume, safe retry, results, and CSV export. Automatic TikTok publication remains out of scope.
