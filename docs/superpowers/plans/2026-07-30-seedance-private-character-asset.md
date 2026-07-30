# Seedance Private Character Asset Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Send the approved private virtual-character Asset as Seedance `@图片1` and the first product image as `@图片2` for every new video.

**Architecture:** `Settings` owns Asset ID normalization and validation. `compiler.py` owns the stable prompt-to-reference contract, while `Workflow._seedance_request` serializes the two references in exactly the same order. Existing fake providers cover all offline tests; the existing paid smoke gate is used once after the verified branch is integrated.

**Tech Stack:** Python 3.12, Pydantic Settings, pytest, SQLite workflow repositories, Ark Seedance content-generation JSON.

## Global Constraints

- Continue using `doubao-seedance-2-0-mini-260615`.
- Keep 9:16, 15 seconds, 480p, generated audio, and one Seedance submission per run.
- Do not send the generated visual board to Seedance.
- `@图片1` is `asset://asset-20260730142706-n85wc`.
- `@图片2` is the first product image as a data URL.
- Do not change the existing Ark API Key.
- Do not add automatic paid retries.
- Preserve unrelated untracked files and user data.

---

### Task 1: Character Asset Configuration Contract

**Files:**
- Modify: `src/video_director/config.py`
- Modify: `tests/unit/test_foundation.py`
- Modify: `.env.example`
- Modify after branch integration only: `.env`

**Interfaces:**
- Consumes: `Settings.seedance_character_asset_id: str`.
- Produces: `Settings.seedance_character_asset_uri: str`, returning `asset://asset-20260730142706-n85wc` for the configured production value or raising a precise `ValueError`.

- [ ] **Step 1: Write failing configuration tests**

Add to `tests/unit/test_foundation.py`:

```python
def test_seedance_character_asset_uri_is_normalized(tmp_path: Path) -> None:
    value = Settings(
        data_dir=tmp_path,
        openai_api_key=SecretStr("openai"),
        ark_api_key=SecretStr("ark"),
        seedance_character_asset_id=" asset-20260730142706-n85wc ",
        _env_file=None,
    )
    assert value.seedance_character_asset_uri == (
        "asset://asset-20260730142706-n85wc"
    )


@pytest.mark.parametrize(
    ("asset_id", "message"),
    [
        ("", "Seedance character asset ID missing"),
        ("group-20260730142706-628p9", "Seedance character asset ID invalid"),
        ("asset://asset-20260730142706-n85wc", "Seedance character asset ID invalid"),
    ],
)
def test_seedance_character_asset_uri_rejects_invalid_values(
    tmp_path: Path,
    asset_id: str,
    message: str,
) -> None:
    value = Settings(
        data_dir=tmp_path,
        openai_api_key=SecretStr("openai"),
        ark_api_key=SecretStr("ark"),
        seedance_character_asset_id=asset_id,
        _env_file=None,
    )
    with pytest.raises(ValueError, match=message):
        _ = value.seedance_character_asset_uri
```

Also add `assert low_cost.seedance_reference_image_limit == 2` to the existing budget-profile test.

- [ ] **Step 2: Run the focused tests and verify RED**

Run:

```bash
PYTHONPATH=src /Users/juzhi/Documents/ai视频/.venv/bin/pytest \
  tests/unit/test_foundation.py::test_seedance_character_asset_uri_is_normalized \
  tests/unit/test_foundation.py::test_seedance_character_asset_uri_rejects_invalid_values -q
```

Expected: failures because `seedance_character_asset_id` and `seedance_character_asset_uri` do not exist.

- [ ] **Step 3: Implement the minimal Settings contract**

In `src/video_director/config.py`, import `re`, add:

```python
seedance_character_asset_id: str = ""
```

and:

```python
@property
def seedance_character_asset_uri(self) -> str:
    asset_id = self.seedance_character_asset_id.strip()
    if not asset_id:
        raise ValueError("Seedance character asset ID missing")
    if re.fullmatch(r"asset-[A-Za-z0-9-]+", asset_id) is None:
        raise ValueError("Seedance character asset ID invalid")
    return f"asset://{asset_id}"
```

Add the following line immediately before `SEEDANCE_REFERENCE_IMAGE_LIMIT=2` in `.env.example`:

```dotenv
SEEDANCE_CHARACTER_ASSET_ID=
```

- [ ] **Step 4: Run configuration tests and verify GREEN**

Run:

```bash
PYTHONPATH=src /Users/juzhi/Documents/ai视频/.venv/bin/pytest \
  tests/unit/test_foundation.py -q
```

Expected: all selected tests pass.

- [ ] **Step 5: Commit Task 1**

```bash
git add src/video_director/config.py tests/unit/test_foundation.py .env.example
git commit -m "feat: configure Seedance private character asset"
```

