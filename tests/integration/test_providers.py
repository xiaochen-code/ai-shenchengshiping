import base64
from io import BytesIO
from types import SimpleNamespace

import httpx
import pytest
import respx
from PIL import Image
from pydantic import SecretStr

from video_director.config import Settings
from video_director.models import CreativePlan, Shot, ShotOutline, Storyboard, StoryboardDraft
from video_director.providers.errors import PermanentProviderError
from video_director.providers.openai_provider import OpenAIProvider
from video_director.providers.seedance import SeedanceProvider


class FakeResponses:
    def __init__(self) -> None:
        self.kwargs = None

    def parse(self, **kwargs):
        self.kwargs = kwargs
        if kwargs["text_format"] is StoryboardDraft:
            boundaries = [0, 1.5, 3, 5, 7, 9, 11, 13, 15]
            return SimpleNamespace(
                output_parsed=StoryboardDraft(
                    total_duration=15,
                    shots=[
                        Shot(
                            number=number,
                            start_seconds=boundaries[number - 1],
                            end_seconds=boundaries[number],
                            scene="covered walkway",
                            framing="medium",
                            action="product demonstration" if number >= 3 else "problem hook",
                            camera_move="push",
                            camera_rhythm="quick",
                            lighting="soft daylight",
                            dialogue_ms_my="",
                            dialogue_zh="",
                            sound="city ambience",
                            selling_point="easy to carry",
                            transition="match cut",
                            asset_aliases=(
                                ["@画板", "@参考产品图"] if number >= 3 else ["@画板"]
                            ),
                        )
                        for number in range(1, 9)
                    ],
                )
            )
        return SimpleNamespace(
            output_parsed=CreativePlan(
                hook="commuter problem",
                usage_scenario="Kuala Lumpur commute",
                pain_points=["busy morning"],
                selling_points=["easy to carry"],
                theme="daily ease",
                plot="problem to reveal",
                protagonist="adult",
                locations=["home"],
                film_style="clean commercial",
                camera_language="quick hook then steady close-ups",
                lighting="soft morning light",
                color_palette="warm cream",
                composition="vertical-safe centered action",
                shot_count=8,
                output_format="16:9 Chinese production board",
                shot_outline=[
                    ShotOutline(
                        number=number,
                        visual=f"visual {number}",
                        dialogue_ms_my="",
                        selling_point="easy to carry",
                    )
                    for number in range(1, 9)
                ],
            )
        )


class FakeImages:
    def __init__(self) -> None:
        self.kwargs = None

    def generate(self, **kwargs):
        raise AssertionError("board generation must use the product reference image")

    def edit(self, **kwargs):
        self.kwargs = kwargs
        upload = kwargs["image"][0]
        with Image.open(BytesIO(upload[1])) as reference:
            assert max(reference.size) <= 1024
        return SimpleNamespace(data=[SimpleNamespace(b64_json=base64.b64encode(b"board").decode())])


class FakeOpenAIClient:
    def __init__(self) -> None:
        self.responses = FakeResponses()
        self.images = FakeImages()


class TruncatedCreativeResponses(FakeResponses):
    def __init__(self, *, always_truncated: bool = False) -> None:
        super().__init__()
        self.call_count = 0
        self.always_truncated = always_truncated

    def parse(self, **kwargs):
        self.call_count += 1
        if self.call_count == 1 or self.always_truncated:
            CreativePlan.model_validate_json('{"hook":"unfinished')
        return super().parse(**kwargs)


class InvalidCreativeResponses(FakeResponses):
    def __init__(self) -> None:
        super().__init__()
        self.call_count = 0

    def parse(self, **kwargs):
        self.call_count += 1
        CreativePlan.model_validate({})


def test_openai_provider_uses_strict_parse_and_bounded_inputs(tmp_path) -> None:
    settings = Settings(
        data_dir=tmp_path,
        openai_api_key=SecretStr("openai"),
        ark_api_key=SecretStr("ark"),
        _env_file=None,
    )
    paths = []
    for index in range(5):
        path = tmp_path / f"{index}.png"
        path.write_bytes(b"image")
        paths.append(path)
    client = FakeOpenAIClient()
    provider = OpenAIProvider(settings, client)

    result = provider.structured(CreativePlan, "rules", "product", paths)

    assert result.theme == "daily ease"
    assert client.responses.kwargs["text_format"] is CreativePlan
    assert client.responses.kwargs["max_output_tokens"] == 3000
    content = client.responses.kwargs["input"][0]["content"]
    images = [item for item in content if item["type"] == "input_image"]
    assert len(images) == 1
    assert all(item["detail"] == "low" for item in images)


