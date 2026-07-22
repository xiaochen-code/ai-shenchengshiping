# 待下载剪辑与北京时间 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 为每条生成任务增加持久化“待剪辑”标记，在成功下载成片时自动清除，并将任务创建时间按北京时间显示。

**Architecture:** 在 `runs` 表上使用可空时间字段保存标记，由 `RunRepository` 提供幂等设置和清除接口。预览与下载拆分为两条 HTTP 路由，只有下载路由会清标记；时间保持 UTC 存储，在 Web 展示层转换为 `Asia/Shanghai`。

**Tech Stack:** Python 3.12、FastAPI、SQLite、Jinja2、Pytest、原生 HTML/CSS。

## Global Constraints

- 单条和批量任务都使用同一个 `runs` 字段与接口。
- 播放器请求不得清除标记。
- 只有成片文件存在时，下载路由才清除标记。
- 数据库保持 UTC ISO 8601 存储，页面显示为 `YYYY-MM-DD HH:MM` 北京时间。
- 迁移必须兼容旧数据库并可重复执行。

---

### Task 1: 数据库字段与任务标记仓库接口

**Files:**
- Modify: `src/video_director/schema.sql`
- Modify: `src/video_director/db.py`
- Modify: `src/video_director/repos.py`
- Test: `tests/unit/test_batch_orchestration_schema.py`
- Test: `tests/unit/test_foundation.py`

**Interfaces:**
- Produces: `RunRepository.mark_edit_later(run_id: str) -> None`
- Produces: `RunRepository.clear_edit_later(run_id: str) -> None`
- Produces: `runs.edit_later_at: TEXT | NULL`

- [ ] **Step 1: Write failing schema and repository tests**

```python
def test_run_edit_later_column_exists(local_system) -> None:
    with local_system.services.db.connect() as connection:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(runs)")}
    assert "edit_later_at" in columns


def test_completed_run_can_be_marked_and_cleared(local_system) -> None:
    run_id = local_system.create_run()
    with local_system.services.db.transaction() as connection:
        connection.execute("UPDATE runs SET status='completed' WHERE id=?", (run_id,))
    local_system.runs.mark_edit_later(run_id)
    assert local_system.runs.get(run_id)["edit_later_at"] is not None
    local_system.runs.clear_edit_later(run_id)
    assert local_system.runs.get(run_id)["edit_later_at"] is None
```

- [ ] **Step 2: Run tests and verify RED**

Run: `PYTHONPATH=src .venv/bin/pytest tests/unit/test_batch_orchestration_schema.py::test_run_edit_later_column_exists tests/unit/test_foundation.py::test_completed_run_can_be_marked_and_cleared -q`

Expected: FAIL because the column and repository methods do not exist.

- [ ] **Step 3: Add the nullable column and migration**

Add `edit_later_at TEXT` to the `runs` table in `schema.sql`, and add it to the `runs` additions in `Database._migrate_generation_controls`:

```python
"runs": {
    "character_prompt": "TEXT NOT NULL DEFAULT ''",
    "fixed_scene_prompt": "TEXT NOT NULL DEFAULT ''",
    "edit_later_at": "TEXT",
},
```

- [ ] **Step 4: Add minimal repository methods**

```python
def mark_edit_later(self, run_id: str) -> None:
    with self.db.transaction() as connection:
        run = connection.execute("SELECT status FROM runs WHERE id=?", (run_id,)).fetchone()
        if run is None:
            raise ValueError("run not found")
        if run["status"] not in {"completed", "completed_with_warnings"}:
            raise ValueError("run has no completed video")
        connection.execute(
            "UPDATE runs SET edit_later_at=COALESCE(edit_later_at, ?) WHERE id=?",
            (now(), run_id),
        )

def clear_edit_later(self, run_id: str) -> None:
    with self.db.transaction() as connection:
        changed = connection.execute(
            "UPDATE runs SET edit_later_at=NULL WHERE id=?", (run_id,)
        ).rowcount
    if changed != 1:
        raise ValueError("run not found")
```

- [ ] **Step 5: Run tests and verify GREEN**

Run: `PYTHONPATH=src .venv/bin/pytest tests/unit/test_batch_orchestration_schema.py tests/unit/test_foundation.py -q`

Expected: PASS.

- [ ] **Step 6: Commit task**

```bash
git add src/video_director/schema.sql src/video_director/db.py src/video_director/repos.py tests/unit/test_batch_orchestration_schema.py tests/unit/test_foundation.py
git commit -m "feat: persist edit-later task markers"
```

### Task 2: 北京时间格式化

**Files:**
- Modify: `src/video_director/web.py`
- Modify: `src/video_director/templates/runs.html`
- Modify: `src/video_director/templates/run_detail.html`
- Test: `tests/integration/test_web.py`

**Interfaces:**
- Produces: `format_beijing_time(value: object) -> str`
- Consumes: UTC ISO values from `runs.created_at`

- [ ] **Step 1: Write a failing cross-day formatting test**