---

### Task 2: Prompt Reference Contract

**Files:**
- Modify: `src/video_director/compiler.py`
- Modify: `tests/unit/test_compiler.py`

**Interfaces:**
- Consumes: `compile_seedance_prompt(...) -> str`.
- Produces: a prompt where `@图片1` is the approved virtual adult and every storyboard `@产品图` alias is rendered as `@图片2`.

- [ ] **Step 1: Change prompt tests to the new contract**

In `test_seedance_prompt_is_detailed_and_within_1900_characters`, add:

```python
assert "@图片1是已审核入库的虚拟成年人物" in prompt
assert "@图片2是产品原图" in prompt
assert "全片唯一人物参考" in prompt
assert "不得创建、替换或混合其他人物" in prompt
assert "素材:@图片2" in prompt
assert "唯一输入参考图为@产品图" not in prompt
assert "人物设定：" not in prompt
```

Change `test_selected_live_action_character_survives_prompt_compaction` so it asserts the approved asset remains authoritative:

```python
assert "@图片1是已审核入库的虚拟成年人物" in prompt
assert "全片唯一人物参考" in prompt
assert "30至40岁的马来西亚成年女性" not in prompt
assert len(prompt) <= 1900
```

In `test_seedance_prompt_compacts_verbose_real_world_storyboard`, replace the old `REFERENCE_RULES` phrases with assertions for both new image roles.

- [ ] **Step 2: Run focused compiler tests and verify RED**

Run:

```bash
PYTHONPATH=src /Users/juzhi/Documents/ai视频/.venv/bin/pytest \
  tests/unit/test_compiler.py::test_seedance_prompt_is_detailed_and_within_1900_characters \
  tests/unit/test_compiler.py::test_selected_live_action_character_survives_prompt_compaction \
  tests/unit/test_compiler.py::test_seedance_prompt_compacts_verbose_real_world_storyboard -q
```

Expected: failures because the current prompt has one product reference and a text-created protagonist.

- [ ] **Step 3: Implement the minimal prompt change**

Replace `REFERENCE_RULES` in `src/video_director/compiler.py` with:

```python
REFERENCE_RULES = (
    "@图片1是已审核入库的虚拟成年人物，是全片唯一人物参考。",
    "全片严格保持@图片1中的同一人物、脸部、年龄段、头巾、服装和体型；不得创建、替换或混合其他人物。",
    "@图片2是产品原图，仅作为出现产品镜头中的产品身份、外观和比例参考。",
    "镜头1、2不得出现目标产品；镜头3首次出现产品；此后仅在分镜明确包含产品时参考@图片2。",
)
```

Remove the generated `人物设定：...` line from `_render_seedance_prompt`. Render shot aliases as:

```python
aliases = [
    "@图片2" if alias == "@产品图" else alias
    for alias in shot.asset_aliases
    if alias != "@画板"
]
alias_text = ",".join(aliases) or "无"
```

Use `alias_text` in the shot output. Replace the product rule in `FIXED_RULES` so it refers to `@图片2`.

- [ ] **Step 4: Run compiler tests and verify GREEN**

Run:

```bash
PYTHONPATH=src /Users/juzhi/Documents/ai视频/.venv/bin/pytest \
  tests/unit/test_compiler.py -q
```

Expected: all compiler tests pass and every generated prompt remains at most 1900 characters.

- [ ] **Step 5: Commit Task 2**

```bash
git add src/video_director/compiler.py tests/unit/test_compiler.py
git commit -m "fix: bind Seedance prompt to private character asset"
```

---

### Task 3: Two-Reference Request Serialization

**Files:**
- Modify: `src/video_director/workflow.py`
- Modify: `tests/conftest.py`
- Modify: `tests/e2e/test_mocked_flow.py`

**Interfaces:**
- Consumes: `Settings.seedance_character_asset_uri`, `input-snapshot.json`, and the first product image.
- Produces: `content == [text, character asset reference, product reference]`.

- [ ] **Step 1: Write failing E2E request tests**

Configure the `local_system` fixture with:

```python
seedance_character_asset_id="asset-test-character-1",
```

Change `test_offline_flow_reaches_completed_once` to assert:

```python
assert [item["type"] for item in content] == [
    "text",
    "image_url",
    "image_url",
]
assert content[1]["image_url"]["url"] == "asset://asset-test-character-1"
assert content[1]["role"] == "reference_image"
assert content[2]["role"] == "reference_image"
assert decode_data_url(content[2]) == product_path.read_bytes()
```

Change `test_seedance_submission_does_not_send_the_generated_board` to assert three content items and the same two reference roles.

Add:

```python
def test_seedance_submission_requires_a_character_asset(local_system) -> None:
    local_system.services.settings.seedance_character_asset_id = ""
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

    with pytest.raises(ValueError, match="Seedance character asset ID missing"):
        handlers["submit_seedance"](run_id)
    assert local_system.seedance_create_calls == 0
```

- [ ] **Step 2: Run focused E2E tests and verify RED**

Run:

```bash
PYTHONPATH=src /Users/juzhi/Documents/ai视频/.venv/bin/pytest \
  tests/e2e/test_mocked_flow.py::test_offline_flow_reaches_completed_once \
  tests/e2e/test_mocked_flow.py::test_seedance_submission_does_not_send_the_generated_board \
  tests/e2e/test_mocked_flow.py::test_seedance_submission_requires_a_character_asset -q
```

Expected: request-shape assertions fail because the current implementation sends only the product image.

- [ ] **Step 3: Implement two-reference serialization**

Build `content` in `Workflow._seedance_request` as:

```python
references = [
    {
        "type": "image_url",
        "image_url": {"url": self.settings.seedance_character_asset_uri},
        "role": "reference_image",
    },
    {
        "type": "image_url",
        "image_url": {"url": self._data_url(product_image)},
        "role": "reference_image",
    },
]
if len(references) != self.settings.seedance_reference_image_limit:
    raise RuntimeError("Seedance reference image count mismatch")
content = [{"type": "text", "text": prompt_text}, *references]
```

Do not read or serialize `board.png`.

- [ ] **Step 4: Run E2E tests and verify GREEN**

Run:

```bash
PYTHONPATH=src /Users/juzhi/Documents/ai视频/.venv/bin/pytest \
  tests/e2e/test_mocked_flow.py -q
```

Expected: all E2E tests pass with one fake Seedance submission per run.

- [ ] **Step 5: Commit Task 3**

```bash
git add src/video_director/workflow.py tests/conftest.py \
  tests/e2e/test_mocked_flow.py
git commit -m "feat: send character asset and product to Seedance"
```

---

### Task 4: Full Verification, Integration, and One Paid Smoke

**Files:**
- Modify after integration: `/Users/juzhi/Documents/ai视频/.env`
- No additional tracked source changes expected.

**Interfaces:**
- Consumes: Tasks 1–3 and confirmed local product data.
- Produces: verified repository state, updated running service, and one recorded real Ark result.

- [ ] **Step 1: Run static and full offline verification**

Run:

```bash
git diff --check
PYTHONPATH=src /Users/juzhi/Documents/ai视频/.venv/bin/ruff check src tests
PYTHONPATH=src /Users/juzhi/Documents/ai视频/.venv/bin/pytest -q
```

Expected: no whitespace errors, no lint errors, and zero test failures apart from the intentional paid-smoke skip.

- [ ] **Step 2: Use the finishing-branch workflow**

Invoke `superpowers:finishing-a-development-branch`, verify the full suite again, and present the integration choices. Integrate the verified branch only after the user chooses an option.

- [ ] **Step 3: Update the ignored runtime environment without exposing secrets**

In `/Users/juzhi/Documents/ai视频/.env`, add:

```dotenv
SEEDANCE_CHARACTER_ASSET_ID=asset-20260730142706-n85wc
```

Keep:

```dotenv
SEEDANCE_REFERENCE_IMAGE_LIMIT=2
```

Do not alter `ARK_API_KEY`.

- [ ] **Step 4: Restart only the exact current service processes**

Resolve the current `video_director.cli worker` and `video_director.cli web` PIDs, terminate only those processes and their `scripts/run.command` parents, then relaunch `/Users/juzhi/Documents/ai视频/scripts/run.command`. Verify:

```bash
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8765/
```

Expected: `200`.

- [ ] **Step 5: Select one confirmed product without modifying product data**

Use the read-only verified product `B2`, whose ID is
`2a783627-5cff-4b9b-aabf-7f885b4f9927`, analysis status is `confirmed`, and local image count is 1. Do not modify its product record.

- [ ] **Step 6: Run exactly one paid smoke**

With the service worker stopped to avoid two workers competing for the test run, execute:

```bash
CONFIRM_PAID_SMOKE=YES PAID_SMOKE_PRODUCT_ID=2a783627-5cff-4b9b-aabf-7f885b4f9927 \
  PYTHONPATH=src .venv/bin/pytest tests/e2e/test_paid_smoke.py -q -s
```

Expected: exactly one Seedance task is created. If Ark rejects it, capture the final run status, task ID if present, and complete error code; do not retry automatically.

- [ ] **Step 7: Restore the service and report evidence**

Restart the normal worker/web service, verify HTTP 200, and report:

- offline test totals;
- the exact request reference order without secret values;
- paid run ID and one-task submission count;
- final status or complete Ark error code;
- whether a video artifact was downloaded.
