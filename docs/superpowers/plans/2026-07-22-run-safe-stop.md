# 视频生成任务安全停止 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 为正在生成的单条视频任务提供安全停止按钮，并保证已停止任务不会被并发 Worker 继续推进。

**Architecture:** `RunRepository.cancel()` 在单个 SQLite 事务内标记任务和所有未完成阶段为 `cancelled`。`complete_stage()` 增加并发门禁，外部请求即使在停止后返回也不激活下一阶段；FastAPI 路由和 Jinja 页面只负责提交与呈现。

**Tech Stack:** Python 3.12, FastAPI, SQLite, Jinja2, pytest, Ruff

## Global Constraints

- 不终止 Worker 进程，不影响其他任务。
- 不删除已生成的本地产物。
- 如果 Seedance 已提交，页面明确说明平台侧任务可能继续运行和计费。
- 已完成、已失败、提交状态未知或已停止任务拒绝再次停止。

---

### Task 1: 任务取消状态与并发门禁

**Files:**
- Modify: `src/video_director/repos.py`
- Test: `tests/unit/test_foundation.py`

**Interfaces:**
- Produces: `RunRepository.cancel(run_id: str) -> None`
- Changes: `RunRepository.complete_stage(run_id, stage)` preserves `cancelled` and never activates a next stage

- [ ] **Step 1: Write failing repository tests**

```python
def test_cancel_marks_run_and_unfinished_stages_cancelled(system):
    run_id = system.create_run(system.create_confirmed_product())
    system.runs.cancel(run_id)
    assert system.runs.get(run_id)["status"] == "cancelled"
    assert {s["status"] for s in system.runs.list_stages(run_id)} == {"cancelled"}

def test_stage_completion_after_cancel_does_not_advance(system):
    run_id = system.create_run(system.create_confirmed_product())
    system.runs.cancel(run_id)
    system.runs.complete_stage(run_id, "prepare_input")
    stages = {s["stage_name"]: s["status"] for s in system.runs.list_stages(run_id)}
    assert stages["prepare_input"] == "cancelled"
    assert stages["generate_creative_plan"] == "cancelled"
```

- [ ] **Step 2: Run tests and verify missing method failure**

Run: `PYTHONPATH=src .venv/bin/pytest tests/unit/test_foundation.py -q -k 'cancel or completion_after_cancel'`

Expected: failure containing `RunRepository has no attribute cancel`.

- [ ] **Step 3: Implement the atomic cancellation and completion guard**

`cancel()` checks the current run status inside `BEGIN IMMEDIATE`, updates `runs.status='cancelled'`, clears errors, stores `completed_at=now()`, and changes `pending|waiting|running` stages to `cancelled` while clearing leases. `complete_stage()` returns immediately when the freshly read run status is `cancelled`, without changing any stage or activating the next stage.

- [ ] **Step 4: Run focused repository tests**

Run: `PYTHONPATH=src .venv/bin/pytest tests/unit/test_foundation.py -q`

Expected: all tests pass.

- [ ] **Step 5: Commit**

```bash
git add src/video_director/repos.py tests/unit/test_foundation.py
git commit -m "feat: safely cancel video runs"
```

### Task 2: 停止接口与详情页按钮

**Files:**
- Modify: `src/video_director/web.py`
- Modify: `src/video_director/templates/run_detail.html`
- Modify: `src/video_director/static/app.css`
- Test: `tests/integration/test_web.py`

**Interfaces:**
- Consumes: `RunRepository.cancel()` from Task 1
- Produces: `POST /runs/{run_id}/cancel`
- Produces status label: `cancelled -> 已停止`

- [ ] **Step 1: Write failing web tests**

```python
def test_running_run_can_be_stopped_from_detail_page(app_services):
    run_id = create_running_run(app_services)
    page = client.get(f"/runs/{run_id}")
    assert f'action="/runs/{run_id}/cancel"' in page.text
    assert "停止生成" in page.text
    response = client.post(f"/runs/{run_id}/cancel", follow_redirects=False)
    assert response.status_code == 303
    assert app_services.runs.get(run_id)["status"] == "cancelled"

def test_cancelled_page_stops_refreshing_and_shows_warning(app_services):
    run_id = create_cancelled_run(app_services)
    page = client.get(f"/runs/{run_id}")
    assert "已停止" in page.text
    assert 'http-equiv="refresh"' not in page.text
    assert "平台侧可能仍继续运行和计费" in page.text
```

- [ ] **Step 2: Run web tests and verify route/markup failures**

Run: `PYTHONPATH=src .venv/bin/pytest tests/integration/test_web.py -q -k 'stopped or cancelled'`

Expected: failures show 404 route or missing stop button.

- [ ] **Step 3: Implement route and page states**

Add `cancelled` to `STATUS_LABELS`, add a POST route which maps invalid status to HTTP 409, render a danger button only for `queued|waiting|running`, and use browser confirmation text containing the Seedance billing limitation. Render cancelled stages as `已停止`, replace the waiting animation with a stopped message, and keep the existing refresh condition unchanged so `cancelled` never refreshes.

- [ ] **Step 4: Run full verification**

Run: `PYTHONPATH=src .venv/bin/pytest -q && .venv/bin/ruff check src tests && git diff --check`

Expected: all tests pass, Ruff prints `All checks passed!`, and diff check has no output.

- [ ] **Step 5: Commit and restart**

```bash
git add src/video_director/web.py src/video_director/templates/run_detail.html src/video_director/static/app.css tests/integration/test_web.py
git commit -m "feat: add stop generation control"
```

Restart `scripts/run.command`, verify `/runs/{run_id}` returns HTTP 200, and do not trigger any paid model request during verification.
