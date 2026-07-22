# Four-Stage Board and Seedance Workflow Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Align the four generation-stage prompts with their actual responsibilities and make Seedance receive the compiled storyboard text, visual board, and original product image in one request.

**Architecture:** Keep the existing four stages and provider call count. Treat `CreativePlan` as the textual planning contract, `board.png` as the visual continuity reference, `Storyboard` as the timed shooting contract, and the first snapshotted product image as the authoritative product appearance reference; submit Seedance content in the fixed order text, board, product.

**Tech Stack:** Python 3.12, Pydantic, OpenAI structured/image providers, Seedance HTTP provider, pytest, Ruff.

## Global Constraints

- Do not add a GPT, image-generation, or Seedance call.
- Do not execute a paid verification request.
- Keep `seedance_reference_image_limit=2` and submit exactly one board plus one original product image.
- Preserve the character soft-preference boundary: raw `runs.character_prompt` stops after creative planning.
- Preserve fixed-scene behavior, product dimensions, 15-second duration, 9:16 output, generated audio, and the shot-3 product reveal.
- Product appearance and scale follow the original product image when it conflicts with the board.
- Apply behavior only to newly generated artifacts; never mutate historical external tasks.
- Continue using the existing `codex/soft-character-preference` worktree and branch.

---

## File Map

- Modify `src/video_director/prompts.py`: make the planning/board/storyboard responsibilities explicit and rename the product asset alias.
- Modify `src/video_director/compiler.py`: define both Seedance references, preserve both aliases, and state product-image priority.
- Modify `src/video_director/models.py`: validate and normalize `@产品图` as the canonical product alias.
- Modify `src/video_director/workflow.py`: require `board.png`, select the first snapshotted product image, and submit both in a deterministic order.
- Modify `tests/conftest.py`: emit canonical aliases in fake structured output.
- Modify `tests/unit/test_compiler.py`: cover alias normalization, prompt structure, compaction, and material priority.
- Modify `tests/e2e/test_mocked_flow.py`: verify actual request order and image bytes without calling providers.
- Modify `tests/integration/test_providers.py` and `tests/integration/test_web.py`: update fixture output to the canonical alias.

### Task 1: Lock the four-stage prompt contracts and canonical asset aliases

**Files:**
- Modify: `tests/unit/test_compiler.py`
- Modify: `src/video_director/prompts.py`
- Modify: `src/video_director/models.py`
- Modify: `tests/conftest.py`
- Modify: `tests/integration/test_providers.py`
- Modify: `tests/integration/test_web.py`

**Interfaces:**
- Consumes: existing `CreativePlan`, `StoryboardDraft`, and `Storyboard` schemas.
- Produces: canonical storyboard aliases `@画板` and `@产品图`; `normalize_storyboard(draft) -> Storyboard` guarantees product first appears in shot 3.

- [ ] **Step 1: Write failing prompt-contract and alias tests**

Extend `test_prompt_module_contains_complete_workflow_instructions`:

```python
assert "只返回结构化创意方案" in prompts.CREATIVE_PLAN_INSTRUCTIONS
assert "不要生成图片" in prompts.CREATIVE_PLAN_INSTRUCTIONS
assert "目标国家是马来西亚" in prompts.CREATIVE_PLAN_INSTRUCTIONS
assert "更换使用场景线" in prompts.CREATIVE_PLAN_INSTRUCTIONS
assert "@画板" in prompts.STORYBOARD_INSTRUCTIONS
assert "@产品图" in prompts.STORYBOARD_INSTRUCTIONS
assert "无限接近真实拍摄" in prompts.STORYBOARD_INSTRUCTIONS
assert "1900 字符以内" in prompts.STORYBOARD_INSTRUCTIONS
```

Change `make_shot` to emit `@产品图` from shot 3 onward, then update the normalization assertions:

```python
assert all("@产品图" not in shot.asset_aliases for shot in result.shots[:2])
assert "@产品图" in result.shots[2].asset_aliases
assert all("@参考产品图" not in shot.asset_aliases for shot in result.shots)
```

- [ ] **Step 2: Run focused tests and verify the old alias fails**

