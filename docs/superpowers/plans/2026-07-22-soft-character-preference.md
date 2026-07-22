# Soft Character Preference Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make a user's character input a soft creative preference that is normalized once into `CreativePlan.protagonist`, then use only that final protagonist in the board, storyboard, and Seedance prompt.

**Architecture:** Keep `runs.character_prompt` as the immutable raw user snapshot, but remove it from every downstream compiler call. The existing creative-plan GPT call becomes the single normalization boundary; `CreativePlan.protagonist` becomes the only character source for all later stages, while fixed-scene handling remains unchanged.

**Tech Stack:** Python 3.12, Pydantic models, Jinja2 templates, pytest, Ruff, SQLite-backed repositories.

## Global Constraints

- Do not add a model call, Seedance call, database column, migration, or paid verification request.
- Preserve raw user input in `runs.character_prompt` for audit and prompt-preset history.
- Apply the new behavior only to newly generated artifacts; do not mutate historical run artifacts or external Seedance tasks.
- Preserve the existing single-run, global batch, and per-product batch override semantics.
- Preserve fixed-scene behavior exactly; this plan changes only the character data flow and character UI copy.
- Do not claim that the change bypasses Seedance review or guarantees approval.
- Use a dedicated `codex/soft-character-preference` worktree at execution time.

---

## File Map

- Modify `src/video_director/prompts.py`: define the creative planner's character-normalization contract.
- Modify `src/video_director/workflow.py`: send raw character text only to creative planning, validate the final protagonist, and pass that final value downstream.
- Modify `src/video_director/compiler.py`: remove raw-character override behavior and compile only the effective protagonist.
- Modify `src/video_director/templates/run_new.html`: relabel the single-run field as a soft preference.
- Modify `src/video_director/templates/quick_batch_confirm.html`: relabel global and per-product batch fields without changing their names or override behavior.
- Modify `tests/e2e/test_mocked_flow.py`: prove the raw phrase stops after creative planning and the normalized protagonist reaches every later layer.
- Modify `tests/unit/test_compiler.py`: lock compiler interfaces, compaction, fixed-scene behavior, and missing-protagonist errors.
- Modify `tests/integration/test_web.py`: verify single-run copy and raw snapshot persistence.
- Modify `tests/integration/test_quick_batch_web.py`: verify batch copy while retaining existing form field names.

### Task 1: Establish the creative-plan normalization boundary

**Files:**
- Modify: `tests/e2e/test_mocked_flow.py`
- Modify: `src/video_director/prompts.py`
- Modify: `src/video_director/workflow.py`

**Interfaces:**
- Consumes: `runs.character_prompt: str`, existing `OpenAIProvider.structured(CreativePlan, instructions, text, images)`.
- Produces: `CreativePlan.protagonist: str` as the only effective character value after creative planning.

- [ ] **Step 1: Replace the old hard-propagation expectation with a failing soft-preference test**

Update the character-flow E2E test so the fake creative plan's existing protagonist (`young Malaysian commuter`) represents GPT's normalized output:

```python
def test_character_preference_is_normalized_once_before_downstream_prompts(local_system) -> None:
    product_id = local_system.create_confirmed_product()
    raw_character = "人物选用穆斯林卡通女人"
    run_id = local_system.runs.create(
        product_id,
        local_system.services.products.snapshot(product_id),
        "突出便携",
        character_prompt=raw_character,
        fixed_scene_prompt="明亮客厅",
    )

    local_system.run_until_idle()

    creative_text = local_system.openai.structured_calls[0][2]
    storyboard_text = local_system.openai.structured_calls[1][2]
    assert f"人物偏好：{raw_character}" in creative_text
    assert "可为真人成片兼容性、安全性和一致性进行调整" in creative_text
    assert "用户硬约束" not in creative_text
    assert "不得改写" not in creative_text
    assert raw_character not in storyboard_text
    assert "young Malaysian commuter" in storyboard_text
    assert local_system.runs.get(run_id)["character_prompt"] == raw_character
```