def test_openai_provider_gives_storyboard_a_larger_output_budget(tmp_path) -> None:
    settings = Settings(
        data_dir=tmp_path,
        openai_api_key=SecretStr("openai"),
        ark_api_key=SecretStr("ark"),
        _env_file=None,
    )
    client = FakeOpenAIClient()
    provider = OpenAIProvider(settings, client)

    result = provider.structured(Storyboard, "rules", "board", [])

    assert len(result.shots) == 8
    assert client.responses.kwargs["max_output_tokens"] == 4000


def test_openai_provider_retries_one_truncated_creative_plan(tmp_path) -> None:
    settings = Settings(
        data_dir=tmp_path,
        openai_api_key=SecretStr("openai"),
        ark_api_key=SecretStr("ark"),
        _env_file=None,
    )
    client = FakeOpenAIClient()
    client.responses = TruncatedCreativeResponses()
    provider = OpenAIProvider(settings, client)

    result = provider.structured(CreativePlan, "rules", "product", [])

    assert result.theme == "daily ease"
    assert client.responses.call_count == 2


def test_openai_provider_does_not_retry_non_eof_validation_error(tmp_path) -> None:
    settings = Settings(
        data_dir=tmp_path,
        openai_api_key=SecretStr("openai"),
        ark_api_key=SecretStr("ark"),
        _env_file=None,
    )
    client = FakeOpenAIClient()
    client.responses = InvalidCreativeResponses()
    provider = OpenAIProvider(settings, client)

    with pytest.raises(ValueError, match="validation errors for CreativePlan"):
        provider.structured(CreativePlan, "rules", "product", [])

    assert client.responses.call_count == 1


def test_openai_provider_stops_after_second_truncated_creative_plan(tmp_path) -> None:
    settings = Settings(
        data_dir=tmp_path,
        openai_api_key=SecretStr("openai"),
        ark_api_key=SecretStr("ark"),
        _env_file=None,
    )
    client = FakeOpenAIClient()
    client.responses = TruncatedCreativeResponses(always_truncated=True)
    provider = OpenAIProvider(settings, client)

    with pytest.raises(ValueError, match="EOF while parsing"):
        provider.structured(CreativePlan, "rules", "product", [])

    assert client.responses.call_count == 2


def test_openai_board_edits_one_bounded_product_reference(tmp_path) -> None:
    settings = Settings(
        data_dir=tmp_path,
        openai_api_key=SecretStr("openai"),
        ark_api_key=SecretStr("ark"),
        _env_file=None,
    )
    client = FakeOpenAIClient()
    provider = OpenAIProvider(settings, client)
    source = tmp_path / "product.png"
    Image.new("RGB", (2400, 1200), "red").save(source)

    assert provider.generate_board("board prompt", [source]) == b"board"
    assert len(client.images.kwargs["image"]) == 1
    assert client.images.kwargs["quality"] == "low"
    assert client.images.kwargs["size"] == "1536x864"


def test_openai_board_rejects_missing_product_reference(tmp_path) -> None:
    provider = OpenAIProvider(
        Settings(
            data_dir=tmp_path,
            openai_api_key=SecretStr("openai"),
            ark_api_key=SecretStr("ark"),
            _env_file=None,
        ),
        FakeOpenAIClient(),
    )
    with pytest.raises(ValueError, match="product reference image"):
        provider.generate_board("board prompt", [])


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


@respx.mock
def test_seedance_create_surfaces_provider_error_body(tmp_path) -> None:
    settings = Settings(
        data_dir=tmp_path,
        openai_api_key=SecretStr("openai"),
        ark_api_key=SecretStr("ark"),
        _env_file=None,
    )
    respx.post("https://ark.cn-beijing.volces.com/api/v3/contents/generations/tasks").mock(
        return_value=httpx.Response(
            400,
            json={
                "error": {
                    "code": "InvalidParameter",
                    "message": "reference image is invalid",
                }
            },
        )
    )

    with pytest.raises(
        PermanentProviderError,
        match="InvalidParameter.*reference image is invalid",
    ):
        SeedanceProvider(settings).create_task(
            {"content": [{"type": "text", "text": "prompt"}], "duration": 15}
        )