Run: `PYTHONPATH=src /Users/juzhi/Documents/ai视频/.venv/bin/python -m pytest tests/unit/test_compiler.py::test_prompt_module_contains_complete_workflow_instructions tests/unit/test_compiler.py::test_provider_storyboard_is_normalized_before_policy_validation -v`

Expected: FAIL because the storyboard prompt and model still require `@参考产品图`.

- [ ] **Step 3: Update the creative-plan and storyboard instructions**

Keep the existing structured-output architecture, but make these clauses explicit in `CREATIVE_PLAN_INSTRUCTIONS`:

```text
本阶段只拆分、补全并输出电影级画板策划，不生成图片。
目标国家是马来西亚，人物使用自然口语化的马来西亚马来语。
根据当地用户痛点重新设计使用场景线、前三秒钩子和允许卖点。
固定 8 个镜头、总时长 15 秒；镜头 1、2 不出现产品，镜头 3 首次出现产品。
只返回结构化创意方案，不输出画板成图。
```

Update `STORYBOARD_INSTRUCTIONS` to require `@画板` and `@产品图`, detailed shooting actions, spoken audio, realistic camera rhythm, and concise content for a 1900-character final compiler:

```text
镜头 1、2 的素材只能引用 @画板；镜头 3 首次出现产品并引用 @画板 和 @产品图。
人物、服装、场景、光影、构图和镜头关系跟随 @画板。
产品结构、比例、颜色、材质、部件、品牌和原有文字跟随 @产品图。
生成内容无限接近真实拍摄，并精炼到可编译为 1900 字符以内的 Seedance 提示词。
```

- [ ] **Step 4: Make `@产品图` the canonical model alias**

In `Storyboard.validate_story`, detect product shots with `@产品图`. In `normalize_storyboard`, strip legacy `@参考产品图`, normalize any legacy occurrence to `@产品图`, remove product aliases from shots 1–2, and guarantee shot 3 has `@产品图`:

```python
has_product = any(alias in {"@产品图", "@参考产品图"} for alias in shot.asset_aliases)
aliases = [
    alias
    for alias in shot.asset_aliases
    if alias not in {"@产品图", "@参考产品图"}
]
if index >= 3 and has_product:
    aliases.append("@产品图")
if index == 3 and "@产品图" not in aliases:
    aliases.append("@产品图")
```

Update fake provider fixtures in `tests/conftest.py`, `tests/integration/test_providers.py`, and `tests/integration/test_web.py` to output `@画板` and `@产品图`.

- [ ] **Step 5: Run model and prompt tests**

Run: `PYTHONPATH=src /Users/juzhi/Documents/ai视频/.venv/bin/python -m pytest tests/unit/test_compiler.py tests/integration/test_providers.py tests/integration/test_web.py -q`

Expected: PASS.

- [ ] **Step 6: Commit the stage contracts and aliases**

```bash
git add src/video_director/prompts.py src/video_director/models.py tests/conftest.py tests/unit/test_compiler.py tests/integration/test_providers.py tests/integration/test_web.py
git commit -m "fix: align storyboard prompts and asset aliases"
```

### Task 2: Compile explicit board/product priorities into Seedance text

**Files:**
- Modify: `tests/unit/test_compiler.py`
- Modify: `src/video_director/compiler.py`

**Interfaces:**
- Consumes: canonical `Storyboard.asset_aliases`, final `protagonist`, product analysis, fixed scene.
- Produces: `compile_seedance_prompt(...) -> str` containing reference definitions, material priority, eight shots, and fixed output rules within 1900 characters.

- [ ] **Step 1: Write failing tests for reference definitions and priority**

Add to the normal Seedance compiler test:

```python
assert "参考图1为@画板" in prompt
assert "参考图2为@产品图" in prompt
assert "人物、服装、场景、光影、构图和镜头连续性以@画板为准" in prompt
assert "产品外观和比例以@产品图为最高优先级" in prompt
assert "素材:@画板,@产品图" in prompt
assert "@参考产品图" not in prompt
```

Extend the verbose compaction test with:

```python
for phrase in ("参考图1为@画板", "参考图2为@产品图", "@产品图为最高优先级"):
    assert phrase in prompt
```

- [ ] **Step 2: Run the focused compiler tests and verify missing definitions**

