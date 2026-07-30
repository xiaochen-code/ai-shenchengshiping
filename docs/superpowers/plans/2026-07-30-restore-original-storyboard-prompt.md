# Restore Original Storyboard Prompt Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Restore the continuous-storyboard and Seedance prompt pipeline to its exact pre-`b70198a` runtime behavior.

**Architecture:** Reverse the three runtime changes in dependency-safe order: first stop the compiler from consuming and sending the new fields, then restore the original GPT instructions, and finally remove the fields from the Pydantic schema and all fake-provider fixtures. Preserve all unrelated product, character-asset, workflow, database, and provider behavior.

**Tech Stack:** Python 3.12, Pydantic, pytest, SQLite-backed local workflow, mocked OpenAI and Seedance providers.

## Global Constraints

- Restore runtime behavior from commit `ffbba04`; do not delete the design or implementation-plan documents.
- Do not modify `.env`, API keys, `SEEDANCE_CHARACTER_ASSET_ID`, model, duration, resolution, or reference-image handling.
- Do not delete or rewrite products, historical runs, artifacts, completed videos, or failure records.
- Do not trigger OpenAI or Seedance; every verification must use local tests and mocked providers.
- Preserve the existing product-fact rules, character reference rules, 8-shot/15-second structure, Malay dialogue, shots 1–2 product exclusion, and 1900-character compiler limit.
- Preserve all unrelated dirty files in the main worktree and stage only files named by this plan.

## File Map

- `src/video_director/compiler.py`: renders the final Seedance text and enforces its character budgets.
- `src/video_director/prompts.py`: supplies the GPT system instructions for continuous storyboard generation.
- `src/video_director/models.py`: defines and normalizes structured storyboard data.
- `tests/unit/test_compiler.py`: covers schema, normalization, instructions, compiler rules, and prompt compaction.
- `tests/e2e/test_mocked_flow.py`: proves the complete mocked workflow sends the expected Seedance request.
- `tests/conftest.py`: shared fake storyboard returned by the local test system.
- `tests/integration/test_providers.py`: fake OpenAI structured responses and provider validation.
- `tests/integration/test_web.py`: Web-layer fake OpenAI storyboard response.

---

### Task 1: Create an Isolated Rollback Worktree and Verify the Baseline

**Files:**
- Read: `docs/superpowers/specs/2026-07-30-restore-original-storyboard-prompt-design.md`
- Read: `docs/superpowers/plans/2026-07-30-restore-original-storyboard-prompt.md`

**Interfaces:**
- Consumes: current `main` at or after commit `9b7701d`.
- Produces: clean named branch `codex/restore-original-storyboard-prompt` in a repository-owned `.worktrees/` directory.

- [ ] **Step 1: Create the isolated worktree**

Use `superpowers:using-git-worktrees` and create:

```text
/Users/juzhi/Documents/ai视频/.worktrees/restore-original-storyboard-prompt
```

on branch:

```text
codex/restore-original-storyboard-prompt
```

- [ ] **Step 2: Install the existing project dependencies**

Run:

```bash
./scripts/setup.command
```

Expected: the worktree contains an executable `.venv/bin/python`.

- [ ] **Step 3: Run the unchanged baseline suite**

Run:

```bash
PYTHONPATH=src .venv/bin/python -m pytest -q
```

Expected: `294 passed, 1 skipped`; the existing Starlette/httpx deprecation warning is allowed.

- [ ] **Step 4: Confirm the rollback commits are present in history**

Run:

```bash
git merge-base --is-ancestor b70198a HEAD
git merge-base --is-ancestor f554d37 HEAD
git merge-base --is-ancestor bab38c1 HEAD
```

Expected: all commands exit `0`.

---

### Task 2: Stop Sending the Two Constraint Blocks to Seedance

**Files:**
- Modify: `src/video_director/compiler.py:22-68`
- Modify: `src/video_director/compiler.py:187-203`
- Test: `tests/unit/test_compiler.py:197-230`
- Test: `tests/unit/test_compiler.py:424-486`
- Test: `tests/e2e/test_mocked_flow.py:36-70`

**Interfaces:**
- Consumes: `compile_seedance_prompt(storyboard, product, creative_request, *, protagonist, fixed_scene_prompt="") -> str`.
- Produces: the same function without `【负面提示词】` or `【禁止出现画面】` in its output.

- [ ] **Step 1: Change the compiler assertions to the restored contract**

In `test_fixed_rules_are_appended_after_creative_content`, replace the positive constraint assertions with:

```python
assert "【负面提示词】" not in prompt
assert "【禁止出现画面】" not in prompt
assert "禁用宣称：leakproof" in prompt
```

In `test_seedance_prompt_compacts_verbose_real_world_storyboard`, replace the two positive constraint assertions with:

```python
assert "【负面提示词】" not in prompt
assert "【禁止出现画面】" not in prompt
assert len(prompt) <= 1900
```

In `test_offline_flow_reaches_completed_once`, keep the structured storyboard assertions temporarily, but change all compiled-prompt and submitted-request assertions to:

```python
assert "【负面提示词】" not in seedance_prompt
assert "【禁止出现画面】" not in seedance_prompt
assert "【负面提示词】" not in seedance_text
assert "【禁止出现画面】" not in seedance_text
```

- [ ] **Step 2: Run focused tests and verify the restored assertions fail**

Run:

```bash
PYTHONPATH=src .venv/bin/python -m pytest \
  tests/unit/test_compiler.py::test_fixed_rules_are_appended_after_creative_content \
  tests/unit/test_compiler.py::test_seedance_prompt_compacts_verbose_real_world_storyboard \
  tests/e2e/test_mocked_flow.py::test_offline_flow_reaches_completed_once -q
```

Expected: failures show that the current compiler still emits both labels.

- [ ] **Step 3: Restore the original compiler budgets and rendering**

In `_DEFAULT_VIDEO_LIMITS`, remove:

```python
"negative_prompt": 120,
"forbidden_visuals": 120,
```

Replace the relevant `_TIGHT_VIDEO_LIMITS` entries with the original values:

```python
"scene": 9,
"framing": 5,
"action": 18,
"camera_move": 7,
"camera_rhythm": 4,
"lighting": 7,
"dialogue_ms_my": 22,
"dialogue_zh": 6,
"sound": 5,
"transition": 5,
"selling_point": 10,
"asset_aliases": 8,
```

Remove the entire block immediately after `lines.extend(REFERENCE_RULES)`:

```python
lines.extend(
    [
        "【负面提示词】"
        + _compact(storyboard.negative_prompt, limits["negative_prompt"]),
        "【禁止出现画面】"
        + _compact(storyboard.forbidden_visuals, limits["forbidden_visuals"]),
    ]
)
```

- [ ] **Step 4: Run the focused tests and verify they pass**

Run:

```bash
PYTHONPATH=src .venv/bin/python -m pytest \
  tests/unit/test_compiler.py::test_fixed_rules_are_appended_after_creative_content \
  tests/unit/test_compiler.py::test_seedance_prompt_compacts_verbose_real_world_storyboard \
  tests/e2e/test_mocked_flow.py::test_offline_flow_reaches_completed_once -q
```

Expected: `3 passed`.

- [ ] **Step 5: Commit the compiler rollback**

```bash
git add src/video_director/compiler.py tests/unit/test_compiler.py tests/e2e/test_mocked_flow.py
git commit -m "revert: stop sending storyboard constraints to Seedance"
```

---

### Task 3: Restore the Original Continuous-Storyboard GPT Instructions

**Files:**
- Modify: `src/video_director/prompts.py:17-36`
- Test: `tests/unit/test_compiler.py:318-340`
- Test: `tests/e2e/test_mocked_flow.py:17-35`

**Interfaces:**
- Consumes: module constant `STORYBOARD_INSTRUCTIONS: str`.
- Produces: the exact instruction text from commit `ffbba04`.

- [ ] **Step 1: Change prompt tests to require the original instruction**

In `test_prompt_module_contains_complete_workflow_instructions`, replace `exact_task` and its related assertions with:

```python
original_intro = (
    "你是专业广告导演和分镜师。根据上传的视觉画板及结构化创意方案，"
    "生成一条无限接近真实拍摄的 15 秒马来西亚 TikTok 产品种草视频连续分镜。"
)
assert prompts.STORYBOARD_INSTRUCTIONS.startswith(original_intro)
assert "negative_prompt" not in prompts.STORYBOARD_INSTRUCTIONS
assert "forbidden_visuals" not in prompts.STORYBOARD_INSTRUCTIONS
assert "各自最多 120 个字符" not in prompts.STORYBOARD_INSTRUCTIONS
assert "便于系统编译成 1900 字符以内" in prompts.STORYBOARD_INSTRUCTIONS
```

Retain the existing assertions for 8 shots, shots 1–2, `@画板`, `@产品图`, and realistic shooting.

In `test_offline_flow_reaches_completed_once`, replace the new-task prefix assertions with:

```python
original_intro = (
    "你是专业广告导演和分镜师。根据上传的视觉画板及结构化创意方案，"
    "生成一条无限接近真实拍摄的 15 秒马来西亚 TikTok 产品种草视频连续分镜。"
)
assert storyboard_call[1].startswith(original_intro)
assert "negative_prompt" not in storyboard_call[1]
assert "forbidden_visuals" not in storyboard_call[1]
```

- [ ] **Step 2: Run prompt-focused tests and verify they fail**

Run:

```bash
PYTHONPATH=src .venv/bin/python -m pytest \
  tests/unit/test_compiler.py::test_prompt_module_contains_complete_workflow_instructions \
  tests/e2e/test_mocked_flow.py::test_offline_flow_reaches_completed_once -q
```

Expected: both tests fail because the current instruction starts with the user-added sentence and still names both fields.

- [ ] **Step 3: Replace `STORYBOARD_INSTRUCTIONS` with the original text**

Use this exact value:

```python
STORYBOARD_INSTRUCTIONS = """
你是专业广告导演和分镜师。根据上传的视觉画板及结构化创意方案，生成一条无限接近真实拍摄的 15 秒马来西亚 TikTok 产品种草视频连续分镜。

硬性要求：
1. 固定输出 8个连续镜头，总时长精确覆盖 0–15 秒，镜头编号严格为 1 至 8，前后时间不得重叠或留空。
2. 延续画板中的同一主角、服装、场景、道具、光影、色调、构图和空间方向；最终视频必须是真人实拍质感，不是卡通动画。
3. 人物使用真人中景、侧面、肩后、半身裁切和手部操作；允许自然说话和微笑，但禁止眼睛、五官或正脸大特写以及证件照式构图。全片保持同一人物类型、服装与头巾等核心可见特征。
4. 每个镜头详细填写：场景、景别、画面与人物动作表情、运镜、运镜节奏、光影、马来语对白、中文释义、环境声/音效/音乐、卖点、转场和素材引用。
5. 对白必须是自然、口语化的马来西亚马来语，并明确表现人物正在开口说话；不是每个镜头都必须有对白，无对白时填空字符串。
6. 镜头1和镜头2不得出现目标产品、包装、轮廓、品牌文字或替代物，素材只能引用 @画板；镜头3首次出现目标产品并必须同时引用 @画板 和 @产品图，后续需要展示产品的镜头继续引用对应素材。
7. 人物、服装、场景、光影、构图和镜头关系跟随 @画板；产品外观必须跟随 @产品图，不得改色、改形、改变比例、材质、包装、部件数量、品牌标识或可见文字，不得用相似产品替代。
8. 节奏适配 15 秒 TikTok：前 3 秒快速建立痛点和好奇缺口，中段完成产品揭示与使用演示，结尾给出自然种草反应；动作必须真实、连续、可拍。
9. 生成自然对白、环境声、音效和音乐，但禁止生成字幕、标题、贴纸、角标、信息条或水印；不要添加任何新的屏幕文字。
10. 内容保持精炼，使最终结果无限接近真实拍摄，并便于系统编译成 1900 字符以内的 Seedance 视频提示词。只返回结构化数据，不要添加 Schema 之外的字段。
""".strip()
```

- [ ] **Step 4: Run prompt-focused tests and verify they pass**

Run:

```bash
PYTHONPATH=src .venv/bin/python -m pytest \
  tests/unit/test_compiler.py::test_prompt_module_contains_complete_workflow_instructions \
  tests/e2e/test_mocked_flow.py::test_offline_flow_reaches_completed_once -q
```

Expected: `2 passed`.

- [ ] **Step 5: Commit the prompt rollback**

```bash
git add src/video_director/prompts.py tests/unit/test_compiler.py tests/e2e/test_mocked_flow.py
git commit -m "revert: restore original continuous storyboard prompt"
```

---

### Task 4: Remove the Two Structured Storyboard Fields

**Files:**
- Modify: `src/video_director/models.py:80-86`
- Modify: `src/video_director/models.py:146-150`
- Test: `tests/unit/test_compiler.py:14-18`
- Test: `tests/unit/test_compiler.py:48-62`
- Test: `tests/unit/test_compiler.py:108-147`
- Test: `tests/unit/test_compiler.py:424-511`
- Test: `tests/conftest.py:65-78`
- Test: `tests/integration/test_providers.py:18-38`
- Test: `tests/integration/test_providers.py:160-174`
- Test: `tests/integration/test_web.py:80-94`
- Test: `tests/e2e/test_mocked_flow.py:36-45`

**Interfaces:**
- Consumes: `StoryboardDraft(total_duration: Literal[15], shots: list[Shot])`.
- Produces: `normalize_storyboard(draft: StoryboardDraft) -> Storyboard` without global visual-constraint fields.

- [ ] **Step 1: Replace the schema test with the original-field contract**

Replace all global-constraint schema, acceptance, and invalid-length tests with:

```python
def test_storyboard_schema_does_not_define_global_visual_constraints() -> None:
    schema = StoryboardDraft.model_json_schema()

    assert "negative_prompt" not in schema["properties"]
    assert "forbidden_visuals" not in schema["properties"]
```

- [ ] **Step 2: Run the new schema test and verify it fails**

Run:

```bash
PYTHONPATH=src .venv/bin/python -m pytest \
  tests/unit/test_compiler.py::test_storyboard_schema_does_not_define_global_visual_constraints -q
```

Expected: FAIL because both properties still exist.

- [ ] **Step 3: Remove the fields from the model and normalization**

Change `StoryboardDraft` to:

```python
class StoryboardDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total_duration: Literal[15]
    shots: list[Shot] = Field(min_length=8, max_length=8)
```

Change the return value in `normalize_storyboard` to:

```python
return Storyboard(
    total_duration=15,
    shots=normalized,
)
```

- [ ] **Step 4: Remove stale fields and assertions from all test data**

Remove `NEGATIVE_PROMPT` and `FORBIDDEN_VISUALS` from `tests/unit/test_compiler.py`.

Construct every `Storyboard` and `StoryboardDraft` with only:

```python
Storyboard(
    total_duration=15,
    shots=shots,
)
```

or:

```python
StoryboardDraft(
    total_duration=15,
    shots=shots,
)
```

Delete field-value assertions from:

- `test_provider_storyboard_is_normalized_before_policy_validation`
- `test_openai_provider_gives_storyboard_a_larger_output_budget`
- `test_offline_flow_reaches_completed_once`

Remove the two keyword arguments from fake storyboards in:

- `tests/conftest.py`
- `tests/integration/test_providers.py`
- `tests/integration/test_web.py`

Retain every shot, duration, product-reference, output-budget, and provider-call assertion.

- [ ] **Step 5: Run the schema, normalization, provider, Web, and E2E tests**

Run:

```bash
PYTHONPATH=src .venv/bin/python -m pytest \
  tests/unit/test_compiler.py \
  tests/integration/test_providers.py \
  tests/integration/test_web.py \
  tests/e2e/test_mocked_flow.py -q
```

Expected: all selected tests pass.

- [ ] **Step 6: Commit the schema rollback**

```bash
git add \
  src/video_director/models.py \
  tests/unit/test_compiler.py \
  tests/conftest.py \
  tests/integration/test_providers.py \
  tests/integration/test_web.py \
  tests/e2e/test_mocked_flow.py
git commit -m "revert: remove storyboard visual constraint fields"
```

---

### Task 5: Verify, Integrate, and Reload the Local Service

**Files:**
- Verify: all files modified in Tasks 2–4
- Preserve: `.env`, `data/`, all user dirty files

**Interfaces:**
- Consumes: the three rollback commits from Tasks 2–4.
- Produces: green rollback branch ready for integration; after local merge, reloaded Web and Worker using the restored code.

- [ ] **Step 1: Verify the source no longer contains the removed runtime behavior**

Run:

```bash
rg -n \
  '根据这张画板，帮我生成15秒|negative_prompt|forbidden_visuals|【负面提示词】|【禁止出现画面】' \
  src/video_director
```

Expected: no matches.

Run:

```bash
rg -n \
  '你是专业广告导演和分镜师。根据上传的视觉画板及结构化创意方案' \
  src/video_director/prompts.py
```

Expected: one match in `STORYBOARD_INSTRUCTIONS`.

- [ ] **Step 2: Verify the diff has no whitespace errors**

Run:

```bash
git diff --check main...HEAD
```

Expected: exit `0`, no output.

- [ ] **Step 3: Run the complete local test suite**

Run:

```bash
PYTHONPATH=src .venv/bin/python -m pytest -q
```

Expected: the complete suite passes with zero failures; the existing Starlette/httpx deprecation warning is allowed.

- [ ] **Step 4: Confirm only planned runtime and test files changed**

Run:

```bash
git status --short
git diff --stat main...HEAD
git log --oneline main..HEAD
```

Expected: a clean worktree and exactly the three rollback commits.

- [ ] **Step 5: Finish the development branch**

Use `superpowers:verification-before-completion`, then `superpowers:finishing-a-development-branch`. Present the required integration menu and wait for the user's choice.

- [ ] **Step 6: If the user chooses local merge, verify the merged result**

After a successful merge into `main`, run:

```bash
PYTHONPATH=src .venv/bin/python -m pytest -q
```

Expected: the complete suite passes with zero failures.

- [ ] **Step 7: Restart only the known project Web and Worker processes**

Resolve the current PIDs for:

```text
python -m video_director.cli worker
python -m video_director.cli web --host 127.0.0.1 --port 8765
```

Terminate only those PIDs and their `scripts/run.command` parents. Relaunch:

```bash
./scripts/run.command
```

Do not stop unrelated Python processes.

- [ ] **Step 8: Verify the reloaded application without submitting a task**

Run:

```bash
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8765/runs/new
```

Expected: `200`.

Report that only newly created tasks use the restored prompt and that no paid provider request was made during verification.
