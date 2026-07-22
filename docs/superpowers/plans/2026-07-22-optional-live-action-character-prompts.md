# Optional Live-Action Character Prompts Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Keep automatic character generation when the user leaves the character field blank, while making an explicitly selected character a reliable live-action constraint throughout the existing workflow.

**Architecture:** Retain the current run fields and workflow stages. Update presentation defaults and compiler instructions so no concrete character is injected for blank input, while non-empty input remains an explicit override in the creative plan, board, storyboard, and Seedance prompt. Reserve enough Seedance prompt budget for selected character constraints without adding provider calls.

**Tech Stack:** Python 3.12, FastAPI, Jinja2, Pydantic, pytest.

## Global Constraints

- Do not add Seedream, character assets, retries, compositing, or provider calls.
- Blank character input must not inject Muslim, hijab, or another concrete character type.
- Selected character applies only inside the current video; face identity may vary between tasks.
- Seedance still receives text plus original product images, never the GPT board or a face reference image.
- Existing cost, duration, resolution, and audio settings remain unchanged.

---

### Task 1: Make the optional character preset live-action

**Files:**
- Modify: `src/video_director/templates/run_new.html`
- Modify: `src/video_director/templates/quick_batch_confirm.html`
- Modify: `src/video_director/compiler.py`
- Test: `tests/unit/test_compiler.py`
- Test: `tests/integration/test_web.py`
- Test: `tests/integration/test_quick_batch_web.py`

**Interfaces:**
- Consumes: existing optional `character_prompt: str` form fields and `compile_board_prompt(...)`.
- Produces: optional live-action Muslim woman preset and a board prompt with no hard-coded cartoon style.

- [ ] **Step 1: Write failing compiler and web tests**

Add assertions that the blank board prompt contains `真人写实商业广告人物设定` and excludes `卡通人物参考图` and `动画风格`. Add page assertions that the optional preset contains `30至40岁的虚构马来西亚穆斯林成年女性`, `真人电商广告摄影质感`, and `禁止卡通`, while no character input is pre-populated with a `value` attribute.

- [ ] **Step 2: Run tests to verify RED**

Run:

```bash
PYTHONPATH=src .venv/bin/pytest tests/unit/test_compiler.py tests/integration/test_web.py tests/integration/test_quick_batch_web.py -q
```

Expected: FAIL because the current board and datalist still say `卡通人物参考图` and `穆斯林卡通女性`.

- [ ] **Step 3: Implement the minimal wording changes**

Define one shared template constant in `src/video_director/web.py`:

```python
OPTIONAL_MUSLIM_WOMAN_PROMPT = (
    "一名30至40岁的虚构马来西亚穆斯林成年女性，真实自然的成年人面部比例，"
    "佩戴纯色端庄头巾，穿现代简洁长袖日常服装，亲切自信，动作自然，"
    "真人电商广告摄影质感。人物可以随机生成，不模仿任何真实人物或名人。"
    "禁止卡通、动漫、插画、幼态或未成年人外貌。"
)
```

Pass it to both single-run and quick-batch templates as `optional_muslim_woman_prompt`, render it only as a datalist option, and keep both form inputs empty. In `compile_board_prompt`, replace the hard-coded cartoon layout/style phrases with `真人写实商业广告人物设定` and `真人写实商业广告分镜参考图`.

- [ ] **Step 4: Run focused tests to verify GREEN**

Run the command from Step 2. Expected: all selected tests PASS.

- [ ] **Step 5: Commit**

```bash
git add src/video_director/web.py src/video_director/compiler.py src/video_director/templates/run_new.html src/video_director/templates/quick_batch_confirm.html tests/unit/test_compiler.py tests/integration/test_web.py tests/integration/test_quick_batch_web.py
git commit -m "fix: make optional character prompts live action"
```

### Task 2: Preserve selected character constraints without changing blank behavior

**Files:**
- Modify: `src/video_director/compiler.py`
- Modify: `src/video_director/workflow.py`
- Test: `tests/unit/test_compiler.py`
- Test: `tests/e2e/test_mocked_flow.py`

**Interfaces:**
- Consumes: `character_prompt: str = ""` in `compile_seedance_prompt(...)` and existing `RunRepository` snapshots.
- Produces: Seedance prompt that omits a character override for blank input and preserves the core selected-character constraint under both normal and compact rendering.

- [ ] **Step 1: Write failing blank and long-character tests**

Add tests equivalent to:

```python
def test_blank_character_does_not_inject_a_concrete_character(product):
    prompt = compile_seedance_prompt(valid_storyboard(), product, "", character_prompt="")
    assert "人物设定：" not in prompt
    assert "穆斯林" not in prompt


def test_selected_live_action_character_survives_prompt_compaction(product):
    character = (
        "一名30至40岁的虚构马来西亚穆斯林成年女性，真人电商广告摄影质感。"
        "禁止卡通、动漫、插画、幼态或未成年人外貌。"
    )
    prompt = compile_seedance_prompt(
        valid_storyboard(), product, "更换场景和钩子" * 200,
        character_prompt=character,
    )
    for phrase in ("虚构", "成年女性", "真人", "禁止卡通", "未成年人"):
        assert phrase in prompt
    assert len(prompt) <= 1900
```

Update the mocked end-to-end test to use the live-action optional preset and assert it appears in creative, board, storyboard, and Seedance artifacts.

- [ ] **Step 2: Run tests to verify RED**

```bash
PYTHONPATH=src .venv/bin/pytest tests/unit/test_compiler.py tests/e2e/test_mocked_flow.py -q
```

Expected: the long-character test FAILS because `_compact` truncates selected character constraints.

- [ ] **Step 3: Implement a character-aware compact renderer**

Add a small compiler helper that extracts and reserves the selected live-action safety clauses before rendering:

```python
def _character_constraint(value: str, limit: int) -> str:
    compact = " ".join(value.split())
    required = [
        phrase for phrase in ("虚构", "成年", "真人", "禁止卡通", "未成年人")
        if phrase in compact
    ]
    suffix = "；".join(required)
    if len(compact) <= limit:
        return compact
    head_limit = max(1, limit - len(suffix) - 2)
    return f"{compact[:head_limit]}…；{suffix}"
```

Use this helper only for non-empty `character_prompt`; keep the field absent when blank. Increase the normal/tight character budgets only as much as needed while maintaining `MAX_VIDEO_PROMPT_CHARS = 1900`. Ensure the creative-plan instruction explicitly says a non-empty user character is a hard constraint, while blank input remains `系统自动设计`.

- [ ] **Step 4: Run focused and full verification**

```bash
PYTHONPATH=src .venv/bin/pytest tests/unit/test_compiler.py tests/e2e/test_mocked_flow.py -q
.venv/bin/ruff check src tests
PYTHONPATH=src .venv/bin/pytest -q
git diff --check
```

Expected: focused tests PASS, Ruff reports `All checks passed!`, and the full suite has zero failures.

- [ ] **Step 5: Commit**

```bash
git add src/video_director/compiler.py src/video_director/workflow.py tests/unit/test_compiler.py tests/e2e/test_mocked_flow.py
git commit -m "fix: preserve selected character constraints"
```