Run: `PYTHONPATH=src /Users/juzhi/Documents/ai视频/.venv/bin/python -m pytest tests/unit/test_compiler.py::test_fixed_rules_are_appended_after_creative_content tests/unit/test_compiler.py::test_seedance_prompt_compacts_verbose_real_world_storyboard -v`

Expected: FAIL because the compiler currently removes `@画板`, uses `@参考产品图`, and does not define the two uploaded references.

- [ ] **Step 3: Add fixed reference definitions without exceeding the limit**

Add compact fixed lines before the per-shot output:

```python
REFERENCE_RULES = (
    "参考图1为@画板：人物、服装、场景、光影、构图和镜头连续性以@画板为准。",
    "参考图2为@产品图：产品结构、比例、颜色、材质、部件、品牌和原有文字以@产品图为准。",
    "两者冲突时，产品外观和比例以@产品图为最高优先级。",
)
```

Include `REFERENCE_RULES` in both normal and compact rendering. Stop filtering out `@画板` when compiling shot aliases:

```python
aliases = ",".join(shot.asset_aliases) or "无"
```

Change the product fixed rule from `@参考产品图` to `@产品图`. If the normal prompt exceeds 1900 characters, the existing tight limits apply to variable fields; reference definitions and product priority must never be truncated.

- [ ] **Step 4: Run the complete compiler suite**

Run: `PYTHONPATH=src /Users/juzhi/Documents/ai视频/.venv/bin/python -m pytest tests/unit/test_compiler.py -q`

Expected: PASS and every compiled prompt remains at most 1900 characters.

- [ ] **Step 5: Commit Seedance reference semantics**

```bash
git add src/video_director/compiler.py tests/unit/test_compiler.py
git commit -m "fix: define Seedance board and product references"
```

### Task 3: Upload the visual board and first snapshotted product image

**Files:**
- Modify: `tests/e2e/test_mocked_flow.py`
- Modify: `src/video_director/workflow.py`

**Interfaces:**
- Consumes: `seedance-prompt.txt`, `board.png`, and `input-snapshot.json.images[0]`.
- Produces: Seedance `content` ordered as text, board `reference_image`, product `reference_image`; still one `create_task` call.

- [ ] **Step 1: Write a failing end-to-end request-structure test**

In `test_offline_flow_reaches_completed_once`, replace the one-image assertion with byte-level verification:

```python
import base64

content = local_system.seedance_request["content"]
assert [item["type"] for item in content] == ["text", "image_url", "image_url"]
assert content[1]["role"] == "reference_image"
assert content[2]["role"] == "reference_image"

board_row = local_system.artifacts.latest(run_id, "board.png")
board_path = local_system.services.store.resolve(Path(board_row["relative_path"]))
snapshot_row = local_system.artifacts.latest(run_id, "input-snapshot.json")
snapshot_path = local_system.services.store.resolve(Path(snapshot_row["relative_path"]))
snapshot = json.loads(snapshot_path.read_text())
product_path = local_system.services.store.resolve(Path(snapshot["images"][0]["path"]))

def decode_data_url(item: dict[str, object]) -> bytes:
    url = item["image_url"]["url"]
    return base64.b64decode(url.split(",", 1)[1])

assert decode_data_url(content[1]) == board_path.read_bytes()
assert decode_data_url(content[2]) == product_path.read_bytes()
assert local_system.seedance_create_calls == 1
```

- [ ] **Step 2: Run the focused E2E test and verify it sees only one image**

Run: `PYTHONPATH=src /Users/juzhi/Documents/ai视频/.venv/bin/python -m pytest tests/e2e/test_mocked_flow.py::test_offline_flow_reaches_completed_once -v`

Expected: FAIL because the current request contains only text and the selected product image.

- [ ] **Step 3: Require the board and first product image in `submit_seedance`**

Resolve all three inputs before beginning an external attempt:

```python
prompt = self._path(run_id, "seedance-prompt.txt")
board = self._path(run_id, "board.png")
snapshot_path = self._path(run_id, "input-snapshot.json")
if prompt is None or board is None or snapshot_path is None:
    raise RuntimeError("Seedance inputs missing")

snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
if not snapshot["images"]:
    raise RuntimeError("Seedance product image missing")
product_image = self.store.resolve(Path(snapshot["images"][0]["path"]))
```

Build the deterministic request content:

