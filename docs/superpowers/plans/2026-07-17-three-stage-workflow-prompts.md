# Three-Stage Product Video Prompt Workflow Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Upgrade the local video workflow so it produces a complete Chinese production-board prompt, generates the board from one bounded product reference image, and compiles an eight-shot Malaysian TikTok video prompt within 1900 characters while preserving the CNY 7 estimated budget ceiling.

**Architecture:** Keep the existing structured `CreativePlan` → deterministic compiler → image board → structured `Storyboard` → deterministic compiler pipeline. Add focused prompt constants, richer schemas, hard local validation, a single in-memory bounded image reference, and cost-profile checks instead of relying on model compliance alone.

**Tech Stack:** Python 3.12, Pydantic 2, OpenAI Python SDK 2, Pillow, pytest, existing SQLite/artifact workflow.

## Global Constraints

- Target country is Malaysia and spoken dialogue is natural Malaysian Bahasa Melayu.
- Board headings, annotations, information cards, and dialogue translations are Chinese.
- Creative stage generates text/JSON only; it must not generate an image.
- Board contains exactly eight illustrated shot thumbnails.
- Storyboard contains exactly eight contiguous shots covering 0–15 seconds.
- Shots 1 and 2 contain no target product; shot 3 is the first product appearance.
- Board generation uploads exactly one product image whose longest edge is at most 1024 px.
- Board output is one 1536×864 low-quality image.
- Compiled video prompt is no longer than 1900 Unicode characters.
- Final video remains realistic live action, 9:16 TikTok, with generated speech/audio and no subtitles, titles, stickers, labels, or watermark.
- Estimated total cost remains at or below CNY 7.00: Seedance estimate CNY 5.75 plus OpenAI allowance CNY 1.25.
- Preserve unrelated existing working-tree changes. Shared dirty files must not be committed wholesale.

---

### Task 1: Rich Eight-Shot Schemas

**Files:**
- Modify: `src/video_director/models.py:20-105`
- Modify: `tests/conftest.py`
- Modify: `tests/unit/test_compiler.py`
- Modify: `tests/integration/test_web.py`
- Modify: `tests/integration/test_providers.py`

**Interfaces:**
- Consumes: existing Pydantic `ProductAnalysis` and provider structured parsing.
- Produces: `ShotOutline`, expanded `CreativePlan`, expanded `Shot`, exact-eight `StoryboardDraft`, `normalize_storyboard(draft: StoryboardDraft) -> Storyboard`.

- [ ] **Step 1: Write failing schema tests**

Add tests that build eight-shot plans/storyboards and assert exact cardinality and product appearance policy:

```python
def test_creative_plan_requires_eight_ordered_shot_outlines(creative_plan):
    assert [item.number for item in creative_plan.shot_outline] == list(range(1, 9))


def test_storyboard_schema_requires_exactly_eight_shots():
    shots_schema = StoryboardDraft.model_json_schema()["properties"]["shots"]
    assert shots_schema["minItems"] == 8
    assert shots_schema["maxItems"] == 8
```

Update fixtures so each `CreativePlan` contains the new required fields and every valid `Storyboard` contains eight shots. Use contiguous boundaries `(0, 1.5, 3, 5, 7, 9, 11, 13, 15)` and give shot 3 the first `@参考产品图` alias.

- [ ] **Step 2: Run tests and verify RED**

Run:

```bash
pytest tests/unit/test_compiler.py tests/integration/test_providers.py tests/integration/test_web.py -q
```

Expected: failures because `ShotOutline` and the expanded required fields do not exist and `StoryboardDraft` still allows 3–12 shots.

- [ ] **Step 3: Implement the schema changes**

Add these interfaces in `models.py`:

```python
class ShotOutline(BaseModel):
    model_config = ConfigDict(extra="forbid")

    number: int = Field(ge=1, le=8)
    visual: str = Field(min_length=1)
    dialogue_ms_my: str
    selling_point: str = Field(min_length=1)


class CreativePlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hook: str = Field(min_length=1)
    usage_scenario: str = Field(min_length=1)
    pain_points: list[str] = Field(min_length=1)
    selling_points: list[str] = Field(min_length=1)
    theme: str = Field(min_length=1)
    plot: str = Field(min_length=1)
    protagonist: str = Field(min_length=1)
    locations: list[str] = Field(min_length=1)
    film_style: str = Field(min_length=1)
    camera_language: str = Field(min_length=1)
    lighting: str = Field(min_length=1)
    color_palette: str = Field(min_length=1)
    composition: str = Field(min_length=1)
    shot_count: Literal[8]
    output_format: str = Field(min_length=1)
    shot_outline: list[ShotOutline] = Field(min_length=8, max_length=8)

    @model_validator(mode="after")
    def validate_outline(self) -> "CreativePlan":
        if [item.number for item in self.shot_outline] != list(range(1, 9)):
            raise ValueError("shot outline numbers must be 1 through 8")
        return self
```

