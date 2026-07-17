from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
        case_sensitive=False,
        populate_by_name=True,
    )

    data_dir: Path = Path("data")
    openai_api_key: SecretStr
    ark_api_key: SecretStr
    openai_base_url: str = "https://api.openai.com/v1"
    ark_base_url: str = "https://ark.cn-beijing.volces.com/api/v3"
    openai_reasoning_model: str = "gpt-5.6"
    openai_reasoning_effort: str = "high"
    openai_image_model: str = "gpt-image-2"
    seedance_model: str = "doubao-seedance-2-0-260128"

    @classmethod
    def load(cls) -> "Settings":
        value = cls()
        value.data_dir = value.data_dir.resolve()
        return value

    def public_summary(self) -> dict[str, object]:
        return {
            "openai_configured": bool(self.openai_api_key.get_secret_value()),
            "ark_configured": bool(self.ark_api_key.get_secret_value()),
            "openai_reasoning_model": self.openai_reasoning_model,
            "openai_image_model": self.openai_image_model,
            "seedance_model": self.seedance_model,
            "data_dir": str(self.data_dir),
        }