- [ ] **Step 2: Run the focused test and verify the old behavior fails**

Run: `pytest tests/e2e/test_mocked_flow.py::test_character_preference_is_normalized_once_before_downstream_prompts -v`

Expected: FAIL because the creative call still labels the input `人物设定` as a hard constraint and the storyboard still contains the raw phrase.

- [ ] **Step 3: Add the normalization contract to the creative planner**

Add these requirements to `CREATIVE_PLAN_INSTRUCTIONS` after the automatic-completion rule, renumbering later items:

```python
"""
6. 人物输入是创意偏好，不是不可改写的成片硬提示词。protagonist 必须输出完整、正向、可直接用于真人商业广告的最终人物设定；保留可兼容的核心身份与服装意图，但将卡通、动画或含糊年龄表达调整为明确的成年真人描述。
7. 人物偏好留空时，根据产品、场景和创意自动设计 protagonist，不得默认固定为头巾女性或其他特定人物类型。
"""
```

In `Workflow.generate_creative_plan`, replace the non-empty character control with:

```python
(
    f"人物偏好：{run['character_prompt']}"
    "（可为真人成片兼容性、安全性和一致性进行调整；"
    "请将调整后的完整最终人物写入 protagonist）"
    if run["character_prompt"]
    else "人物偏好：留空，由系统自动设计最终人物"
)
```

After `self.openai.structured(...)`, reject an unusable result before writing the artifact:

```python
if not plan.protagonist.strip():
    raise RuntimeError("creative plan protagonist missing")
```

- [ ] **Step 4: Stop re-injecting the raw preference during storyboard generation**

Parse the creative plan once and build the storyboard text from the validated final protagonist:

```python
creative_plan = CreativePlan.model_validate_json(plan.read_text(encoding="utf-8"))
final_character = creative_plan.protagonist.strip()
if not final_character:
    raise RuntimeError("creative plan protagonist missing")
snapshot_path = self._path(run_id, "input-snapshot.json")
if snapshot_path is None:
    raise RuntimeError("storyboard input snapshot missing")
dimensions_text = "产品尺寸（权威事实）：" + json.dumps(
    json.loads(snapshot_path.read_text(encoding="utf-8"))["dimensions"],
    ensure_ascii=False,
)

storyboard = self.openai.structured(
    Storyboard,
    STORYBOARD_INSTRUCTIONS,
    "\n".join(
        [
            creative_plan.model_dump_json(indent=2),
            dimensions_text,
            f"最终人物设定：{final_character}",
            f"固定场景：{run['fixed_scene_prompt'] or '系统自动设计'}",
        ]
    ),
    [board],
)
```

- [ ] **Step 5: Run the focused test and prompt tests**

Run: `pytest tests/e2e/test_mocked_flow.py::test_character_preference_is_normalized_once_before_downstream_prompts tests/unit/test_compiler.py::test_prompt_module_contains_complete_workflow_instructions -v`

Expected: PASS.

- [ ] **Step 6: Commit the normalization boundary**

```bash
git add tests/e2e/test_mocked_flow.py src/video_director/prompts.py src/video_director/workflow.py
git commit -m "fix: normalize character preference in creative plan"
```

### Task 2: Make the final protagonist the only downstream character source

**Files:**
- Modify: `tests/unit/test_compiler.py`
- Modify: `tests/e2e/test_mocked_flow.py`
- Modify: `src/video_director/compiler.py`
- Modify: `src/video_director/workflow.py`

**Interfaces:**
- Consumes: `CreativePlan.protagonist: str`, `fixed_scene_prompt: str`.
- Produces: `compile_board_prompt(plan, product, *, fixed_scene_prompt="") -> str` and `compile_seedance_prompt(storyboard, product, creative_request, *, protagonist, fixed_scene_prompt="") -> str`.

