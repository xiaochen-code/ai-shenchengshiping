import base64
import mimetypes
from pathlib import Path
from typing import TypeVar

from openai import (
    APIConnectionError,
    APITimeoutError,
    InternalServerError,
    OpenAI,
    RateLimitError,
)
from pydantic import BaseModel

from video_director.config import Settings
from video_director.providers.errors import TransientProviderError

SchemaT = TypeVar("SchemaT", bound=BaseModel)
TRANSIENT_ERRORS = (
    APIConnectionError,
    APITimeoutError,
    InternalServerError,
    RateLimitError,
)


class OpenAIProvider:
    def __init__(self, settings: Settings, client: OpenAI | None = None) -> None:
        self.settings = settings
        self.client = client or OpenAI(
            api_key=settings.openai_api_key.get_secret_value(),
            base_url=settings.openai_base_url,
        )

    def structured(
        self,
        schema_type: type[SchemaT],
        instructions: str,
        text: str,
        image_paths: list[Path],
    ) -> SchemaT:
        content: list[dict[str, object]] = [{"type": "input_text", "text": text}]
        for path in image_paths:
            mime = mimetypes.guess_type(path.name)[0] or "image/png"
            encoded = base64.b64encode(path.read_bytes()).decode("ascii")
            content.append({"type": "input_image", "image_url": f"data:{mime};base64,{encoded}"})
        schema = schema_type.model_json_schema()
        try:
            response = self.client.responses.create(
                model=self.settings.openai_reasoning_model,
                reasoning={"effort": self.settings.openai_reasoning_effort},
                instructions=instructions,
                input=[{"role": "user", "content": content}],
                text={
                    "format": {
                        "type": "json_schema",
                        "name": schema_type.__name__,
                        "strict": True,
                        "schema": schema,
                    }
                },
            )
        except TRANSIENT_ERRORS as error:
            raise TransientProviderError(str(error)) from error
        return schema_type.model_validate_json(response.output_text)

    def generate_board(self, prompt: str, image_paths: list[Path]) -> bytes:
        handles = [path.open("rb") for path in image_paths]
        try:
            try:
                response = self.client.images.edit(
                    model=self.settings.openai_image_model,
                    image=handles,
                    prompt=prompt,
                    size="1536x1024",
                    quality="high",
                )
            except TRANSIENT_ERRORS as error:
                raise TransientProviderError(str(error)) from error
        finally:
            for handle in handles:
                handle.close()
        encoded = response.data[0].b64_json
        if not encoded:
            raise ValueError("image provider returned no image data")
        return base64.b64decode(encoded)