Expand `Shot` with required `scene`, `camera_rhythm`, `dialogue_zh`, `selling_point`, and `transition` strings. Change `StoryboardDraft.shots` to `Field(min_length=8, max_length=8)`. Keep normalization deterministic: sort, scale durations to exactly 15 seconds, remove `@参考产品图` from shots 1–2, and force it onto shot 3.

- [ ] **Step 4: Run focused tests and verify GREEN**

Run the same pytest command. Expected: all selected tests pass.

- [ ] **Step 5: Preserve dirty working-tree ownership**

Do not commit this task because `models.py` and related fixtures already contain user-owned uncommitted work. Record the focused test result for final handoff.

---

### Task 2: Central Prompt Instructions and Deterministic Compilers

**Files:**
- Create: `src/video_director/prompts.py`
- Modify: `src/video_director/compiler.py`
- Modify: `tests/unit/test_compiler.py`

**Interfaces:**
- Produces: `CREATIVE_PLAN_INSTRUCTIONS: str`, `STORYBOARD_INSTRUCTIONS: str`, `compile_board_prompt(plan, product) -> str`, `compile_seedance_prompt(storyboard, product, creative_request) -> str`.

- [ ] **Step 1: Write failing prompt compiler tests**

Add exact invariant tests:

```python
def test_board_prompt_contains_required_chinese_modules(creative_plan, product_analysis):
    prompt = compile_board_prompt(creative_plan, product_analysis)
    for phrase in (
        "项目标题栏", "主角设定", "场景与美术设计", "8个分镜画面",
        "信息卡片区", "镜头1和镜头2不得出现产品", "镜头3首次出现产品",
        "所有说明文字使用中文", "人物对白使用马来西亚马来语",
    ):
        assert phrase in prompt


def test_seedance_prompt_is_detailed_and_within_1900_characters(
    storyboard, product_analysis
):
    prompt = compile_seedance_prompt(storyboard, product_analysis, "换场景和钩子" * 200)
    assert len(prompt) <= 1900
    assert all(f"镜头{i}" in prompt for i in range(1, 9))
    assert "镜头1、2不得出现目标产品" in prompt
    assert "镜头3首次出现目标产品" in prompt
```

- [ ] **Step 2: Run tests and verify RED**

Run:

```bash
pytest tests/unit/test_compiler.py -q
```

Expected: required Chinese modules are absent and the long creative request makes the current prompt exceed 1900 characters.

- [ ] **Step 3: Add complete system instructions**

Create `prompts.py` with two complete Chinese constants. `CREATIVE_PLAN_INSTRUCTIONS` must explicitly require: Malaysia, TikTok, 15 seconds, a changed use scenario and changed hook, verified product facts only, Chinese board metadata, Malaysian Malay dialogue, exactly eight outlines, and no image generation. `STORYBOARD_INSTRUCTIONS` must explicitly require: board-image continuity, realistic live-action execution, exact 15 seconds/eight shots, detailed acting/camera/rhythm/light/audio/transition fields, no product in shots 1–2, first product in shot 3, and no on-screen text.

- [ ] **Step 4: Implement board prompt compilation**

Build a Chinese prompt with fixed sections in this order:

```python
sections = [
    "【任务】生成一张16:9电影级画板/分镜脚本板/production board。",
    "【重要】这不是普通海报，也不是单张产品图。",
    "【产品外观锁定】" + product.appearance_lock,
    "【市场与语言】目标国家：马来西亚；所有说明文字使用中文；人物对白使用马来西亚马来语。",
    f"【前三秒钩子】{plan.hook}",
    f"【新使用场景线】{plan.usage_scenario}",
    f"【主题/剧情】{plan.theme}；{plan.plot}",
    f"【主角设定】{plan.protagonist}",
    f"【场景】{'；'.join(plan.locations)}",
    f"【电影类型】{plan.film_style}",
    f"【镜头语言】{plan.camera_language}",
    f"【光影】{plan.lighting}",
    f"【色调】{plan.color_palette}",
    f"【构图】{plan.composition}",
]
```