```python
def test_run_pages_display_creation_time_in_beijing_timezone(app_services) -> None:
    client = TestClient(create_app(app_services))
    product_id = app_services.create_confirmed_product("Time Cup", [png()])
    run_id = app_services.runs.create(product_id, app_services.products.snapshot(product_id), "")
    with app_services.db.transaction() as connection:
        connection.execute(
            "UPDATE runs SET created_at='2026-07-22T18:30:00+00:00' WHERE id=?", (run_id,)
        )
    assert "2026-07-23 02:30" in client.get("/runs").text
    assert "2026-07-23 02:30" in client.get(f"/runs/{run_id}").text
```

- [ ] **Step 2: Run test and verify RED**

Run: `PYTHONPATH=src .venv/bin/pytest tests/integration/test_web.py::test_run_pages_display_creation_time_in_beijing_timezone -q`

Expected: FAIL because templates currently display the raw UTC substring.

- [ ] **Step 3: Implement one timezone formatter and pass formatted values to templates**

```python
from zoneinfo import ZoneInfo

BEIJING_TZ = ZoneInfo("Asia/Shanghai")

def format_beijing_time(value: object) -> str:
    parsed = datetime.fromisoformat(str(value))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(BEIJING_TZ).strftime("%Y-%m-%d %H:%M")
```

In `runs_page`, set `run["created_at_display"]`; in `run_page`, set the same field. Render that field in both templates.

- [ ] **Step 4: Run test and verify GREEN**

Run: `PYTHONPATH=src .venv/bin/pytest tests/integration/test_web.py::test_run_pages_display_creation_time_in_beijing_timezone -q`

Expected: PASS.

- [ ] **Step 5: Commit task**

```bash
git add src/video_director/web.py src/video_director/templates/runs.html src/video_director/templates/run_detail.html tests/integration/test_web.py
git commit -m "fix: display run times in Beijing timezone"
```

### Task 3: 标记接口、任务列表与详情页交互

**Files:**
- Modify: `src/video_director/web.py`
- Modify: `src/video_director/templates/runs.html`
- Modify: `src/video_director/templates/run_detail.html`
- Modify: `src/video_director/static/app.css`
- Test: `tests/integration/test_web.py`

**Interfaces:**
- Consumes: `RunRepository.mark_edit_later` and `RunRepository.clear_edit_later`
- Produces: `POST /runs/{run_id}/edit-later`
- Produces: `POST /runs/{run_id}/edit-later/clear`

- [ ] **Step 1: Write failing route and rendering tests**

```python
def create_completed_run_for_editing(app_services, *, with_video: bool = True) -> str:
    product_id = app_services.create_confirmed_product("Edit Cup", [png()])
    run_id = app_services.runs.create(
        product_id, app_services.products.snapshot(product_id), ""
    )
    with app_services.db.transaction() as connection:
        connection.execute("UPDATE runs SET status='completed' WHERE id=?", (run_id,))
    if with_video:
        stored = app_services.store.atomic_write(
            Path("runs") / run_id / "final.mp4", b"video"
        )
        app_services.artifacts.add(
            run_id, "validate_media", "final.mp4", stored, "video/mp4"
        )
    return run_id


def test_completed_run_can_be_marked_for_editing_and_shows_in_list(app_services) -> None:
    client = TestClient(create_app(app_services))
    run_id = create_completed_run_for_editing(app_services)
    response = client.post(f"/runs/{run_id}/edit-later", follow_redirects=False)
    assert response.status_code == 303
    assert app_services.runs.get(run_id)["edit_later_at"] is not None
    assert "已标记待剪辑" in client.get(f"/runs/{run_id}").text
    assert "待剪辑" in client.get("/runs").text


def test_non_completed_run_cannot_be_marked_for_editing(app_services) -> None:
    client = TestClient(create_app(app_services))
    product_id = app_services.create_confirmed_product("Queued Cup", [png()])
    run_id = app_services.runs.create(
        product_id, app_services.products.snapshot(product_id), ""
    )
    assert client.post(f"/runs/{run_id}/edit-later").status_code == 409
```

- [ ] **Step 2: Run tests and verify RED**

Run: `PYTHONPATH=src .venv/bin/pytest tests/integration/test_web.py -k 'edit_later' -q`

Expected: FAIL with missing routes and missing UI copy.

- [ ] **Step 3: Add POST routes with 404/409 mapping**

```python
@router.post("/runs/{run_id}/edit-later")
def mark_run_edit_later(request: Request, run_id: str) -> RedirectResponse:
    try:
        request.app.state.services.runs.mark_edit_later(run_id)
    except ValueError as error:
        if str(error) == "run not found":
            raise HTTPException(404, "任务不存在") from error
        raise HTTPException(409, "只能标记已生成成片的任务") from error
    return RedirectResponse(f"/runs/{run_id}", status_code=303)


@router.post("/runs/{run_id}/edit-later/clear")
def clear_run_edit_later(request: Request, run_id: str) -> RedirectResponse:
    try:
        request.app.state.services.runs.clear_edit_later(run_id)
    except ValueError as error:
        raise HTTPException(404, "任务不存在") from error
    return RedirectResponse(f"/runs/{run_id}", status_code=303)
```