- [ ] **Step 1: Write failing compiler tests for the new single-source interfaces**

Replace the raw-character compiler test with:

```python
def test_final_protagonist_and_scene_are_explicit_in_board_and_video_prompts() -> None:
    plan = valid_creative_plan().model_copy(
        update={"protagonist": "佩戴端庄头巾的成年女性，真人电商广告摄影风格"}
    )
    product = ProductAnalysis(
        dimensions={"length": 25, "width": 8, "height": 10, "unit": "cm"},
        scale_constraints=["保持真实比例"],
        category="drinkware",
        use_cases=["hydration"],
        shape_and_structure=["tall body"],
        colors_and_materials=["cream"],
        brand_text=[],
        identifying_parts=["handle"],
        allowed_selling_points=["easy to carry"],
        forbidden_claims=[],
        appearance_lock="Preserve appearance.",
    )

    board = compile_board_prompt(plan, product, fixed_scene_prompt="明亮客厅")
    video = compile_seedance_prompt(
        valid_storyboard(),
        product,
        "突出便携",
        protagonist=plan.protagonist,
        fixed_scene_prompt="明亮客厅",
    )

    assert "【主角设定】佩戴端庄头巾的成年女性，真人电商广告摄影风格" in board
    assert "【固定人物】" not in board
    assert "人物设定：佩戴端庄头巾的成年女性" in video
    assert "固定场景：明亮客厅" in board
    assert "固定场景：明亮客厅" in video
```

Add explicit empty-value coverage:

```python
@pytest.mark.parametrize("value", ["", "   "])
def test_downstream_compilers_reject_missing_final_protagonist(value: str) -> None:
    plan = valid_creative_plan().model_copy(update={"protagonist": value})
    product = ProductAnalysis(
        dimensions={"length": 25, "width": 8, "height": 10, "unit": "cm"},
        scale_constraints=["保持真实比例"],
        category="drinkware",
        use_cases=["hydration"],
        shape_and_structure=["tall body"],
        colors_and_materials=["cream"],
        brand_text=[],
        identifying_parts=["handle"],
        allowed_selling_points=["easy to carry"],
        forbidden_claims=[],
        appearance_lock="Preserve appearance.",
    )
    with pytest.raises(RuntimeError, match="creative plan protagonist missing"):
        compile_board_prompt(plan, product)
    with pytest.raises(RuntimeError, match="creative plan protagonist missing"):
        compile_seedance_prompt(valid_storyboard(), product, "", protagonist=value)
```

Update every existing `compile_seedance_prompt` test call to pass a realistic `protagonist`, including length-compaction tests. Change the previous blank-character assertion so it verifies an automatically generated protagonist is included rather than omitting the character line.

- [ ] **Step 2: Run compiler tests and verify interface failures**

Run: `pytest tests/unit/test_compiler.py -v`

Expected: FAIL because the old APIs still accept `character_prompt`, omit automatic protagonists from Seedance, and do not reject blank final protagonists.

- [ ] **Step 3: Remove the raw-character override from the board compiler**

Change the board signature and validate the plan value at the start:

```python
def compile_board_prompt(
    plan: CreativePlan,
    product: ProductAnalysis,
    *,
    fixed_scene_prompt: str = "",
) -> str:
    protagonist = plan.protagonist.strip()
    if not protagonist:
        raise RuntimeError("creative plan protagonist missing")
```

Render `f"【主角设定】{protagonist}"` and delete the conditional `【固定人物】` insertion. Keep the fixed-scene insertion unchanged.

- [ ] **Step 4: Require the final protagonist in the Seedance compiler**

Rename the character keyword through `compile_seedance_prompt` and `_render_seedance_prompt`:

```python
def compile_seedance_prompt(
    storyboard: Storyboard,
    product: ProductAnalysis,
    creative_request: str,
    *,
    protagonist: str,
    fixed_scene_prompt: str = "",
) -> str:
    final_character = protagonist.strip()
    if not final_character:
        raise RuntimeError("creative plan protagonist missing")
```