Append eight numbered shot lines from `plan.shot_outline`, then append the exact board layout and negative constraints from the approved design.

- [ ] **Step 5: Implement bounded video prompt compilation**

Add local helpers that collapse whitespace and bound individual fields before assembly:

```python
def _compact(value: str, limit: int) -> str:
    value = " ".join(value.split())
    return value if len(value) <= limit else value[: limit - 1] + "…"
```

Use limits that guarantee the assembled prompt stays below 1900 characters while preserving all eight shot lines. Each line must include time, scene/framing, action, camera move/rhythm, lighting, Malay dialogue plus Chinese meaning, sound/transition, selling point, and asset aliases. Append fixed Chinese rules last and raise `ValueError` if a programming change ever makes the result exceed 1900 characters.

- [ ] **Step 6: Run tests and verify GREEN**

Run:

```bash
pytest tests/unit/test_compiler.py -q
ruff check src/video_director/prompts.py src/video_director/compiler.py tests/unit/test_compiler.py
```

Expected: all tests pass and Ruff reports no errors.

- [ ] **Step 7: Commit clean files only if isolated**

If `compiler.py` and its test remained clean before this task, commit only these files plus the new `prompts.py`. Otherwise leave them uncommitted to avoid absorbing user changes.

---

### Task 3: One Bounded Product Reference Within the CNY 7 Profile

**Files:**
- Modify: `src/video_director/config.py:20-149`
- Modify: `src/video_director/providers/openai_provider.py:1-112`
- Modify: `.env.example`
- Modify: `tests/unit/test_foundation.py`
- Modify: `tests/integration/test_providers.py`

**Interfaces:**
- Consumes: `Settings`, one product image path.
- Produces: `_prepare_board_reference(path: Path) -> tuple[str, bytes, str]` and `generate_board(prompt, image_paths) -> bytes` using `images.edit`.

- [ ] **Step 1: Write failing budget and reference-image tests**

Add assertions that defaults are reference-enabled and total CNY 7.00, then inspect the fake Image API request:

```python
def test_reference_board_profile_stays_within_seven_yuan(settings):
    assert settings.openai_board_use_reference_images is True
    assert settings.openai_cost_allowance_cny == 1.25
    assert settings.estimated_run_cost_cny == 7.0
    settings.assert_budget_profile()


def test_openai_board_edits_one_bounded_reference(tmp_path, settings, fake_client):
    source = tmp_path / "product.png"
    Image.new("RGB", (2400, 1200), "red").save(source)
    provider = OpenAIProvider(settings, fake_client)
    assert provider.generate_board("prompt", [source]) == b"board"
    assert fake_client.images.edit_kwargs["size"] == "1536x864"
    assert len(fake_client.images.edit_kwargs["image"]) == 1
```

The fake edit method must decode the uploaded PNG and assert `max(image.size) <= 1024`.

- [ ] **Step 2: Run tests and verify RED**

Run:

```bash
pytest tests/unit/test_foundation.py tests/integration/test_providers.py -q
```

Expected: defaults still disable reference images, estimated cost is CNY 6.10, and provider calls `images.generate` instead of `images.edit`.

- [ ] **Step 3: Update bounded budget defaults**

Set:

```python
openai_board_use_reference_images: bool = True
openai_cost_allowance_cny: float = Field(default=1.25, ge=0)
```

Update `.env.example` to the same values. Change `assert_budget_profile()` to require exactly one low-detail vision image, low image quality, reference images enabled, Seedance Mini 480p/15s, two Seedance reference slots, `max_run_cost_cny <= 7.0`, and `estimated_run_cost_cny <= max_run_cost_cny`.

- [ ] **Step 4: Implement in-memory reference preprocessing**

Use Pillow without writing a derived file:

```python
@staticmethod
def _prepare_board_reference(path: Path) -> tuple[str, bytes, str]:
    with Image.open(path) as source:
        image = ImageOps.exif_transpose(source).convert("RGBA")
        image.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
        output = BytesIO()
        image.save(output, format="PNG", optimize=True)
    return ("product-reference.png", output.getvalue(), "image/png")
```