- [ ] **Step 4: Add task-detail controls and list badge**

For terminal completed tasks, render either:

```html
<form method="post" action="/runs/{{ run.id }}/edit-later">
  <button class="button button-secondary button-full" type="submit">待会下载剪辑</button>
</form>
```

or the active state with a clear form. In `runs.html`, render `<span class="edit-later-badge">待剪辑</span>` when `run.edit_later_at` is set. Add:

```css
.edit-later-badge {
  display: inline-flex;
  align-items: center;
  margin-top: .35rem;
  padding: .2rem .55rem;
  border: 1px solid rgba(54, 32, 255, .2);
  border-radius: 999px;
  background: #f0efff;
  color: var(--accent);
  font-size: .7rem;
  font-weight: 800;
}
```

- [ ] **Step 5: Run tests and verify GREEN**

Run: `PYTHONPATH=src .venv/bin/pytest tests/integration/test_web.py -k 'edit_later' -q`

Expected: PASS.

- [ ] **Step 6: Commit task**

```bash
git add src/video_director/web.py src/video_director/templates/runs.html src/video_director/templates/run_detail.html src/video_director/static/app.css tests/integration/test_web.py
git commit -m "feat: add edit-later controls to runs"
```

### Task 4: 预览与下载拆分，成功下载自动清标记

**Files:**
- Modify: `src/video_director/web.py`
- Modify: `src/video_director/templates/run_detail.html`
- Test: `tests/integration/test_web.py`

**Interfaces:**
- Preserves: `GET /runs/{run_id}/video` as read-only preview
- Produces: `GET /runs/{run_id}/video/download` as attachment download and marker-clear action

- [ ] **Step 1: Write failing preview/download behavior tests**

```python
def test_preview_keeps_edit_later_but_download_clears_it(app_services) -> None:
    client = TestClient(create_app(app_services))
    run_id = create_completed_run_for_editing(app_services)
    app_services.runs.mark_edit_later(run_id)
    assert client.get(f"/runs/{run_id}/video").status_code == 200
    assert app_services.runs.get(run_id)["edit_later_at"] is not None
    response = client.get(f"/runs/{run_id}/video/download")
    assert response.status_code == 200
    assert "attachment" in response.headers["content-disposition"]
    assert app_services.runs.get(run_id)["edit_later_at"] is None


def test_missing_download_keeps_edit_later_marker(app_services) -> None:
    client = TestClient(create_app(app_services))
    run_id = create_completed_run_for_editing(app_services, with_video=False)
    app_services.runs.mark_edit_later(run_id)
    assert client.get(f"/runs/{run_id}/video/download").status_code == 404
    assert app_services.runs.get(run_id)["edit_later_at"] is not None
```

- [ ] **Step 2: Run tests and verify RED**

Run: `PYTHONPATH=src .venv/bin/pytest tests/integration/test_web.py -k 'preview_keeps or missing_download' -q`

Expected: FAIL because the dedicated download route does not exist.

- [ ] **Step 3: Add a dedicated download route**

Resolve the `final.mp4` artifact and local path first. If either is missing, return 404 without mutation. Otherwise call `clear_edit_later(run_id)` and return `FileResponse(..., filename=f"{run_id}.mp4")`.

- [ ] **Step 4: Point only the download button at the new route**

Keep `<video src="/runs/{{ run.id }}/video">` unchanged and change the anchor to `href="/runs/{{ run.id }}/video/download"`.

- [ ] **Step 5: Run tests and verify GREEN**

Run: `PYTHONPATH=src .venv/bin/pytest tests/integration/test_web.py -k 'edit_later or preview_keeps or missing_download' -q`

Expected: PASS.

- [ ] **Step 6: Commit task**

```bash
git add src/video_director/web.py src/video_director/templates/run_detail.html tests/integration/test_web.py
git commit -m "feat: clear edit marker after video download"
```

### Task 5: 全量验证与本地界面检查

**Files:**
- Verify: all modified files

**Interfaces:**
- Validates all prior tasks as one user flow.

- [ ] **Step 1: Run full automated verification**

Run: `PYTHONPATH=src .venv/bin/pytest -q`

Expected: all tests pass.

Run: `PYTHONPATH=src .venv/bin/ruff check src tests`

Expected: `All checks passed!`

Run: `git diff --check`

Expected: no output and exit code 0.

- [ ] **Step 2: Restart backend and test the actual browser flow**

Open a completed task, add the marker, verify both detail and list views, preview the video without clearing the marker, download the video and verify the marker disappears, then check that the displayed creation time is Beijing time.

- [ ] **Step 3: Commit any verification fixes**

```bash
git add src tests
git commit -m "fix: polish edit-later task workflow"
```

Only create this commit if verification required code changes.