Pass `final_character` into both normal and compact rendering attempts. Always append exactly one character line:

```python
lines.append(
    f"人物设定：{_character_constraint(protagonist, limits['character'])}；"
    "全片保持人物类型与造型一致"
)
```

Retain `_character_constraint` and both character-length limits so a verbose normalized protagonist remains stable in the 1900-character compact path.

- [ ] **Step 5: Wire workflow compilers to the creative-plan artifact**

In `Workflow.compile_board_prompt`, remove the repository character argument:

```python
compile_board_prompt(
    plan,
    product,
    fixed_scene_prompt=str(run["fixed_scene_prompt"]),
)
```

In `Workflow.compile_seedance_prompt`, require and parse `creative-plan.json` alongside the storyboard and snapshot:

```python
plan_path = self._path(run_id, "creative-plan.json")
if storyboard_path is None or snapshot_path is None or plan_path is None:
    raise RuntimeError("Seedance prompt inputs missing")
plan = CreativePlan.model_validate_json(plan_path.read_text(encoding="utf-8"))

compile_seedance_prompt(
    storyboard,
    product,
    request,
    protagonist=plan.protagonist,
    fixed_scene_prompt=str(run["fixed_scene_prompt"]),
)
```

- [ ] **Step 6: Extend the E2E assertions across board and Seedance**

Complete `test_character_preference_is_normalized_once_before_downstream_prompts` with:

```python
board_row = local_system.artifacts.latest(run_id, "board-prompt.txt")
board_path = local_system.services.store.resolve(Path(board_row["relative_path"]))
board_text = board_path.read_text()
seedance_text = next(
    item["text"]
    for item in local_system.seedance_request["content"]
    if item["type"] == "text"
)
assert raw_character not in board_text
assert raw_character not in seedance_text
assert "【主角设定】young Malaysian commuter" in board_text
assert "人物设定：young Malaysian commuter" in seedance_text
assert "固定场景：明亮客厅" in board_text
assert "固定场景：明亮客厅" in seedance_text
assert local_system.seedance_create_calls == 1
```

- [ ] **Step 7: Run unit and E2E character-flow tests**

Run: `pytest tests/unit/test_compiler.py tests/e2e/test_mocked_flow.py -v`

Expected: PASS; the raw phrase appears only in the creative-plan request and stored run snapshot, while the normalized protagonist appears in all later prompt artifacts.

- [ ] **Step 8: Commit the downstream single-source change**

```bash
git add tests/unit/test_compiler.py tests/e2e/test_mocked_flow.py src/video_director/compiler.py src/video_director/workflow.py
git commit -m "fix: use final protagonist in downstream prompts"
```

### Task 3: Clarify soft-preference semantics in single and batch UIs

**Files:**
- Modify: `tests/integration/test_web.py`
- Modify: `tests/integration/test_quick_batch_web.py`
- Modify: `src/video_director/templates/run_new.html`
- Modify: `src/video_director/templates/quick_batch_confirm.html`

**Interfaces:**
- Consumes: existing form fields `character_prompt`, `global_character_prompt`, and `character_prompt__<product_id>`.
- Produces: changed labels and help text only; POST payload names and backend behavior remain compatible.

- [ ] **Step 1: Write failing single-run copy assertions**

In `test_single_run_stores_character_and_fixed_scene_snapshots`, add:

```python
assert "人物偏好" in page.text
assert "填写内容可能为真人成片兼容性自动调整" in page.text
assert "人物 <small>可选，留空由系统自动设计</small>" not in page.text
```

Keep the existing POST and repository assertions to prove raw snapshot persistence is unchanged.

- [ ] **Step 2: Write failing batch copy assertions**

In the quick-batch confirmation-page test, replace the old label checks with:

```python
assert "统一人物偏好" in page.text
assert "单独人物偏好" in page.text
assert "可能为真人成片兼容性自动调整" in page.text
assert f'name="character_prompt__{product_id}"' in page.text
assert 'name="global_character_prompt"' in page.text
```

Keep the service tests that prove per-product character input overrides the global value.

- [ ] **Step 3: Run both focused web tests and verify copy failures**

Run: `pytest tests/integration/test_web.py::test_single_run_stores_character_and_fixed_scene_snapshots tests/integration/test_quick_batch_web.py -v`

Expected: FAIL only on the new copy assertions.

- [ ] **Step 4: Update single-run labels and help text without renaming the field**

Render the character control as:

```html
<label class="field">
  <span>人物偏好 <small>可选，留空由系统自动设计</small></span>
  <input name="character_prompt" list="character-presets" placeholder="输入人物偏好，或选择历史偏好">
  <small>填写内容可能为真人成片兼容性自动调整。</small>
  <datalist id="character-presets">
    <option value="{{ optional_headscarf_woman_prompt }}">头巾成年女性（真人）</option>
    {% for preset in character_presets %}<option value="{{ preset.value }}">{{ preset.label }}</option>{% endfor %}
  </datalist>
</label>
```

- [ ] **Step 5: Update batch labels and help text without renaming fields**

Change `单独人物` to `单独人物偏好`, change its placeholder to `留空跟随统一人物偏好`, and change `统一人物` to `统一人物偏好`. Add this help line below the global input:

```html
<small>留空由系统自动设计；填写内容可能为真人成片兼容性自动调整。</small>
```

- [ ] **Step 6: Run web and batch service regression tests**

Run: `pytest tests/integration/test_web.py tests/integration/test_quick_batch_web.py tests/integration/test_quick_batch_service.py -v`

Expected: PASS, including existing raw-value storage and per-product override tests.

- [ ] **Step 7: Commit the UI copy change**

```bash
git add tests/integration/test_web.py tests/integration/test_quick_batch_web.py src/video_director/templates/run_new.html src/video_director/templates/quick_batch_confirm.html
git commit -m "feat: label character input as a soft preference"
```

### Task 4: Verify the complete chain and prepare local delivery

**Files:**
- Verify only; no source files should change.

**Interfaces:**
- Consumes: all changes from Tasks 1–3.
- Produces: evidence that the complete repository passes without a paid provider request.

- [ ] **Step 1: Run the complete automated test suite**

Run: `pytest -q`

Expected: all tests PASS; the paid smoke test remains skipped unless its explicit environment gate is enabled.

- [ ] **Step 2: Run static validation**

Run: `ruff check .`

Expected: `All checks passed!`

- [ ] **Step 3: Check repository cleanliness and review the complete diff**

Run: `git status --short && git diff main...HEAD --check && git diff --stat main...HEAD`

Expected: no uncommitted tracked changes; only the user's pre-existing untracked files may remain. The diff contains prompt, workflow, compiler, template, and test changes described in this plan.

- [ ] **Step 4: Request code review and resolve findings**

Use `superpowers:requesting-code-review` against `main...HEAD`. If findings require code changes, return to the affected task's red-green test cycle, commit the correction, then repeat Steps 1–3.

- [ ] **Step 5: Integrate using the approved branch-completion path**

Use `superpowers:finishing-a-development-branch`. For local merge delivery, merge `codex/soft-character-preference` into `main` without deleting or modifying the user's unrelated untracked files.

- [ ] **Step 6: Restart the existing local backend and perform read-only health checks**

Stop only the known backend process/session, start the project using its existing documented command, then verify `http://127.0.0.1:8765/` responds and the single/batch pages contain `人物偏好`. Do not submit a generation form and do not call OpenAI or Seedance during this verification.

- [ ] **Step 7: Report the immutable-old-task boundary**

State that the fix applies to newly created tasks. Tell the user to create a new task for validation; clicking retry on an already submitted Seedance task cannot replace that task's stored prompt.
