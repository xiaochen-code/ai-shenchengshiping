import json

from video_director.mcp_server import VideoDirectorMcp


def test_mcp_lists_confirmed_products_and_creates_normal_run(local_system):
    confirmed_product = local_system.create_confirmed_product()
    server = VideoDirectorMcp(local_system.services.settings)

    products = server.call_tool("list_products", {})["structuredContent"]
    assert products[0]["id"] == confirmed_product

    created = server.call_tool(
        "create_video", {"product_id": confirmed_product, "creative_request": "生活化种草"}
    )["structuredContent"]
    task = server.call_tool("get_video_task", {"run_id": created["run_id"]})["structuredContent"]

    assert created["status"] == "queued"
    assert task["status"] == "queued"
    assert task["current_stage"] == "prepare_input"


def test_mcp_tool_output_is_json(local_system):
    server = VideoDirectorMcp(local_system.services.settings)
    result = server.call_tool("list_video_tasks", {"limit": 1})
    assert json.loads(result["content"][0]["text"]) == result["structuredContent"]
