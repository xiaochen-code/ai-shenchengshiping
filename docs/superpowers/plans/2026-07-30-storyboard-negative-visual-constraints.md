# Storyboard Negative Visual Constraints Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the existing storyboard GPT generate one video-wide negative prompt and one video-wide forbidden-visual prompt, preserve both through normalization and artifacts, and include both in the text sent to Seedance without exceeding 1900 characters.

**Architecture:** Extend the existing `StoryboardDraft`/`Storyboard` structured contract with two bounded top-level strings. Keep the current single OpenAI storyboard call and current Seedance request shape; the compiler renders the new fields as labeled text lines before the eight shots and reserves their character budget during both normal and tight compaction.

**Tech Stack:** Python 3.12, Pydantic 2 structured models, OpenAI Responses structured parsing, existing Seedance text-content request, pytest, Ruff.

## Global Constraints

- Put this exact user task at the start of `STORYBOARD_INSTRUCTIONS`: `根据这张画板，帮我生成15秒的分镜头，要有人物说话的声音，要详细到每一步，拍摄镜头、运镜的节奏，无限接近于真实拍摄,镜头一和镜头二不要出现我的产品，带有负面提示词和禁止出现画面的提示词，1900字以内`
- Keep exactly eight contiguous shots covering `0–15` seconds.
- Shots 1 and 2 must not contain the product; shot 3 is the first product shot.
- Add exactly two video-wide structured fields: `negative_prompt` and `forbidden_visuals`.
- Both fields are required non-empty strings with a maximum length of 120 characters each.
- The final readable Seedance text prompt, not raw `storyboard.json`, must be at most 1900 characters.
- Never omit either labeled constraint during tight compaction.
- Keep product `forbidden_claims` separate as `禁用宣称`.
- Do not add provider calls, database migrations, API fields, paid smoke tests, dependencies, or unrelated refactors.
- Preserve the current character asset as `@图片1` and the product image as `@图片2`.
- Do not stage or modify the existing unrelated dirty file `docs/superpowers/specs/2026-07-30-seedance-safety-constraints-design.md`.
- Run only fake-provider/local tests; do not invoke real OpenAI, GPT Image, or Seedance generation.
- Use `PYTHONPATH=src /Users/juzhi/Documents/ai视频/.venv/bin/python -m pytest` for tests and `/Users/juzhi/Documents/ai视频/.venv/bin/ruff` for lint. If `.venv/bin/python` is absent, run `./scripts/setup.command` once before the first test.

---

## File Map

- Modify `src/video_director/models.py`: define and validate the two top-level storyboard fields; preserve them in `normalize_storyboard`.
- Modify `src/video_director/prompts.py`: put the user's exact task first and instruct the GPT how to populate the two structured fields.
- Modify `src/video_director/compiler.py`: reserve prompt budget and render the two labeled lines into Seedance text.
- Modify `tests/unit/test_compiler.py`: cover Schema bounds, normalization preservation, prompt contract, compiler placement, separation from claims, and 1900-character compaction.
- Modify `tests/integration/test_providers.py`: make the structured-provider fake return both fields and verify normalization keeps them.
- Modify `tests/conftest.py`: make the shared offline storyboard fixture satisfy the new required contract.
- Modify `tests/integration/test_web.py`: update the web test fake storyboard to satisfy the new required contract.
- Modify `tests/e2e/test_mocked_flow.py`: prove the actual offline Seedance request text includes both generated constraints with no extra provider call.

---

### Task 1: Extend the storyboard structured contract

**Files:**
- Modify: `src/video_director/models.py:80-144`
- Modify: `tests/unit/test_compiler.py:16-55,128-143,414-437`
- Modify: `tests/integration/test_providers.py:20-58,153-166`
- Modify: `tests/conftest.py:64-96`
- Modify: `tests/integration/test_web.py:80-111`

**Interfaces:**
- Consumes: existing `StoryboardDraft(total_duration: Literal[15], shots: list[Shot])` and `normalize_storyboard(draft: StoryboardDraft) -> Storyboard`.
- Produces: `StoryboardDraft.negative_prompt: str`, `StoryboardDraft.forbidden_visuals: str`, inherited unchanged by `Storyboard`; `normalize_storyboard` returns both input strings unchanged.

- [ ] **Step 1: Add failing Schema and normalization tests**

