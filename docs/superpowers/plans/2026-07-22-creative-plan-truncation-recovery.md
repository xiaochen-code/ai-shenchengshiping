# Creative Plan Truncation Recovery Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give CreativePlan enough output budget and retry one confirmed truncated-JSON response.

**Architecture:** Keep token selection and the bounded retry inside `OpenAIProvider`, where the SDK parse error originates. Add one dedicated Settings field so unrelated model calls retain their current cost limits.

**Tech Stack:** Python 3.12, Pydantic 2, OpenAI Responses API, pytest.

## Global Constraints

- CreativePlan output limit is exactly 3000 tokens.
- Retry only an EOF JSON truncation and at most once.
- Do not alter Seedance or the workflow state machine.

---

### Task 1: CreativePlan budget and bounded EOF retry

**Files:**
- Modify: `tests/integration/test_providers.py`
- Modify: `src/video_director/config.py`
- Modify: `src/video_director/providers/openai_provider.py`

**Interfaces:**
- Consumes: `OpenAIProvider.structured(schema_type, instructions, text, image_paths)`.
- Produces: `Settings.openai_creative_plan_max_output_tokens: int` and one internal retry for confirmed EOF truncation.

- [ ] **Step 1: Write failing tests**

Add tests asserting CreativePlan uses 3000 tokens, retries exactly once after an EOF `ValidationError`, does not retry a non-EOF `ValidationError`, and stops after a second EOF failure.

- [ ] **Step 2: Verify RED**

Run: `PYTHONPATH=src .venv/bin/pytest tests/integration/test_providers.py -q`

Expected: the 3000-token and retry tests fail because the current provider uses 1600 tokens and performs one call.

- [ ] **Step 3: Implement the minimum change**

Add the bounded Settings field, select it only for `CreativePlan`, and wrap only that parse call in a two-attempt loop that catches Pydantic `ValidationError` containing `EOF while parsing`.

- [ ] **Step 4: Verify GREEN and regressions**

Run: `PYTHONPATH=src .venv/bin/pytest tests/integration/test_providers.py -q`

Then run: `PYTHONPATH=src .venv/bin/pytest -q && .venv/bin/ruff check src tests && git diff --check`

Expected: all commands exit 0.

- [ ] **Step 5: Restart and smoke-test**

Restart `scripts/run.command`, confirm `http://127.0.0.1:8765/runs` returns HTTP 200, and leave the failed task unchanged so the user can trigger a safe retry.
