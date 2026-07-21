from fastapi.testclient import TestClient

from video_director.web import create_app


def brief_csv(sku: str, count: int = 2) -> bytes:
    rows = [
        "任务编号,SKU,产品名称,品牌,型号,颜色,规格JSON,场景,钩子,卖点,镜头或对白要求,图片,备注"
    ]
    rows.extend(
        f"{index},{sku},Cup,,,,{{}},场景{index},痛点开场,便携,自然对白,,不要字幕"
        for index in range(1, count + 1)
    )
    return ("\n".join(rows) + "\n").encode("utf-8-sig")


def ready_batch(local_system, count: int = 2) -> tuple[str, list[str]]:
    local_system.create_confirmed_product()
    services = local_system.services
    batch_id = services.batch_service.import_and_match(
        "brief.csv",
        brief_csv("TEST-CUP", count),
    )
    item_ids = [str(item["id"]) for item in services.batches.list_items(batch_id)]
    return batch_id, item_ids


def test_selected_and_all_start_preview_require_second_confirmation(
    local_system,
) -> None:
    batch_id, item_ids = ready_batch(local_system)
    client = TestClient(create_app(local_system.services))

    review = client.get(f"/batches/{batch_id}/review")
    selected = client.post(
        f"/batches/{batch_id}/start/preview",
        data={"scope": "selected", "item_ids": item_ids[0]},
    )
    all_items = client.post(
        f"/batches/{batch_id}/start/preview",
        data={"scope": "all"},
    )

    assert "选择并预估" in review.text
    assert selected.status_code == 200
    assert "二次确认" in selected.text
    assert "共 1 条" in selected.text
    assert "确认启动" in selected.text
    assert all_items.status_code == 200
    assert "共 2 条" in all_items.text
    assert local_system.services.runs.list_recent() == []


def test_start_rechecks_budget_and_duplicate_submit_is_idempotent(local_system) -> None:
    batch_id, item_ids = ready_batch(local_system)
    services = local_system.services
    client = TestClient(create_app(services))
    estimate = round(len(item_ids) * services.settings.estimated_run_cost_cny, 2)
    rejected = client.post(
        f"/batches/{batch_id}/start",
        data={"item_ids": item_ids, "budget_limit": str(estimate - 0.01)},
    )
    first = client.post(
        f"/batches/{batch_id}/start",
        data={"item_ids": item_ids, "budget_limit": str(estimate)},
        follow_redirects=False,
    )
    duplicate = client.post(
        f"/batches/{batch_id}/start",
        data={"item_ids": item_ids, "budget_limit": str(estimate)},
        follow_redirects=False,
    )

    assert rejected.status_code == 422
    assert first.status_code == 303
    assert duplicate.status_code == 303
    items = services.batches.list_items(batch_id)
    assert len({item["run_id"] for item in items}) == 2
    assert first.headers["location"] == f"/batches/{batch_id}/results"


def test_results_controls_links_and_utf8_bom_csv(local_system) -> None:
    batch_id, item_ids = ready_batch(local_system, 3)
    services = local_system.services
    client = TestClient(create_app(services))
    estimate = round(len(item_ids) * services.settings.estimated_run_cost_cny, 2)
    client.post(
        f"/batches/{batch_id}/start",
        data={"item_ids": item_ids, "budget_limit": str(estimate)},
    )

    page = client.get(f"/batches/{batch_id}/results")
    paused = client.post(
        f"/batches/{batch_id}/pause", follow_redirects=False
    )
    resumed = client.post(
        f"/batches/{batch_id}/resume", follow_redirects=False
    )
    exported = client.get(f"/batches/{batch_id}/results.csv")

    assert page.status_code == 200
    assert "批量生成进度" in page.text
    assert "/runs/" in page.text
    assert "暂停新增任务" in page.text
    assert paused.status_code == 303
    assert resumed.status_code == 303
    assert exported.status_code == 200
    assert exported.content.startswith(b"\xef\xbb\xbf")
    decoded = exported.content.decode("utf-8-sig")
    assert "source_locator" in decoded
    assert "TEST-CUP" in decoded
    assert "run_id" in decoded
    assert "estimated_cost_cny" in decoded
    assert "variant_index" in decoded
    assert "variant_count" in decoded
    assert "failure_stage" in decoded
    assert "failure_reason" in decoded


def test_failed_item_retry_route_keeps_the_existing_run(local_system) -> None:
    batch_id, item_ids = ready_batch(local_system, 1)
    services = local_system.services
    client = TestClient(create_app(services))
    estimate = services.settings.estimated_run_cost_cny
    client.post(
        f"/batches/{batch_id}/start",
        data={"item_ids": item_ids[0], "budget_limit": str(estimate)},
    )
    run_id = str(services.batches.get_item(item_ids[0])["run_id"])
    with services.db.transaction() as connection:
        connection.execute(
            """UPDATE stages SET status='failed',error_code='provider_error'
               WHERE run_id=? AND stage_name='prepare_input'""",
            (run_id,),
        )
        connection.execute(
            """UPDATE runs SET status='failed',current_stage='prepare_input',
               error_code='provider_error' WHERE id=?""",
            (run_id,),
        )
    services.batch_scheduler.reconcile()

    response = client.post(
        f"/batch-items/{item_ids[0]}/retry", follow_redirects=False
    )

    assert response.status_code == 303
    assert services.batches.get_item(item_ids[0])["run_id"] == run_id
    assert services.runs.get(run_id)["status"] == "running"