`generate_board` must reject an empty image list, select only the first image, call `client.images.edit` with a one-item image list, `size="1536x864"`, and configured low quality. Remove the generation-only branch from the active budget profile.

- [ ] **Step 5: Run tests and verify GREEN**

Run:

```bash
pytest tests/unit/test_foundation.py tests/integration/test_providers.py -q
ruff check src/video_director/config.py src/video_director/providers/openai_provider.py tests/unit/test_foundation.py tests/integration/test_providers.py
```

Expected: tests pass, uploaded image is bounded, and total estimate remains CNY 7.00.

- [ ] **Step 6: Preserve dirty working-tree ownership**

Do not commit this task because all shared files already contain user-owned uncommitted work.

---

### Task 4: Wire the Three Prompts Through the Workflow

**Files:**
- Modify: `src/video_director/workflow.py:154-249`
- Modify: `tests/e2e/test_mocked_flow.py`
- Modify: `tests/integration/test_web.py`

**Interfaces:**
- Consumes: `CREATIVE_PLAN_INSTRUCTIONS`, `STORYBOARD_INSTRUCTIONS`, product snapshot JSON, board PNG.
- Produces: `creative-plan.json`, `board-prompt.txt`, `board.png`, `storyboard.json`, `seedance-prompt.txt` with the approved semantics.

- [ ] **Step 1: Write failing workflow assertions**

Enhance the fake OpenAI provider to record structured calls and board inputs. Assert:

```python
assert "不要生成图片" in fake_openai.structured_calls[0][1]
assert "更换使用场景线" in fake_openai.structured_calls[0][1]
assert "8个连续镜头" in fake_openai.structured_calls[1][1]
assert len(fake_openai.board_image_paths) == 1
assert len(json.loads(storyboard_path.read_text())["shots"]) == 8
assert len(seedance_prompt_path.read_text()) <= 1900
```

- [ ] **Step 2: Run tests and verify RED**

Run:

```bash
pytest tests/e2e/test_mocked_flow.py tests/integration/test_web.py -q
```

Expected: current hard-coded English instructions lack the approved requirements and fixtures still return three shots.

- [ ] **Step 3: Wire prompt constants and complete inputs**

Import both constants from `video_director.prompts`. In `generate_creative_plan`, pass `CREATIVE_PLAN_INSTRUCTIONS` and a Chinese input containing product name, serialized confirmed analysis, and the user's simple request. In `generate_storyboard`, pass `STORYBOARD_INSTRUCTIONS`, the complete `creative-plan.json`, and only the generated board image. Keep the product reference out of the storyboard GPT input so its visual source is the board, while the later Seedance request still receives both board and product image.

- [ ] **Step 4: Run workflow tests and verify GREEN**

Run the same pytest command. Expected: both tests pass.

- [ ] **Step 5: Preserve dirty working-tree ownership**

Do not commit this task because workflow and web tests already contain user-owned uncommitted work.

---

### Task 5: Full Verification and Delivery

**Files:**
- Verify all modified source and test files.
- Deliver the existing Mermaid flowchart and the three exact prompts in the final response.

**Interfaces:**
- Produces: passing repository checks and user-facing prompt package.

- [ ] **Step 1: Run focused prompt and budget tests**

```bash
pytest tests/unit/test_compiler.py tests/unit/test_foundation.py tests/integration/test_providers.py tests/e2e/test_mocked_flow.py -q
```

Expected: all selected tests pass.

- [ ] **Step 2: Run the full test suite**

```bash
pytest -q
```

Expected: all tests pass with no failures.

- [ ] **Step 3: Run static checks**

```bash
ruff check src tests
git diff --check
```

Expected: both commands exit 0.

- [ ] **Step 4: Audit final invariants directly**

Run a small Python command that constructs the test fixtures and prints: board prompt module presence, storyboard shot count, product alias first index, seedance prompt length, and estimated cost. Expected values are `True`, `8`, `3`, at most `1900`, and `7.0`.

- [ ] **Step 5: Review the working diff**

Confirm no product-library, queue, polling, download, UI-layout, or unrelated user-owned changes were overwritten. Do not stage or commit shared dirty files.

- [ ] **Step 6: Deliver**

Return a concise Chinese summary, clickable modified-file links, verification results, the Mermaid workflow diagram, and three copy-ready prompts: 创意方案 GPT、视觉画板 GPT、连续分镜 GPT.
