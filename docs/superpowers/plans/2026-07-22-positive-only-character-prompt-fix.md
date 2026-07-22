# Positive-Only Character Prompt Fix Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the optional character preset and its compaction rules with positive-only visual wording so the system no longer foregrounds moderation-sensitive negative concepts in Seedance requests.

**Architecture:** Keep the existing optional character fields and provider workflow unchanged. Replace the built-in preset with a concise positive description, then change character compaction to preserve positive appearance anchors rather than negative safety terms. Blank input remains automatic and no provider call is added.

**Tech Stack:** Python 3.12, FastAPI, Jinja2, pytest, Ruff.

## Global Constraints

- Character input remains optional; blank input uses the existing automatic character flow.
- Do not add, remove, retry, or reorder provider calls.
- Do not submit a paid Seedance generation during verification.
- The built-in preset must not contain `未成年人`, `幼态`, `名人`, `虚构`, or `禁止卡通`.
- Preserve positive anchors for age, Malaysian adult woman, headscarf, modest clothing, mature natural face, and live-action ecommerce advertising style.

---

### Task 1: Replace the optional preset with positive-only wording

**Files:**
- Modify: `src/video_director/web.py`
- Modify: `src/video_director/templates/run_new.html`
- Modify: `src/video_director/templates/quick_batch_confirm.html`
- Test: `tests/integration/test_web.py`
- Test: `tests/integration/test_quick_batch_web.py`

**Interfaces:**
- Consumes: existing Jinja context variable for the optional built-in character preset.
- Produces: `OPTIONAL_HEADSCARF_WOMAN_PROMPT` rendered only as an optional datalist item.

- [ ] **Step 1: Write failing page tests**

Assert both pages include:

```python
positive_phrases = (
    "30至40岁的马来西亚成年女性",
    "素色端庄头巾",
    "面容成熟自然",
    "真人电商广告摄影风格",
)
blocked_phrases = ("未成年人", "幼态", "名人", "虚构", "禁止卡通")
```

Assert every positive phrase is present and every blocked phrase is absent. Keep the character input itself empty.

- [ ] **Step 2: Run tests to verify RED**

```bash
PYTHONPATH=src .venv/bin/pytest tests/integration/test_web.py tests/integration/test_quick_batch_web.py -q
```

Expected: FAIL because the current preset contains all blocked phrases.

- [ ] **Step 3: Implement the positive-only preset**

Replace the constant with:

```python
OPTIONAL_HEADSCARF_WOMAN_PROMPT = (
    "30至40岁的马来西亚成年女性，佩戴素色端庄头巾，"
    "穿现代简洁长袖日常服装，面容成熟自然，亲切自信，"
    "真人电商广告摄影风格。"
)
```

Pass it to both templates as `optional_headscarf_woman_prompt`. Update the option label to `头巾成年女性（真人）`. Do not add a form input value.

- [ ] **Step 4: Run focused tests to verify GREEN**

Run the command from Step 2. Expected: all selected tests PASS.

- [ ] **Step 5: Commit**

```bash
git add src/video_director/web.py src/video_director/templates/run_new.html src/video_director/templates/quick_batch_confirm.html tests/integration/test_web.py tests/integration/test_quick_batch_web.py
git commit -m "fix: simplify optional character preset"
```

### Task 2: Preserve positive anchors during Seedance prompt compaction

**Files:**
- Modify: `src/video_director/compiler.py`
- Test: `tests/unit/test_compiler.py`
- Test: `tests/e2e/test_mocked_flow.py`

**Interfaces:**
- Consumes: `_character_constraint(value: str, limit: int) -> str`.
- Produces: compact character text that reserves only positive anchors found in user input.

- [ ] **Step 1: Write failing compiler and end-to-end tests**

Use the positive-only preset with a deliberately verbose creative request. Assert the compact Seedance prompt contains `成年女性`, `头巾`, `面容成熟自然`, `真人`, and `电商广告摄影`, stays within 1900 characters, and excludes all blocked phrases. Update the mocked end-to-end flow to assert the same text reaches creative, board, storyboard, and Seedance artifacts with one Seedance submission.

- [ ] **Step 2: Run tests to verify RED**

```bash
PYTHONPATH=src .venv/bin/pytest tests/unit/test_compiler.py tests/e2e/test_mocked_flow.py -q
```

Expected: FAIL because `_character_constraint` still reserves negative markers and does not reserve `面容成熟自然` or `电商广告摄影`.

- [ ] **Step 3: Replace negative markers with positive anchors**

Use this ordered marker list:

```python
markers = (
    "30至40岁",
    "马来西亚",
    "成年女性",
    "头巾",
    "端庄",
    "面容成熟自然",
    "真人",
    "电商广告摄影",
)
```

Keep only markers already present in the user value. Build the compact suffix as `；人物要点：...`; never synthesize blocked phrases. Keep the current 1900-character ceiling.

- [ ] **Step 4: Run full verification**

```bash
PYTHONPATH=src .venv/bin/pytest tests/unit/test_compiler.py tests/e2e/test_mocked_flow.py -q
.venv/bin/ruff check src tests
PYTHONPATH=src .venv/bin/pytest -q
git diff --check
```

Expected: focused tests PASS, Ruff reports `All checks passed!`, and the full suite has zero failures.

- [ ] **Step 5: Commit**

```bash
git add src/video_director/compiler.py tests/unit/test_compiler.py tests/e2e/test_mocked_flow.py
git commit -m "fix: keep character prompts positive only"
```