```python
content: list[dict[str, object]] = [
    {"type": "text", "text": prompt.read_text(encoding="utf-8")},
    {
        "type": "image_url",
        "image_url": {"url": self._data_url(board)},
        "role": "reference_image",
    },
    {
        "type": "image_url",
        "image_url": {"url": self._data_url(product_image)},
        "role": "reference_image",
    },
]
```

Remove `_select_paths` from the Seedance submission path; other consumers may retain the helper. Keep the existing canonical request fingerprint, attempt idempotency, duration, ratio, resolution, and audio fields unchanged.

- [ ] **Step 4: Add missing-input failure coverage**

Create a workflow-stage test that builds all local artifacts through prompt compilation, removes the temporary board file, and directly calls the existing submit handler:

```python
def test_seedance_submission_requires_the_generated_board(local_system) -> None:
    product_id = local_system.create_confirmed_product()
    run_id = local_system.create_run(product_id)
    handlers = local_system.services.worker.handlers
    for stage in (
        "prepare_input",
        "generate_creative_plan",
        "compile_board_prompt",
        "generate_board",
        "generate_storyboard",
        "compile_seedance_prompt",
    ):
        handlers[stage](run_id)

    board_row = local_system.artifacts.latest(run_id, "board.png")
    board_path = local_system.services.store.resolve(Path(board_row["relative_path"]))
    board_path.unlink()

    with pytest.raises(RuntimeError, match="Seedance inputs missing"):
        handlers["submit_seedance"](run_id)
    assert local_system.seedance_create_calls == 0
```

This deletes only a pytest temporary artifact and does not touch workspace or user data.

- [ ] **Step 5: Run E2E and workflow integration tests**

Run: `PYTHONPATH=src /Users/juzhi/Documents/ai视频/.venv/bin/python -m pytest tests/e2e/test_mocked_flow.py tests/integration/test_workflow.py -q`

Expected: PASS; exactly one Seedance task is created and it contains exactly two reference images in the designed order.

- [ ] **Step 6: Commit actual board upload behavior**

```bash
git add src/video_director/workflow.py tests/e2e/test_mocked_flow.py tests/integration/test_workflow.py
git commit -m "fix: upload board and product image to Seedance"
```

### Task 4: Complete verification and local delivery

**Files:**
- Verify only unless a test exposes a defect.

**Interfaces:**
- Consumes: all prior tasks and the previously completed character soft-preference commits.
- Produces: a verified local `main` and restarted backend without a paid model request.

- [ ] **Step 1: Run the full automated suite**

Run: `PYTHONPATH=src /Users/juzhi/Documents/ai视频/.venv/bin/python -m pytest -q`

Expected: all tests PASS; the paid smoke test remains skipped.

- [ ] **Step 2: Run Ruff and diff validation**

Run: `/Users/juzhi/Documents/ai视频/.venv/bin/ruff check . && git diff main...HEAD --check && git status --short`

Expected: Ruff reports `All checks passed!`, diff check exits zero, and no tracked files are uncommitted.

- [ ] **Step 3: Review requirements against the final diff**

Confirm from `git diff main...HEAD` and targeted `rg` scans:

```bash
rg -n '@参考产品图' src tests
rg -n 'run\[.?character_prompt|character_prompt=str' src/video_director
```

Expected: `@参考产品图` appears only in the compatibility-normalization branch and negative assertions, never in current prompts, compiled output, or fake provider output. Raw character input appears only in creative planning and preset history, never in board/storyboard/Seedance compilation.

- [ ] **Step 4: Finish the branch using the approved local-merge path**

Use `superpowers:finishing-a-development-branch`. After the user selects local merge, merge `codex/soft-character-preference` into `main`, rerun the full suite from the merged checkout, then remove the owned worktree and delete the merged feature branch.

- [ ] **Step 5: Restart and health-check the backend**

Stop only the known backend process/session, restart it with the existing project command, and verify `http://127.0.0.1:8765/`, `/runs/new`, and the quick-batch confirmation entry respond. Do not submit a form or call a paid provider.

- [ ] **Step 6: State the new-task boundary**

Tell the user that the new prompts and dual-reference Seedance request apply only to newly created tasks; old external task retries cannot replace their stored prompt or reference images.
