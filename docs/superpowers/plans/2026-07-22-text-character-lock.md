# Text Character Lock Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Preserve a user-selected character through the text-only video flow while avoiding high-risk face close-ups.

**Architecture:** Strengthen the creative and storyboard contracts and append one compact framing rule to the final Seedance prompt. Reuse the existing final protagonist propagation and single-submit request path.

**Tech Stack:** Python 3.12, Pydantic, pytest.

## Global Constraints

- No character reference image.
- Live-action output, not cartoon.
- One Seedance submission only.
- Preserve product image, dimensions, batch behavior, and the 1900-character prompt limit.

---

### Task 1: Character card and safe framing contracts

**Files:**
- Modify: `tests/e2e/test_mocked_flow.py`
- Modify: `tests/unit/test_compiler.py`
- Modify: `src/video_director/prompts.py`
- Modify: `src/video_director/compiler.py`

**Interfaces:**
- Consumes: run `character_prompt` and `CreativePlan.protagonist`.
- Produces: one consistent text character card and live-action safe-framing rules.

- [ ] **Step 1: Write failing tests**

Assert preservation language in the creative prompt, safe-framing language in storyboard and Seedance prompts, absence of character images, and one Seedance submission.

- [ ] **Step 2: Verify RED**

Run `PYTHONPATH=src .venv/bin/pytest tests/e2e/test_mocked_flow.py tests/unit/test_compiler.py -q` and confirm failures are caused by missing character-lock and framing contracts.

- [ ] **Step 3: Implement minimal prompt changes**

Add concise character preservation and safe-framing requirements without changing schemas, request inputs, or retry behavior.

- [ ] **Step 4: Verify GREEN and regressions**

Run focused tests, then `PYTHONPATH=src .venv/bin/pytest -q && .venv/bin/ruff check src tests && git diff --check`.

- [ ] **Step 5: Restart and smoke-test**

Restart `scripts/run.command` and verify `/runs` returns HTTP 200.