In `tests/unit/test_compiler.py`, add:

```python
def test_storyboard_schema_requires_bounded_global_visual_constraints() -> None:
    schema = StoryboardDraft.model_json_schema()
    required = set(schema["required"])

    assert {"negative_prompt", "forbidden_visuals"} <= required
    for field_name in ("negative_prompt", "forbidden_visuals"):
        field_schema = schema["properties"][field_name]
        assert field_schema["minLength"] == 1
        assert field_schema["maxLength"] == 120
```

Update `test_provider_storyboard_is_normalized_before_policy_validation` so its draft includes explicit values and the result must preserve them:

```python
    draft = StoryboardDraft(
        total_duration=15,
        negative_prompt="低清晰度、画面抖动、闪烁、人物或产品形变",
        forbidden_visuals="镜头1和镜头2出现产品、额外人物、危险违法行为",
        shots=[make_shot(number, start, end, product=True) for number, start, end in specs],
    )

    result = normalize_storyboard(draft)

    assert result.negative_prompt == draft.negative_prompt
    assert result.forbidden_visuals == draft.forbidden_visuals
```

- [ ] **Step 2: Run the new tests and verify they fail for the missing fields**

Run:

```bash
PYTHONPATH=src /Users/juzhi/Documents/ai视频/.venv/bin/python -m pytest \
  tests/unit/test_compiler.py::test_storyboard_schema_requires_bounded_global_visual_constraints \
  tests/unit/test_compiler.py::test_provider_storyboard_is_normalized_before_policy_validation -q
```

Expected: FAIL because the Schema lacks `negative_prompt`/`forbidden_visuals`, and the current `StoryboardDraft` rejects them as extra fields.

- [ ] **Step 3: Add the two fields and preserve them during normalization**

Change `StoryboardDraft` in `src/video_director/models.py` to:

```python
class StoryboardDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total_duration: Literal[15]
    negative_prompt: str = Field(min_length=1, max_length=120)
    forbidden_visuals: str = Field(min_length=1, max_length=120)
    shots: list[Shot] = Field(min_length=8, max_length=8)
```

Change the final return in `normalize_storyboard` to:

```python
    return Storyboard(
        total_duration=15,
        negative_prompt=draft.negative_prompt,
        forbidden_visuals=draft.forbidden_visuals,
        shots=normalized,
    )
```

- [ ] **Step 4: Update every test fixture that constructs a storyboard**

In `tests/unit/test_compiler.py`, define reusable fixture strings next to the imports:

```python
NEGATIVE_PROMPT = (
    "低清晰度、画面抖动、闪烁、人物或产品形变、肢体异常、身份漂移、"
    "卡通化、错误文字、字幕、水印"
)
FORBIDDEN_VISUALS = (
    "镜头1和镜头2出现产品、额外人物、人物替换、危险违法行为、色情裸露、"
    "血腥暴力、未成年人敏感场景"
)
```

After updating `valid_storyboard`, add runtime validation coverage:

```python
@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("negative_prompt", ""),
        ("negative_prompt", "负" * 121),
        ("forbidden_visuals", ""),
        ("forbidden_visuals", "禁" * 121),
    ],
)
def test_storyboard_rejects_invalid_global_visual_constraints(
    field_name: str,
    value: str,
) -> None:
    payload = valid_storyboard().model_dump()
    payload[field_name] = value

    with pytest.raises(ValidationError):
        Storyboard.model_validate(payload)
```

Update `valid_storyboard` and the direct verbose `Storyboard(...)` construction:

```python
    return Storyboard(
        total_duration=15,
        negative_prompt=NEGATIVE_PROMPT,
        forbidden_visuals=FORBIDDEN_VISUALS,
        shots=[
            make_shot(
                number,
                boundaries[number - 1],
                boundaries[number],
                product=number >= 3 or (number == 1 and product_in_shot_one),
                action="product reveal" if number >= 3 else "problem hook",
            )
            for number in range(1, 9)
        ],
    )

    storyboard = Storyboard(
        total_duration=15,
        negative_prompt=NEGATIVE_PROMPT,
        forbidden_visuals=FORBIDDEN_VISUALS,
        shots=shots,
    )
```

In `tests/conftest.py`, insert these exact fields between `total_duration` and `shots` in `storyboard()`:

```python
negative_prompt="低清晰度、画面抖动、闪烁、人物或产品形变、字幕、水印",
forbidden_visuals="镜头1和镜头2出现产品、额外人物、危险违法行为、色情裸露、血腥暴力",
```

In `tests/integration/test_web.py`, insert these exact fields between `total_duration` and `shots` in the `Storyboard` returned by `FakeOpenAI.structured`:

```python
negative_prompt="低清晰度、画面抖动、闪烁、人物或产品形变、字幕、水印",
forbidden_visuals="镜头1和镜头2出现产品、额外人物、危险违法行为、色情裸露、血腥暴力",
```

In `tests/integration/test_providers.py`, insert these exact fields between `total_duration` and `shots` in the `StoryboardDraft` returned by `FakeResponses.parse`:

```python
negative_prompt="低清晰度、画面抖动、闪烁、人物或产品形变、字幕、水印",
forbidden_visuals=(
    "镜头1和镜头2出现产品、额外人物、危险违法行为、"
    "色情裸露、血腥暴力"
),
```

Extend `test_openai_provider_gives_storyboard_a_larger_output_budget`:

```python
    assert result.negative_prompt == "低清晰度、画面抖动、闪烁、人物或产品形变、字幕、水印"
    assert "镜头1和镜头2出现产品" in result.forbidden_visuals
```

- [ ] **Step 5: Run the model and provider tests**

Run:

```bash
PYTHONPATH=src /Users/juzhi/Documents/ai视频/.venv/bin/python -m pytest \
  tests/unit/test_compiler.py \
  tests/integration/test_providers.py \
  tests/integration/test_web.py -q
```

Expected: PASS. No test in Task 1 requires the compiler to render the new fields yet.

- [ ] **Step 6: Commit the structured-contract change**

```bash
git add \
  src/video_director/models.py \
  tests/unit/test_compiler.py \
  tests/integration/test_providers.py \
  tests/conftest.py \
  tests/integration/test_web.py
git commit -m "feat: add storyboard visual constraint fields"
```

---

### Task 2: Replace the storyboard GPT task while preserving machine contracts

**Files:**
- Modify: `src/video_director/prompts.py:31-55`
- Modify: `tests/unit/test_compiler.py:260-279`
- Modify: `tests/e2e/test_mocked_flow.py:17-26`

**Interfaces:**
- Consumes: `OpenAIProvider.structured(Storyboard, instructions, text, [board])` and the Task 1 `StoryboardDraft` field names.
- Produces: `STORYBOARD_INSTRUCTIONS: str` whose first line is the user's exact task and whose structured-output rules require `negative_prompt` and `forbidden_visuals`.

- [ ] **Step 1: Write failing prompt-contract tests**

In `tests/unit/test_compiler.py`, update `test_prompt_module_contains_complete_workflow_instructions`:

```python
    exact_task = (
        "根据这张画板，帮我生成15秒的分镜头，要有人物说话的声音，要详细到每一步，"
        "拍摄镜头、运镜的节奏，无限接近于真实拍摄,镜头一和镜头二不要出现我的产品，"
        "带有负面提示词和禁止出现画面的提示词，1900字以内"
    )
    assert prompts.STORYBOARD_INSTRUCTIONS.startswith(exact_task)
    assert "negative_prompt" in prompts.STORYBOARD_INSTRUCTIONS
    assert "forbidden_visuals" in prompts.STORYBOARD_INSTRUCTIONS
    assert "各自最多 120 个字符" in prompts.STORYBOARD_INSTRUCTIONS
```

In `tests/e2e/test_mocked_flow.py`, extend `test_offline_flow_reaches_completed_once`:

```python
    exact_task = (
        "根据这张画板，帮我生成15秒的分镜头，要有人物说话的声音，要详细到每一步，"
        "拍摄镜头、运镜的节奏，无限接近于真实拍摄,镜头一和镜头二不要出现我的产品，"
        "带有负面提示词和禁止出现画面的提示词，1900字以内"
    )
    assert storyboard_call[1].startswith(exact_task)
    assert "negative_prompt" in storyboard_call[1]
    assert "forbidden_visuals" in storyboard_call[1]
```

- [ ] **Step 2: Run the prompt tests and verify they fail**

Run:

```bash
PYTHONPATH=src /Users/juzhi/Documents/ai视频/.venv/bin/python -m pytest \
  tests/unit/test_compiler.py::test_prompt_module_contains_complete_workflow_instructions \
  tests/e2e/test_mocked_flow.py::test_offline_flow_reaches_completed_once -q
```

Expected: FAIL because the current instructions do not start with the exact task and do not name the new fields.

- [ ] **Step 3: Replace `STORYBOARD_INSTRUCTIONS` with the approved prompt**

Use this complete value in `src/video_director/prompts.py`:

```python
STORYBOARD_INSTRUCTIONS = """
根据这张画板，帮我生成15秒的分镜头，要有人物说话的声音，要详细到每一步，拍摄镜头、运镜的节奏，无限接近于真实拍摄,镜头一和镜头二不要出现我的产品，带有负面提示词和禁止出现画面的提示词，1900字以内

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
10. 顶层 negative_prompt 必须填写全片负面提示词，聚焦低清晰度、画面抖动、闪烁、人物或产品形变、肢体异常、身份漂移、卡通化、错误文字、字幕和水印等不希望出现的生成结果。
11. 顶层 forbidden_visuals 必须填写全片禁止出现画面，聚焦镜头1和镜头2产品提前出现、额外人物、人物替换、危险违法行为、色情裸露、血腥暴力、未成年人敏感场景及与画板或产品事实冲突的画面。
12. negative_prompt 和 forbidden_visuals 都使用精炼中文短语，各自最多 120 个字符，不得为空，不得重复逐镜头正文；这些约束只用于减少错误画面，不得用于绕过或削弱平台内容审核。
13. 使结构化结果便于系统编译成 1900 字符以内的 Seedance 可读文字提示词；1900 字限制不适用于包含字段名的原始 JSON。只返回结构化数据，不要添加 Schema 之外的字段。
""".strip()
```

- [ ] **Step 4: Run the prompt and offline workflow tests**

Run:

```bash
PYTHONPATH=src /Users/juzhi/Documents/ai视频/.venv/bin/python -m pytest \
  tests/unit/test_compiler.py::test_prompt_module_contains_complete_workflow_instructions \
  tests/e2e/test_mocked_flow.py::test_offline_flow_reaches_completed_once -q
```

Expected: PASS.

- [ ] **Step 5: Commit the storyboard prompt change**

```bash
git add \
  src/video_director/prompts.py \
  tests/unit/test_compiler.py \
  tests/e2e/test_mocked_flow.py
git commit -m "feat: update continuous storyboard prompt"
```

---

### Task 3: Compile both constraints into Seedance text and verify end to end

**Files:**
- Modify: `src/video_director/compiler.py:18-57,177-222`
- Modify: `tests/unit/test_compiler.py:145-409`
- Modify: `tests/e2e/test_mocked_flow.py:9-62`

**Interfaces:**
- Consumes: `Storyboard.negative_prompt`, `Storyboard.forbidden_visuals`, and the unchanged `compile_seedance_prompt(storyboard, product, creative_request, *, protagonist, fixed_scene_prompt="") -> str`.
- Produces: a Seedance text prompt containing `【负面提示词】{negative_prompt}` and `【禁止出现画面】{forbidden_visuals}` before `镜头1`, while preserving `MAX_VIDEO_PROMPT_CHARS == 1900`.

- [ ] **Step 1: Write failing compiler placement and separation assertions**

Extend `test_fixed_rules_are_appended_after_creative_content` in `tests/unit/test_compiler.py`:

```python
    assert f"【负面提示词】{NEGATIVE_PROMPT}" in prompt
    assert f"【禁止出现画面】{FORBIDDEN_VISUALS}" in prompt
    assert prompt.index("【负面提示词】") < prompt.index("镜头1 ")
    assert prompt.index("【禁止出现画面】") < prompt.index("镜头1 ")
    assert "禁用宣称：leakproof" in prompt
    assert "【禁止出现画面】leakproof" not in prompt
```

Extend `test_seedance_prompt_compacts_verbose_real_world_storyboard`:

```python
    assert f"【负面提示词】{NEGATIVE_PROMPT}" in prompt
    assert f"【禁止出现画面】{FORBIDDEN_VISUALS}" in prompt
    assert len(prompt) <= 1900
```

Extend `test_offline_flow_reaches_completed_once` in `tests/e2e/test_mocked_flow.py` after reading `seedance_prompt`:

```python
    assert "【负面提示词】低清晰度、画面抖动、闪烁" in seedance_prompt
    assert "【禁止出现画面】镜头1和镜头2出现产品" in seedance_prompt
    seedance_text = next(
        item["text"]
        for item in local_system.seedance_request["content"]
        if item["type"] == "text"
    )
    assert "【负面提示词】" in seedance_text
    assert "【禁止出现画面】" in seedance_text
    assert len(seedance_text) <= 1900
    assert local_system.openai.structured_calls[1][0] is not None
    assert len(local_system.openai.structured_calls) == 2
```

- [ ] **Step 2: Run the focused tests and verify the compiler assertions fail**

Run:

```bash
PYTHONPATH=src /Users/juzhi/Documents/ai视频/.venv/bin/python -m pytest \
  tests/unit/test_compiler.py::test_fixed_rules_are_appended_after_creative_content \
  tests/unit/test_compiler.py::test_seedance_prompt_compacts_verbose_real_world_storyboard \
  tests/e2e/test_mocked_flow.py::test_offline_flow_reaches_completed_once -q
```

Expected: FAIL because `_render_seedance_prompt` does not yet emit either labeled line.

- [ ] **Step 3: Reserve full budget for both fields**

Add these entries to both `_DEFAULT_VIDEO_LIMITS` and `_TIGHT_VIDEO_LIMITS` in `src/video_director/compiler.py`:

```python
    "negative_prompt": 120,
    "forbidden_visuals": 120,
```

Keep them at 120 in the tight limits so compaction never removes or shortens a valid structured value. If the focused compaction test exceeds 1900, reduce only these tight per-shot limits to the exact values below:

```python
    "scene": 7,
    "framing": 4,
    "action": 14,
    "camera_move": 5,
    "camera_rhythm": 3,
    "lighting": 5,
    "dialogue_zh": 4,
    "sound": 4,
    "transition": 4,
    "selling_point": 8,
    "asset_aliases": 8,
```

Do not reduce `negative_prompt` or `forbidden_visuals`.

- [ ] **Step 4: Render both labeled lines before the shot list**

In `_render_seedance_prompt`, immediately after `lines.extend(REFERENCE_RULES)`, add:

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

Do not add request keys in `workflow.py` or `providers/seedance.py`; the current `content` text item already carries the compiled prompt.

- [ ] **Step 5: Run compiler and offline end-to-end tests**

Run:

```bash
PYTHONPATH=src /Users/juzhi/Documents/ai视频/.venv/bin/python -m pytest \
  tests/unit/test_compiler.py \
  tests/integration/test_providers.py \
  tests/e2e/test_mocked_flow.py -q
```

Expected: PASS, with both constraint lines preserved in normal and tight compaction and in the fake Seedance request.

- [ ] **Step 6: Run full local verification**

Run:

```bash
PYTHONPATH=src /Users/juzhi/Documents/ai视频/.venv/bin/python -m pytest -q
/Users/juzhi/Documents/ai视频/.venv/bin/ruff check src tests
git diff --check
```

Expected:

- default pytest suite passes; the paid smoke test remains skipped;
- Ruff reports no errors;
- `git diff --check` reports no whitespace errors;
- no real provider request is made.

- [ ] **Step 7: Inspect the final diff and confirm unrelated dirty files are untouched**

Run:

```bash
git status --short
git diff -- \
  src/video_director/models.py \
  src/video_director/prompts.py \
  src/video_director/compiler.py \
  tests/unit/test_compiler.py \
  tests/integration/test_providers.py \
  tests/integration/test_web.py \
  tests/conftest.py \
  tests/e2e/test_mocked_flow.py
```

Expected: only the files listed in the File Map contain feature changes. The pre-existing safety-spec modification and unrelated untracked files remain unstaged.

- [ ] **Step 8: Commit the compiler and end-to-end change**

```bash
git add \
  src/video_director/compiler.py \
  tests/unit/test_compiler.py \
  tests/e2e/test_mocked_flow.py
git commit -m "feat: send storyboard constraints to Seedance"
```

- [ ] **Step 9: Record final evidence for handoff**

Run:

```bash
git log -3 --oneline
git status --short
```

Expected: three feature commits are visible in order, and only the known pre-existing unrelated changes remain in the working tree.
