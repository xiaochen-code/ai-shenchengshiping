import base64
import json
from pathlib import Path

import pytest


def test_offline_flow_reaches_completed_once(local_system) -> None:
    product_id = local_system.create_confirmed_product(image_count=10)
    run_id = local_system.create_run(product_id)

    local_system.run_until_idle()

    run = local_system.runs.get(run_id)
    assert run["status"] == "completed"
    assert local_system.artifacts.latest(run_id, "creative-plan.json") is not None
    assert local_system.artifacts.latest(run_id, "board.png") is not None
    assert local_system.artifacts.latest(run_id, "storyboard.json") is not None
    assert local_system.artifacts.latest(run_id, "final.mp4") is not None
    creative_call = local_system.openai.structured_calls[0]
    storyboard_call = local_system.openai.structured_calls[1]
    original_intro = (
        "你是专业广告导演和分镜师。根据上传的视觉画板及结构化创意方案，"
        "生成一条无限接近真实拍摄的 15 秒马来西亚 TikTok 产品种草视频连续分镜。"
    )
    assert "不要生成图片" in creative_call[1]
    assert "更换使用场景线" in creative_call[1]
    assert storyboard_call[1].startswith(original_intro)
    assert "8个连续镜头" in storyboard_call[1]
    assert "镜头1和镜头2" in storyboard_call[1]
    assert "negative_prompt" not in storyboard_call[1]
    assert "forbidden_visuals" not in storyboard_call[1]
    assert len(local_system.openai.board_image_paths) == 1
    assert '"allowed_selling_points":["easy to carry"]' in creative_call[2]

    storyboard_row = local_system.artifacts.latest(run_id, "storyboard.json")
    storyboard_path = local_system.services.store.resolve(Path(storyboard_row["relative_path"]))
    storyboard_json = json.loads(storyboard_path.read_text())
    assert len(storyboard_json["shots"]) == 8
    prompt_row = local_system.artifacts.latest(run_id, "seedance-prompt.txt")
    prompt_path = local_system.services.store.resolve(Path(prompt_row["relative_path"]))
    seedance_prompt = prompt_path.read_text()
    assert len(seedance_prompt) <= 1900
    assert "easy to carry" in seedance_prompt
    assert "【负面提示词】" not in seedance_prompt
    assert "【禁止出现画面】" not in seedance_prompt
    board_prompt_row = local_system.artifacts.latest(run_id, "board-prompt.txt")
    board_prompt_path = local_system.services.store.resolve(
        Path(board_prompt_row["relative_path"])
    )
    assert "【产品卖点】easy to carry" in board_prompt_path.read_text()
    assert local_system.seedance_create_calls == 1
    assert local_system.seedance_request["duration"] == 15
    assert local_system.seedance_request["resolution"] == "480p"
    content = local_system.seedance_request["content"]
    assert [item["type"] for item in content] == [
        "text",
        "image_url",
        "image_url",
        "image_url",
    ]
    assert local_system.seedance_request["generate_audio"] is True
    seedance_text = next(item["text"] for item in content if item["type"] == "text")
    assert "【负面提示词】" not in seedance_text
    assert "【禁止出现画面】" not in seedance_text
    assert len(seedance_text) <= 1900
    assert len(local_system.openai.structured_calls) == 2
    assert content[1]["image_url"]["url"] == "asset://asset-test-character-1"
    assert content[1]["role"] == "reference_image"
    assert content[2]["role"] == "reference_image"
    assert content[3]["role"] == "reference_image"
    board_row = local_system.artifacts.latest(run_id, "board.png")
    board_path = local_system.services.store.resolve(Path(board_row["relative_path"]))
    snapshot_row = local_system.artifacts.latest(run_id, "input-snapshot.json")
    snapshot_path = local_system.services.store.resolve(Path(snapshot_row["relative_path"]))
    snapshot = json.loads(snapshot_path.read_text())
    product_path = local_system.services.store.resolve(Path(snapshot["images"][0]["path"]))

    def decode_data_url(item: dict[str, object]) -> bytes:
        url = item["image_url"]["url"]
        return base64.b64decode(url.split(",", 1)[1])

    assert decode_data_url(content[2]) == product_path.read_bytes()
    assert decode_data_url(content[3]) == board_path.read_bytes()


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

    with pytest.raises(RuntimeError, match="Seedance board image missing"):
        handlers["submit_seedance"](run_id)

    assert local_system.seedance_create_calls == 0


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


def test_sensitive_output_fails_without_resubmitting(local_system) -> None:
    from video_director.providers.seedance import SeedanceTask

    product_id = local_system.create_confirmed_product()
    run_id = local_system.create_run(product_id)
    handlers = local_system.services.worker.handlers
    for stage in (
        "prepare_input", "generate_creative_plan", "compile_board_prompt",
        "generate_board", "generate_storyboard", "compile_seedance_prompt",
        "submit_seedance",
    ):
        handlers[stage](run_id)

    local_system.seedance.get_task = lambda task_id: SeedanceTask(
        id=task_id,
        status="failed",
        video_url=None,
        error_code="OutputVideoSensitiveContentDetected",
    )

    with pytest.raises(RuntimeError, match="OutputVideoSensitiveContentDetected"):
        handlers["poll_seedance"](run_id)

    assert local_system.seedance_create_calls == 1


def test_character_preference_stays_soft_without_safety_rewrite(
    local_system,
) -> None:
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
    creative_instructions = local_system.openai.structured_calls[0][1]
    storyboard_instructions = local_system.openai.structured_calls[1][1]
    assert f"人物偏好：{raw_character}" in creative_text
    assert "可为真人成片兼容性、安全性和一致性进行调整" not in creative_text
    assert "明确的成年真人描述" not in local_system.openai.structured_calls[0][1]
    assert "保留人物类型、服装、头巾等核心可见特征" in creative_instructions
    assert "禁止眼睛、五官或正脸大特写" in storyboard_instructions
    assert "允许自然说话和微笑" in storyboard_instructions
    assert "用户硬约束" not in creative_text
    assert "不得改写" not in creative_text
    assert "固定场景：明亮客厅" in creative_text
    assert raw_character not in storyboard_text
    assert "young Malaysian commuter" in storyboard_text
    assert "固定场景：明亮客厅" in storyboard_text
    assert local_system.runs.get(run_id)["character_prompt"] == raw_character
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
    assert "主角设定只能作为文字信息卡出现" in board_text
    assert "不得出现任何人物、脸部、五官、身体、手、手臂、腿部、皮肤" in board_text
    assert "人物设定：young Malaysian commuter" not in seedance_text
    assert "@图片1为已审核入库的唯一虚拟成年人物参考" in seedance_text
    assert "@图片3为不含人物的8镜头视觉画板" in seedance_text
    assert "全片唯一人物参考" in seedance_text
    assert "真人中景、侧面、肩后、半身裁切和手部操作" in seedance_text
    assert "禁止眼睛、五官或正脸大特写" in seedance_text
    assert "【固定场景】明亮客厅" in board_text
    assert "固定场景：明亮客厅" in seedance_text
    assert local_system.seedance_create_calls == 1
