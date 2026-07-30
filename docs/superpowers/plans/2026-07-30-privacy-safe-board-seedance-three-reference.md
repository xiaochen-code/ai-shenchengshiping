# Privacy-Safe Board and Seedance Three-Reference Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Generate one people-free production board and submit it to Seedance as the third reference image alongside the trusted character asset and product image while keeping generated audio enabled.

**Architecture:** Keep the existing ten-stage workflow and one GPT Image call. Strengthen `compile_board_prompt` so `board.png` contains only scenes, product staging, and shot composition; then pass that artifact to Seedance after the trusted character asset and product image. Compile explicit `@图片3` sequencing rules into the bounded Seedance prompt without adding automatic paid retries.

**Tech Stack:** Python 3.12, Pydantic Settings, OpenAI GPT Image provider, Volcengine Seedance content-generation API, pytest.

## Global Constraints

- Generate exactly one 16:9 board image per run.
- Board image regions must not contain people, faces, bodies, hands, skin, silhouettes, mannequins, person photos, or reflected people.
- Board character description remains text-only.
- Seedance references are ordered `@图片1` trusted character asset, `@图片2` product image, `@图片3` people-free board.
- Seedance remains 15 seconds, 9:16, 480P, and `generate_audio=true`.
- The compiled Seedance text remains at most 1900 characters.
- Do not add TTS, audio toggles, or automatic Seedance resubmission.
- Preserve unrelated dirty-worktree files.

---

## File Map

- `src/video_director/compiler.py`: compiles the privacy-safe board prompt and the bounded three-reference Seedance prompt.
- `src/video_director/workflow.py`: attaches `board.png` as the third Seedance `reference_image`.
- `src/video_director/config.py`: changes the supported reference-image count from two to three and updates user-facing board notes.
- `.env` and `.env.example`: configure three Seedance reference images for the local deployment and example setup.
- `tests/unit/test_compiler.py`: verifies board privacy rules, exact eight-shot structure, `@图片3` mapping, and prompt length.
- `tests/unit/test_foundation.py`: verifies the supported low-cost profile uses three references.
- `tests/e2e/test_mocked_flow.py`: verifies real artifact bytes and Seedance request ordering.

---

### Task 1: Compile a Single Privacy-Safe Production Board

**Files:**
- Modify: `tests/unit/test_compiler.py`
- Modify: `tests/e2e/test_mocked_flow.py`
- Modify: `src/video_director/compiler.py`

**Interfaces:**
- Consumes: `compile_board_prompt(plan: CreativePlan, product: ProductAnalysis, *, fixed_scene_prompt: str = "") -> str`
- Produces: one GPT Image prompt used by the existing `generate_board` stage to create `board.png`

- [ ] **Step 1: Replace the board-prompt expectations with privacy-safe requirements**

Add assertions equivalent to:

```python
for phrase in (
    "一张完整的16:9电影级画板",
    "正好8个镜头",
    "镜头1、镜头2、镜头3、镜头4、镜头5、镜头6、镜头7、镜头8",
    "主角设定只能作为文字信息卡出现",
    "不得出现任何人物、脸部、五官、身体、手、手臂、腿部、皮肤",
    "镜头1和镜头2不得出现目标产品",
    "镜头3首次展示目标产品",
):
    assert phrase in prompt
assert "真人写实商业广告人物设定" not in prompt
```

Update the character-preference E2E assertion so the board still contains the generated protagonist as text but also contains the people-free image rule.

- [ ] **Step 2: Run the focused tests and verify RED**

Run:

```bash
.venv/bin/pytest tests/unit/test_compiler.py::test_board_prompt_contains_required_chinese_modules tests/e2e/test_mocked_flow.py::test_character_preference_stays_soft_without_safety_rewrite -q
```

Expected: FAIL because the current board prompt asks for live-action character imagery and does not contain the approved privacy-safe wording.

- [ ] **Step 3: Replace `compile_board_prompt` content with the approved template**

Keep dynamic product facts and plan fields, but render the approved structure:

```python
lines = [
    "【任务】根据用户上传的产品图片、已确认产品事实、产品尺寸、创意方案和用户简单需求，生成一张完整的16:9电影级画板、分镜脚本板或Storyboard Production Board。",
    "这不是普通海报，也不是单张产品图，而是一张完整、专业、真实可拍的影视项目提案板、导演分镜板和TikTok短视频脚本板。",
    "【隐私安全人物规则】主角设定只能作为文字信息卡出现，用于说明年龄段、身份、服装、性格和使用场景。",
    "画板中的所有图片、缩略图、场景参考图和分镜画面均不得出现任何人物、脸部、五官、身体、手、手臂、腿部、皮肤、人物剪影、人物照片、人体模型或镜面中的人物倒影。",
    "【8个分镜要求】必须生成正好8个镜头，依次标注：镜头1、镜头2、镜头3、镜头4、镜头5、镜头6、镜头7、镜头8。",
]
```

Continue appending the exact product appearance lock, dimensions, allowed selling points, forbidden claims, plan theme/plot/protagonist/scene/style/camera/light/color/composition, fixed scene when present, and eight `shot_outline` text rows. Keep the output as one 16:9 image and require Chinese labels plus Malaysian Malay dialogue text.

- [ ] **Step 4: Run the focused tests and verify GREEN**

Run the Step 2 command.

Expected: both tests PASS.

- [ ] **Step 5: Commit**

```bash
git add src/video_director/compiler.py tests/unit/test_compiler.py tests/e2e/test_mocked_flow.py
git commit -m "feat: compile people-free production boards"
```

---

### Task 2: Compile the Board as `@图片3`

**Files:**
- Modify: `tests/unit/test_compiler.py`
- Modify: `src/video_director/compiler.py`

**Interfaces:**
- Consumes: `compile_seedance_prompt(storyboard, product, creative_request, *, protagonist, fixed_scene_prompt="") -> str`
- Produces: a text prompt where `@图片1`, `@图片2`, and `@图片3` have non-overlapping responsibilities

- [ ] **Step 1: Add failing three-reference prompt assertions**

Update the Seedance prompt tests to require:

```python
assert "@图片1为已审核入库的唯一虚拟成年人物参考" in prompt
assert "@图片2为产品原图" in prompt
assert "@图片3为不含人物的8镜头视觉画板" in prompt
assert "人物只使用@图片1" in prompt
assert "按@图片3中的镜头1至镜头8顺序生成" in prompt
assert "不得出现画板网格、栏目、镜头标签或说明文字" in prompt
assert "素材:@图片3" in prompt
assert "素材:@图片3,@图片2" in prompt
assert "@画板" not in prompt
assert len(prompt) <= 1900
```

- [ ] **Step 2: Run the focused compiler tests and verify RED**

Run:

```bash
.venv/bin/pytest tests/unit/test_compiler.py -q
```

Expected: FAIL because `@画板` is currently discarded and there is no `@图片3` reference rule.

- [ ] **Step 3: Implement concise reference rules and alias mapping**

Replace `REFERENCE_RULES` with concise rules for all three images. In `_render_seedance_prompt`, map aliases without dropping the board:

```python
alias_map = {"@产品图": "@图片2", "@画板": "@图片3"}
aliases = [alias_map.get(alias, alias) for alias in shot.asset_aliases]
```

Ensure the compact and verbose paths both retain all three reference rules and remain at most 1900 characters.

- [ ] **Step 4: Run the compiler tests and verify GREEN**

Run the Step 2 command.

Expected: all compiler tests PASS.

- [ ] **Step 5: Commit**

```bash
git add src/video_director/compiler.py tests/unit/test_compiler.py
git commit -m "feat: compile Seedance board reference rules"
```

---

### Task 3: Attach `board.png` as the Third Seedance Reference

**Files:**
- Modify: `tests/e2e/test_mocked_flow.py`
- Modify: `tests/unit/test_foundation.py`
- Modify: `src/video_director/workflow.py`
- Modify: `src/video_director/config.py`
- Modify: `.env`
- Modify: `.env.example`

