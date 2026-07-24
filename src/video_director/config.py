from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


SEEDANCE_PROFILES = {
    "doubao-seedance-2-0-260128": {
        "label": "Seedance 2.0",
        "rate_cny_per_million_tokens": 46,
        "max_run_cost_cny": 8.0,
    },
    "doubao-seedance-2-0-mini-260615": {
        "label": "Seedance 2.0 Mini",
        "rate_cny_per_million_tokens": 23,
        "max_run_cost_cny": 5.0,
    },
}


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
    openai_reasoning_model: str = "gpt-5.6-luna"
    openai_reasoning_effort: str = "none"
    openai_max_output_tokens: int = Field(default=1600, ge=256, le=4000)
    openai_creative_plan_max_output_tokens: int = Field(default=3000, ge=1600, le=4000)
    openai_storyboard_max_output_tokens: int = Field(default=4000, ge=1600, le=4000)
    openai_vision_detail: str = "low"
    openai_vision_image_limit: int = Field(default=1, ge=1, le=9)
    openai_image_model: str = "gpt-image-2"
    openai_image_quality: str = "low"
    openai_board_use_reference_images: bool = True
    seedance_model: str = "doubao-seedance-2-0-260128"
    seedance_resolution: str = "480p"
    seedance_duration_seconds: int = Field(default=15, ge=4, le=15)
    seedance_reference_image_limit: int = Field(default=2, ge=2, le=9)
    final_duration_seconds: int = 15
    max_run_cost_cny: float = Field(default=8.0, gt=0)
    openai_cost_allowance_cny: float = Field(default=0.36, ge=0)
    worker_lease_seconds: int = Field(default=1200, ge=180)
    catalog_document_max_bytes: int = Field(default=20 * 1024 * 1024, ge=1024)
    catalog_import_max_rows: int = Field(default=2000, ge=1, le=10000)
    catalog_zip_max_bytes: int = Field(default=500 * 1024 * 1024, ge=1024)
    catalog_unpacked_max_bytes: int = Field(default=1024 * 1024 * 1024, ge=1024)
    catalog_max_files: int = Field(default=2000, ge=1, le=10000)
    catalog_image_max_bytes: int = Field(default=20 * 1024 * 1024, ge=1024)
    catalog_image_timeout_seconds: int = Field(default=15, ge=1, le=120)
    catalog_image_max_redirects: int = Field(default=3, ge=0, le=5)
    catalog_import_preview_ttl_seconds: int = Field(default=86400, ge=300, le=604800)
    batch_document_max_bytes: int = Field(default=20 * 1024 * 1024, ge=1024)
    batch_max_items: int = Field(default=200, ge=1, le=200)
    batch_parse_max_retries: int = Field(default=2, ge=0, le=5)
    global_batch_concurrency: int = Field(default=2, ge=1, le=16)
    default_batch_concurrency: int = Field(default=2, ge=1, le=16)
    qdrant_url: str = "http://127.0.0.1:6333"
    qdrant_api_key: SecretStr = SecretStr("")
    qdrant_collection: str = "video_director_products"
    qdrant_timeout_seconds: int = Field(default=10, ge=1, le=120)
    embedding_model: str = "text-embedding-3-small"
    embedding_vector_size: int = Field(default=1536, ge=3, le=4096)

    @classmethod
    def load(cls) -> "Settings":
        value = cls()
        value.data_dir = value.data_dir.resolve()
        return value

    @property
    def estimated_seedance_cost_cny(self) -> float:
        """Estimate Seedance from the recent 151,078-token successful-run average."""

        profile = SEEDANCE_PROFILES.get(self.seedance_model)
        if profile is None:
            raise ValueError(f"不支持的 Seedance 模型：{self.seedance_model}")
        return round(
            151_078
            * (self.seedance_duration_seconds / 15)
            * float(profile["rate_cny_per_million_tokens"])
            / 1_000_000,
            2,
        )

    @property
    def cost_breakdown_cny(self) -> tuple[dict[str, str | float], ...]:
        """Expose the conservative end-to-end MVP budget as user-facing line items."""

        analysis = round(self.openai_cost_allowance_cny * 8 / 35, 2)
        creative = round(self.openai_cost_allowance_cny * 7 / 35, 2)
        board = round(self.openai_cost_allowance_cny * 8 / 35, 2)
        storyboard = round(
            self.openai_cost_allowance_cny - analysis - creative - board,
            2,
        )
        return (
            {
                "key": "product_analysis",
                "label": "产品 AI 分析",
                "provider": "GPT-5.6 Luna",
                "cost_cny": analysis,
                "note": "首次入库，仅读取 1 张产品图",
            },
            {
                "key": "creative_plan",
                "label": "创意方案",
                "provider": "GPT-5.6 Luna",
                "cost_cny": creative,
                "note": "15 秒脚本方向与卖点编排",
            },
            {
                "key": "visual_board",
                "label": "视觉画板",
                "provider": "GPT Image 2 Low",
                "cost_cny": board,
                "note": "读取 1 张受限尺寸产品图并生成 1 张画板",
            },
            {
                "key": "storyboard",
                "label": "连续分镜",
                "provider": "GPT-5.6 Luna",
                "cost_cny": storyboard,
                "note": "结构化 15 秒连续分镜",
            },
            {
                "key": "seedance_video",
                "label": "15 秒视频",
                "provider": (
                    f"{SEEDANCE_PROFILES[self.seedance_model]['label']} "
                    f"{self.seedance_resolution.upper()}"
                ),
                "cost_cny": self.estimated_seedance_cost_cny,
                "note": "完整动态生成，含音频",
            },
            {
                "key": "local_processing",
                "label": "下载、升清与验收",
                "provider": "本地 FFmpeg",
                "cost_cny": 0.0,
                "note": "本机执行，不产生模型调用费",
            },
        )

    @property
    def stage_costs_cny(self) -> dict[str, float]:
        """Map paid estimates to the workflow stage that initiates each call."""

        by_key = {str(item["key"]): float(item["cost_cny"]) for item in self.cost_breakdown_cny}
        return {
            "generate_creative_plan": by_key["creative_plan"],
            "generate_board": by_key["visual_board"],
            "generate_storyboard": by_key["storyboard"],
            "submit_seedance": by_key["seedance_video"],
        }

    @property
    def estimated_run_cost_cny(self) -> float:
        """Recent-average estimate for the selected supported profile.

        Seedance 480P is estimated from the 151,078-token average observed across
        recent successful 15-second runs and the selected model's public
        no-video-input rate. OpenAI uses the recent per-run billing average.
        """
        return round(self.estimated_seedance_cost_cny + self.openai_cost_allowance_cny, 2)

    def assert_budget_profile(self) -> None:
        seedance_profile = SEEDANCE_PROFILES.get(self.seedance_model)
        supported = (
            seedance_profile is not None
            and self.seedance_resolution == "480p"
            and self.seedance_duration_seconds == 15
            and self.openai_reasoning_model == "gpt-5.6-luna"
            and self.openai_reasoning_effort in {"none", "low"}
            and self.openai_creative_plan_max_output_tokens == 3000
            and self.openai_storyboard_max_output_tokens == 4000
            and self.openai_vision_detail == "low"
            and self.openai_vision_image_limit == 1
            and self.openai_image_quality == "low"
            and self.openai_board_use_reference_images
            and self.seedance_reference_image_limit == 2
            and self.openai_cost_allowance_cny >= 0.36
            and self.max_run_cost_cny
            <= float(seedance_profile["max_run_cost_cny"])
        )
        if not supported:
            raise ValueError("当前模型或清晰度配置不满足支持的预算策略")
        if self.estimated_run_cost_cny > self.max_run_cost_cny:
            raise ValueError("预估费用超过任务预算上限")

    def public_summary(self) -> dict[str, object]:
        return {
            "openai_configured": bool(self.openai_api_key.get_secret_value()),
            "ark_configured": bool(self.ark_api_key.get_secret_value()),
            "openai_reasoning_model": self.openai_reasoning_model,
            "openai_image_model": self.openai_image_model,
            "seedance_model": self.seedance_model,
            "seedance_resolution": self.seedance_resolution,
            "estimated_run_cost_cny": self.estimated_run_cost_cny,
            "max_run_cost_cny": self.max_run_cost_cny,
            "cost_breakdown_cny": self.cost_breakdown_cny,
            "data_dir": str(self.data_dir),
        }
