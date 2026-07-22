# Restore Original Generation Flow Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Restore the approved single-submit generation flow while preserving newer unrelated product and batch features.

**Architecture:** Remove only the later character-safety prompt clauses and Seedance automatic sensitive-output resubmission. Keep the existing artifact pipeline and text-plus-product Seedance request shape.

**Tech Stack:** Python 3.12, Pydantic, pytest.

## Global Constraints

- Keep character input as a soft creative preference.
- Submit at most one Seedance task per run.
- Keep Seedance inputs as prompt text plus the original product image.
- Do not modify dimensions, product analysis, batch generation, board generation, or stop controls.

---

### Task 1: Restore soft character prompt and single Seedance submission

**Files:**
- Modify: `tests/e2e/test_mocked_flow.py`
- Modify: `tests/unit/test_compiler.py`
- Modify: `src/video_director/prompts.py`
- Modify: `src/video_director/workflow.py`
- Modify: `src/video_director/compiler.py`

**Interfaces:**
- Consumes: existing run `character_prompt`, compiled `CreativePlan.protagonist`, and `SeedanceTask` status.
- Produces: one Seedance task per run and direct propagation of sensitive-output failure.

- [ ] **Step 1: Write failing regression tests**

Assert that the creative input includes the raw soft preference without safety-rewrite text, fixed Seedance rules contain no forced face framing, and a sensitive output does not create a retry task.

- [ ] **Step 2: Verify RED**

Run: `PYTHONPATH=src .venv/bin/pytest tests/e2e/test_mocked_flow.py tests/unit/test_compiler.py -q`

Expected: tests fail because current code still adds safety-rewrite text, face framing, and a second Seedance submission.

- [ ] **Step 3: Implement the minimum rollback**

Remove only the three later behaviors. Retain final protagonist propagation, the text-plus-product request shape, and every unrelated feature.

- [ ] **Step 4: Verify GREEN and regressions**

Run focused tests, then `PYTHONPATH=src .venv/bin/pytest -q && .venv/bin/ruff check src tests && git diff --check`.

- [ ] **Step 5: Restart and smoke-test**

Restart `scripts/run.command`, verify `/runs` returns HTTP 200, and leave existing task records unchanged.
