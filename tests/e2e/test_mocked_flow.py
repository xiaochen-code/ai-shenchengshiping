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
