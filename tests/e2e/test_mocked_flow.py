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
    assert "不要生成图片" in creative_call[1]
    assert "更换使用场景线" in creative_call[1]
    assert "8个连续镜头" in storyboard_call[1]
    assert "镜头1和镜头2" in storyboard_call[1]
    assert len(local_system.openai.board_image_paths) == 1
    assert '"allowed_selling_points":["easy to carry"]' in creative_call[2]
    assert '"dimensions"' not in creative_call[2]
    assert '"scale_constraints"' not in creative_call[2]
    assert "产品尺寸（权威事实）" not in creative_call[2]
    assert "产品尺寸（权威事实）" not in storyboard_call[2]

    storyboard_row = local_system.artifacts.latest(run_id, "storyboard.json")
    storyboard_path = local_system.services.store.resolve(Path(storyboard_row["relative_path"]))
    assert len(json.loads(storyboard_path.read_text())["shots"]) == 8
    prompt_row = local_system.artifacts.latest(run_id, "seedance-prompt.txt")
    prompt_path = local_system.services.store.resolve(Path(prompt_row["relative_path"]))
    seedance_prompt = prompt_path.read_text()
    assert len(seedance_prompt) <= 1900
    assert "easy to carry" in seedance_prompt
    board_prompt_row = local_system.artifacts.latest(run_id, "board-prompt.txt")
    board_prompt_path = local_system.services.store.resolve(
        Path(board_prompt_row["relative_path"])
    )
    assert "【产品卖点】easy to carry" in board_prompt_path.read_text()
    assert local_system.seedance_create_calls == 1
    assert local_system.seedance_request["duration"] == 15
    assert local_system.seedance_request["resolution"] == "480p"
    content = local_system.seedance_request["content"]
    assert [item["type"] for item in content] == ["text", "image_url"]
    assert content[1]["role"] == "reference_image"
    board_row = local_system.artifacts.latest(run_id, "board.png")
    board_path = local_system.services.store.resolve(Path(board_row["relative_path"]))
    snapshot_row = local_system.artifacts.latest(run_id, "input-snapshot.json")
    snapshot_path = local_system.services.store.resolve(Path(snapshot_row["relative_path"]))
    snapshot = json.loads(snapshot_path.read_text())
    product_path = local_system.services.store.resolve(Path(snapshot["images"][0]["path"]))

    def decode_data_url(item: dict[str, object]) -> bytes:
        url = item["image_url"]["url"]
        return base64.b64decode(url.split(",", 1)[1])

    assert decode_data_url(content[1]) == product_path.read_bytes()
    assert board_path.read_bytes() != product_path.read_bytes()


def test_seedance_submission_does_not_send_the_generated_board(local_system) -> None:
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

    handlers["submit_seedance"](run_id)

    assert local_system.seedance_create_calls == 1
    assert len(local_system.seedance_request["content"]) == 2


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


def test_legacy_prompt_chain_does_not_propagate_runtime_preferences(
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
    assert f"人物偏好：{raw_character}" not in creative_text
    assert "可为真人成片兼容性、安全性和一致性进行调整" not in creative_text
    assert "明确的成年真人描述" not in local_system.openai.structured_calls[0][1]
    assert "保留人物类型、服装、头巾等核心可见特征" not in creative_instructions
    assert "禁止眼睛、五官或正脸大特写" not in storyboard_instructions
    assert "允许自然说话和微笑" not in storyboard_instructions
    assert "用户硬约束" not in creative_text
    assert "不得改写" not in creative_text
    assert "固定场景：明亮客厅" not in creative_text
    assert raw_character not in storyboard_text
    assert "young Malaysian commuter" in storyboard_text
    assert "固定场景：明亮客厅" not in storyboard_text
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
    assert "人物设定：young Malaysian commuter" not in seedance_text
    assert "真人中景、侧面、肩后、半身裁切和手部操作" not in seedance_text
    assert "禁止眼睛、五官或正脸大特写" not in seedance_text
    assert "【固定场景】明亮客厅" not in board_text
    assert "固定场景：明亮客厅" not in seedance_text
    assert local_system.seedance_create_calls == 1