**Interfaces:**
- Consumes: `StageHandlers._seedance_request(run_id: str, prompt_text: str) -> dict[str, object]`
- Produces: request content ordered as text, trusted character asset, product image data URL, board image data URL

- [ ] **Step 1: Replace the old board-omission test with three-reference requirements**

The completed-flow test must assert:

```python
assert [item["type"] for item in content] == [
    "text", "image_url", "image_url", "image_url"
]
assert content[1]["image_url"]["url"] == "asset://asset-test-character-1"
assert decode_data_url(content[2]) == product_path.read_bytes()
assert decode_data_url(content[3]) == board_path.read_bytes()
assert local_system.seedance_request["generate_audio"] is True
```

Replace `test_seedance_submission_does_not_send_the_generated_board` with
`test_seedance_submission_requires_the_generated_board`: delete `board.png`, call
`submit_seedance`, expect `RuntimeError("Seedance board image missing")`, and assert zero provider calls.

Update the foundation test to expect:

```python
assert low_cost.seedance_reference_image_limit == 3
```

- [ ] **Step 2: Run focused tests and verify RED**

Run:

```bash
.venv/bin/pytest tests/e2e/test_mocked_flow.py tests/unit/test_foundation.py -q
```

Expected: FAIL because the request currently contains only two reference images and the supported profile requires two.

- [ ] **Step 3: Implement the third reference and supported configuration**

In `_seedance_request`, require `board.png`, encode it with `_data_url`, and append it after the product image:

```python
board = self._path(run_id, "board.png")
if board is None:
    raise RuntimeError("Seedance board image missing")
references = [
    character_reference,
    product_reference,
    {
        "type": "image_url",
        "image_url": {"url": self._data_url(board)},
        "role": "reference_image",
    },
]
```

Change the default and supported budget assertion to three:

```python
seedance_reference_image_limit: int = Field(default=3, ge=3, le=9)
```

Set `SEEDANCE_REFERENCE_IMAGE_LIMIT=3` in `.env` and `.env.example`. Keep
`generate_audio: True` unchanged. Update the visual-board cost note to mention the people-free board; do not change the price allocation because this design still performs one GPT Image call.

- [ ] **Step 4: Run focused tests and verify GREEN**

Run the Step 2 command.

Expected: all focused tests PASS.

- [ ] **Step 5: Commit**

```bash
git add src/video_director/workflow.py src/video_director/config.py .env.example tests/e2e/test_mocked_flow.py tests/unit/test_foundation.py
git commit -m "feat: submit board as third Seedance reference"
```

Do not stage `.env`; it is the local deployment configuration.

---

### Task 4: Verify and Restart the Local Deployment

**Files:**
- Verify only: all modified source and test files

**Interfaces:**
- Consumes: the complete workflow
- Produces: a tested local service using the new prompt and three-reference request

- [ ] **Step 1: Run formatting and static checks**

```bash
.venv/bin/ruff check src tests
git diff --check
```

Expected: both commands exit 0.

- [ ] **Step 2: Run the full test suite**

```bash
.venv/bin/pytest -q
```

Expected: zero failures.

- [ ] **Step 3: Verify local configuration without exposing secrets**

```bash
PYTHONPATH=src .venv/bin/python - <<'PY'
from video_director.config import Settings
s = Settings.load()
s.assert_budget_profile()
print(s.seedance_reference_image_limit)
PY
```

Expected output: `3`.

- [ ] **Step 4: Restart the existing local worker and web service using their current launch mechanism**

Read the running process command first, stop only the project worker/web processes, and restart them with the same working directory and environment. Do not modify unrelated applications or processes.

- [ ] **Step 5: Verify the running local UI**

Open `http://127.0.0.1:8765`, confirm an HTTP 200 response, and confirm the worker heartbeat advances. Do not create another paid Seedance task during deployment verification.

- [ ] **Step 6: Final repository audit**

```bash
git status --short
git log -4 --oneline
```

Expected: implementation commits are present; only the user's pre-existing unrelated changes and local `.env` change remain unstaged.
