from pathlib import Path

import pytest
from pydantic import SecretStr

from video_director.config import Settings
from video_director.db import Database
from video_director.models import ProductAnalysis
from video_director.repos import ProductRepository
from video_director.storage import ArtifactStore


def settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        openai_api_key=SecretStr("openai-secret"),
        ark_api_key=SecretStr("ark-secret"),
        _env_file=None,
    )


def analysis() -> ProductAnalysis:
    return ProductAnalysis(
        category="drinkware",
        use_cases=["daily hydration"],
        shape_and_structure=["tall body"],
        colors_and_materials=["cream and blue"],
        brand_text=["ENJOY HAPPINESS"],
        identifying_parts=["oval handle", "straight straw"],
        allowed_selling_points=["easy to carry"],
        forbidden_claims=["leakproof", "insulated"],
        appearance_lock="Preserve the visible body, handle, lid, straw, colors and proportions.",
    )


def test_public_config_never_contains_secrets(tmp_path: Path) -> None:
    rendered = repr(settings(tmp_path).public_summary())
    assert "openai-secret" not in rendered
    assert "ark-secret" not in rendered


def test_storage_hashes_and_blocks_path_escape(tmp_path: Path) -> None:
    store = ArtifactStore(tmp_path)
    stored = store.atomic_write(Path("runs/r1/value.json"), b'{"ok":true}')
    assert stored.sha256 == "4062edaf750fb8074e7e83e0c9028c94e32468a8b6f1614774328ef045150f93"
    with pytest.raises(ValueError, match="escapes data directory"):
        store.atomic_write(Path("../secret"), b"x")


def test_only_confirmed_product_returns_snapshot(tmp_path: Path) -> None:
    db = Database(tmp_path / "app.db")
    db.migrate()
    products = ProductRepository(db)
    product_id = products.create("Travel cup", "No capacity claim")
    with pytest.raises(ValueError, match="not confirmed"):
        products.snapshot(product_id)
    products.save_analysis(product_id, analysis())
    products.confirm(product_id)
    assert products.snapshot(product_id)["analysis"]["forbidden_claims"] == [
        "leakproof",
        "insulated",
    ]
