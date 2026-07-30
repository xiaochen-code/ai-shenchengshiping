from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError

from video_director.catalog import ProductDimensions
from video_director.config import Settings
from video_director.db import Database
from video_director.models import ProductAnalysis
from video_director.repos import ProductRepository, RunRepository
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
        dimensions={"length": 25, "width": 8, "height": 10, "unit": "cm"},
        scale_constraints=["人物手持时保持约25厘米长度的真实比例"],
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


def test_default_profile_uses_recent_average_and_stays_below_five_yuan(
    tmp_path: Path,
) -> None:
    low_cost = settings(tmp_path)
    low_cost.assert_budget_profile()
    assert low_cost.openai_board_use_reference_images is True
    assert low_cost.seedance_reference_image_limit == 3
    assert low_cost.max_run_cost_cny == 5.0
    assert low_cost.openai_cost_allowance_cny == 0.36
    assert low_cost.estimated_seedance_cost_cny == 3.47
    assert low_cost.estimated_run_cost_cny == 3.83
    breakdown = {item["key"]: item["cost_cny"] for item in low_cost.cost_breakdown_cny}
    assert sum(breakdown.values()) == pytest.approx(3.83)
    assert breakdown == {
        "product_analysis": 0.08,
        "creative_plan": 0.07,
        "visual_board": 0.08,
        "storyboard": 0.13,
        "seedance_video": 3.47,
        "local_processing": 0.0,
    }
    assert low_cost.stage_costs_cny["submit_seedance"] == 3.47

    expensive = Settings(
        data_dir=tmp_path / "other-data",
        openai_api_key=SecretStr("openai-secret"),
        ark_api_key=SecretStr("ark-secret"),
        seedance_model="doubao-seedance-2-0-260128",
        _env_file=None,
    )
    with pytest.raises(ValueError, match="不满足 5 元预算策略"):
        expensive.assert_budget_profile()


def test_seedance_character_asset_uri_is_normalized(tmp_path: Path) -> None:
    value = Settings(
        data_dir=tmp_path,
        openai_api_key=SecretStr("openai"),
        ark_api_key=SecretStr("ark"),
        seedance_character_asset_id=" asset-20260730142706-n85wc ",
        _env_file=None,
    )

    assert value.seedance_character_asset_uri == (
        "asset://asset-20260730142706-n85wc"
    )


@pytest.mark.parametrize(
    ("asset_id", "message"),
    [
        ("", "Seedance character asset ID missing"),
        ("group-20260730142706-628p9", "Seedance character asset ID invalid"),
        (
            "asset://asset-20260730142706-n85wc",
            "Seedance character asset ID invalid",
        ),
    ],
)
def test_seedance_character_asset_uri_rejects_invalid_values(
    tmp_path: Path,
    asset_id: str,
    message: str,
) -> None:
    value = Settings(
        data_dir=tmp_path,
        openai_api_key=SecretStr("openai"),
        ark_api_key=SecretStr("ark"),
        seedance_character_asset_id=asset_id,
        _env_file=None,
    )

    with pytest.raises(ValueError, match=message):
        _ = value.seedance_character_asset_uri


def test_storage_hashes_and_blocks_path_escape(tmp_path: Path) -> None:
    store = ArtifactStore(tmp_path)
    stored = store.atomic_write(Path("runs/r1/value.json"), b'{"ok":true}')
    assert stored.sha256 == "4062edaf750fb8074e7e83e0c9028c94e32468a8b6f1614774328ef045150f93"
    with pytest.raises(ValueError, match="escapes data directory"):
        store.atomic_write(Path("../secret"), b"x")


def test_setting_dimensions_resets_analysis(tmp_path: Path) -> None:
    db = Database(tmp_path / "app.db")
    db.migrate()
    products = ProductRepository(db)
    product_id = products.create("Cup", "", sku="CUP-1", family_name="Cup")
    products.save_analysis(product_id, analysis())

    products.set_dimensions(
        product_id,
        ProductDimensions(length=25, width=8, height=10, unit="cm"),
    )

    product = products.get(product_id)
    assert (
        product["dimension_length"],
        product["dimension_width"],
        product["dimension_height"],
        product["dimension_unit"],
    ) == (25, 8, 10, "cm")
    assert product["analysis_status"] == "draft"
    assert product["analysis_json"] is None
    assert products.has_dimensions(product_id) is True


@pytest.mark.parametrize("value", [0, -1, float("inf"), float("nan")])
def test_dimensions_require_positive_finite_values(value: float) -> None:
    with pytest.raises(ValidationError):
        ProductDimensions(length=value, width=8, height=10, unit="cm")


def test_only_confirmed_product_returns_snapshot(tmp_path: Path) -> None:
    db = Database(tmp_path / "app.db")
    db.migrate()
    products = ProductRepository(db)
    product_id = products.create("Travel cup", "No capacity claim")
    with pytest.raises(ValueError, match="not confirmed"):
        products.snapshot(product_id)
    products.set_dimensions(product_id, ProductDimensions(length=25, width=8, height=10, unit="cm"))
    products.save_analysis(product_id, analysis())
    products.confirm(product_id)
    assert products.snapshot(product_id)["analysis"]["forbidden_claims"] == [
        "leakproof",
        "insulated",
    ]


