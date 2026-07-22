import json
from pathlib import Path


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

    storyboard_row = local_system.artifacts.latest(run_id, "storyboard.json")
    storyboard_path = local_system.services.store.resolve(Path(storyboard_row["relative_path"]))
    assert len(json.loads(storyboard_path.read_text())["shots"]) == 8
    prompt_row = local_system.artifacts.latest(run_id, "seedance-prompt.txt")
    prompt_path = local_system.services.store.resolve(Path(prompt_row["relative_path"]))
    assert len(prompt_path.read_text()) <= 1900
    assert local_system.seedance_create_calls == 1
    assert local_system.seedance_request["duration"] == 15
    assert local_system.seedance_request["resolution"] == "480p"
    references = [
        item for item in local_system.seedance_request["content"] if item["type"] == "image_url"
    ]
    assert len(references) == 1
    assert references[0]["role"] == "reference_image"


def test_character_preference_is_normalized_once_before_downstream_prompts(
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
    assert f"人物偏好：{raw_character}" in creative_text
    assert "可为真人成片兼容性、安全性和一致性进行调整" in creative_text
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
    assert "人物设定：young Malaysian commuter" in seedance_text
    assert "【固定场景】明亮客厅" in board_text
    assert "固定场景：明亮客厅" in seedance_text
    assert local_system.seedance_create_calls == 1
