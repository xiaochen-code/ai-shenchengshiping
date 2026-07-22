import base64
import mimetypes
from io import BytesIO
from pathlib import Path
from typing import TypeVar, cast

from openai import (
    APIConnectionError,
    APITimeoutError,
    InternalServerError,
    OpenAI,
    RateLimitError,
)
from PIL import Image, ImageOps
from pydantic import BaseModel, ValidationError

from video_director.config import Settings
from video_director.models import CreativePlan, Storyboard, StoryboardDraft, normalize_storyboard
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
        for path in self._select_paths(image_paths, self.settings.openai_vision_image_limit):
            mime = mimetypes.guess_type(path.name)[0] or "image/png"
            encoded = base64.b64encode(path.read_bytes()).decode("ascii")
            content.append(
                {
                    "type": "input_image",
                    "image_url": f"data:{mime};base64,{encoded}",
                    "detail": self.settings.openai_vision_detail,
                }
            )
        parse_type = StoryboardDraft if schema_type is Storyboard else schema_type
        if schema_type is Storyboard:
            max_output_tokens = self.settings.openai_storyboard_max_output_tokens
        elif schema_type is CreativePlan:
            max_output_tokens = self.settings.openai_creative_plan_max_output_tokens
        else:
            max_output_tokens = self.settings.openai_max_output_tokens
        max_attempts = 2 if schema_type is CreativePlan else 1
        for attempt in range(max_attempts):
            try:
                response = self.client.responses.parse(
                    model=self.settings.openai_reasoning_model,
                    reasoning={"effort": self.settings.openai_reasoning_effort},
                    instructions=instructions,
                    input=[{"role": "user", "content": content}],
                    text_format=parse_type,
                    max_output_tokens=max_output_tokens,
                )
                break
            except ValidationError as error:
                is_truncated = "EOF while parsing" in str(error)
                if not is_truncated or attempt + 1 == max_attempts:
                    raise
            except TRANSIENT_ERRORS as error:
                raise TransientProviderError(str(error)) from error
        if response.output_parsed is None:
            raise ValueError("structured provider returned no parsed output")
        if schema_type is Storyboard:
            return cast(SchemaT, normalize_storyboard(cast(StoryboardDraft, response.output_parsed)))
        return response.output_parsed

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts or any(not text.strip() for text in texts):
            raise ValueError("embedding inputs must be non-empty")
        try:
            response = self.client.embeddings.create(
                input=texts,
                model=self.settings.embedding_model,
                dimensions=self.settings.embedding_vector_size,
                encoding_format="float",
            )
        except TRANSIENT_ERRORS as error:
            raise TransientProviderError(str(error)) from error
        ordered = sorted(response.data, key=lambda item: item.index)
        vectors = [list(item.embedding) for item in ordered]
        if len(vectors) != len(texts) or any(
            len(vector) != self.settings.embedding_vector_size for vector in vectors
        ):
            raise ValueError("embedding provider returned an invalid vector shape")
        return vectors

    @staticmethod
    def _select_paths(paths: list[Path], limit: int) -> list[Path]:
        if len(paths) <= limit:
            return paths
        if limit == 1:
            return [paths[0]]
        indexes = [round(index * (len(paths) - 1) / (limit - 1)) for index in range(limit)]
        return [paths[index] for index in indexes]

    @staticmethod
    def _prepare_board_reference(path: Path) -> tuple[str, bytes, str]:
        with Image.open(path) as source:
            image = ImageOps.exif_transpose(source).convert("RGBA")
            image.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
            output = BytesIO()
            image.save(output, format="PNG", optimize=True)
        return ("product-reference.png", output.getvalue(), "image/png")

    def generate_board(self, prompt: str, image_paths: list[Path]) -> bytes:
        if not self.settings.openai_board_use_reference_images:
            raise ValueError("board product reference image must be enabled")
        if not image_paths:
            raise ValueError("board generation requires a product reference image")
        reference = self._prepare_board_reference(image_paths[0])
        try:
            response = self.client.images.edit(
                model=self.settings.openai_image_model,
                image=[reference],
                prompt=prompt,
                size="1536x864",
                quality=self.settings.openai_image_quality,
            )
        except TRANSIENT_ERRORS as error:
            raise TransientProviderError(str(error)) from error
        encoded = response.data[0].b64_json
        if not encoded:
            raise ValueError("image provider returned no image data")
        return base64.b64decode(encoded)