def test_confirmed_catalog_product_snapshot_locks_variant_identity(
    tmp_path: Path,
) -> None:
    db = Database(tmp_path / "app.db")
    db.migrate()
    products = ProductRepository(db)
    product_id = products.create(
        "Pink Dryer",
        "No unsupported claims",
        sku="TEST-PINK-DRYER",
        family_name="Pink Dryer",
        color="Pink",
        variant_attributes={"voltage": "220V"},
        family_selling_points=["easy to carry"],
    )
    products.set_dimensions(product_id, ProductDimensions(length=25, width=8, height=10, unit="cm"))
    products.save_analysis(product_id, analysis())
    products.confirm(product_id)

    snapshot = products.snapshot(product_id)

    assert str(snapshot["sku"]).startswith("TEST-")
    assert snapshot["family_id"]
    assert snapshot["variant_attributes"] == {"voltage": "220V"}
    assert snapshot["family"]["name"] == "Pink Dryer"
    assert snapshot["family"]["shared_selling_points"] == ["easy to carry"]


def test_remove_unused_product_deletes_it(tmp_path: Path) -> None:
    db = Database(tmp_path / "app.db")
    db.migrate()
    products = ProductRepository(db, tmp_path)
    product_id = products.create("Cup", "", sku="DELETE-1", family_name="Cup")
    result = products.remove(product_id)
    assert result.mode == "deleted"
    with pytest.raises(ValueError, match="product not found"):
        products.get(product_id)


def test_remove_referenced_product_archives_and_restore_recovers(tmp_path: Path) -> None:
    db = Database(tmp_path / "app.db")
    db.migrate()
    products = ProductRepository(db, tmp_path)
    product_id = products.create("Cup", "", sku="ARCHIVE-1", family_name="Cup")
    products.set_dimensions(product_id, ProductDimensions(length=25, width=8, height=10, unit="cm"))
    products.save_analysis(product_id, analysis())
    products.confirm(product_id)
    RunRepository(db).create(product_id, products.snapshot(product_id), "")

    assert products.remove(product_id).mode == "archived"
    assert product_id not in {row["id"] for row in products.list_all()}
    assert product_id in {row["id"] for row in products.list_archived()}

    products.restore(product_id)
    assert product_id in {row["id"] for row in products.list_all()}


def test_cancel_marks_run_and_unfinished_stages_cancelled(tmp_path: Path) -> None:
    db = Database(tmp_path / "app.db")
    db.migrate()
    product_id = ProductRepository(db).create("Cup", "")
    runs = RunRepository(db)
    run_id = runs.create(product_id, {}, "")

    runs.cancel(run_id)

    assert runs.get(run_id)["status"] == "cancelled"
    assert {stage["status"] for stage in runs.list_stages(run_id)} == {"cancelled"}


def test_completed_run_can_be_marked_and_cleared_for_later_editing(tmp_path: Path) -> None:
    db = Database(tmp_path / "app.db")
    db.migrate()
    product_id = ProductRepository(db).create("Cup", "")
    runs = RunRepository(db)
    run_id = runs.create(product_id, {}, "")
    with db.transaction() as connection:
        connection.execute("UPDATE runs SET status='completed' WHERE id=?", (run_id,))

    runs.mark_edit_later(run_id)
    first_mark = runs.get(run_id)["edit_later_at"]
    runs.mark_edit_later(run_id)

    assert first_mark is not None
    assert runs.get(run_id)["edit_later_at"] == first_mark

    runs.clear_edit_later(run_id)
    runs.clear_edit_later(run_id)

    assert runs.get(run_id)["edit_later_at"] is None


def test_active_run_cannot_be_marked_for_later_editing(tmp_path: Path) -> None:
    db = Database(tmp_path / "app.db")
    db.migrate()
    product_id = ProductRepository(db).create("Cup", "")
    runs = RunRepository(db)
    run_id = runs.create(product_id, {}, "")

    with pytest.raises(ValueError, match="no completed video"):
        runs.mark_edit_later(run_id)


def test_stage_completion_after_cancel_does_not_advance(tmp_path: Path) -> None:
    db = Database(tmp_path / "app.db")
    db.migrate()
    product_id = ProductRepository(db).create("Cup", "")
    runs = RunRepository(db)
    run_id = runs.create(product_id, {}, "")
    with db.transaction() as connection:
        connection.execute(
            "UPDATE stages SET status='running' WHERE run_id=? AND stage_name='prepare_input'",
            (run_id,),
        )
        connection.execute("UPDATE runs SET status='running' WHERE id=?", (run_id,))

    runs.cancel(run_id)
    runs.complete_stage(run_id, "prepare_input")

    stages = {stage["stage_name"]: stage["status"] for stage in runs.list_stages(run_id)}
    assert stages["prepare_input"] == "cancelled"
    assert stages["generate_creative_plan"] == "cancelled"


@pytest.mark.parametrize("status", ["completed", "failed", "submission_unknown", "cancelled"])
def test_terminal_run_cannot_be_cancelled(tmp_path: Path, status: str) -> None:
    db = Database(tmp_path / "app.db")
    db.migrate()
    product_id = ProductRepository(db).create("Cup", "")
    runs = RunRepository(db)
    run_id = runs.create(product_id, {}, "")
    with db.transaction() as connection:
        connection.execute("UPDATE runs SET status=? WHERE id=?", (status, run_id))

    with pytest.raises(ValueError, match="cannot be cancelled"):
        runs.cancel(run_id)
