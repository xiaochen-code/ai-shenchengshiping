import os

import pytest


@pytest.mark.skipif(
    os.getenv("CONFIRM_PAID_SMOKE") != "YES",
    reason="paid smoke requires CONFIRM_PAID_SMOKE=YES",
)
def test_real_paid_smoke(real_system) -> None:
    product_id = os.environ["PAID_SMOKE_PRODUCT_ID"]
    run_id = real_system.create_run(product_id)
    real_system.run_until_terminal(run_id, timeout_seconds=1800)
    assert real_system.runs.get(run_id)["status"] in {
        "completed",
        "completed_with_warnings",
    }
    assert real_system.seedance_create_count(run_id) == 1
