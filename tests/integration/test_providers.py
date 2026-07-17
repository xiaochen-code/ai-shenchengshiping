import httpx
import respx
from pydantic import SecretStr

from video_director.config import Settings
from video_director.providers.seedance import SeedanceProvider


@respx.mock
def test_seedance_create_and_query_shape(tmp_path) -> None:
    settings = Settings(
        data_dir=tmp_path,
        openai_api_key=SecretStr("openai"),
        ark_api_key=SecretStr("ark"),
        _env_file=None,
    )
    respx.post("https://ark.cn-beijing.volces.com/api/v3/contents/generations/tasks").mock(
        return_value=httpx.Response(200, json={"id": "task-1"})
    )
    respx.get("https://ark.cn-beijing.volces.com/api/v3/contents/generations/tasks/task-1").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": "task-1",
                "status": "succeeded",
                "content": {"video_url": "https://example.com/final.mp4"},
            },
        )
    )
    provider = SeedanceProvider(settings)
    task_id = provider.create_task(
        {"content": [{"type": "text", "text": "prompt"}], "duration": 15}
    )
    task = provider.get_task(task_id)
    assert task_id == "task-1"
    assert task.video_url == "https://example.com/final.mp4"
