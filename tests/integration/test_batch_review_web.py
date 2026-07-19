from fastapi.testclient import TestClient

from video_director.web import create_app


def brief_csv(sku: str) -> bytes:
    return (
        "任务编号,SKU,产品名称,品牌,型号,颜色,规格JSON,场景,钩子,卖点,镜头或对白要求,图片,备注\n"
        f"1,{sku},Cup,,,,{{}},户外,痛点开场,便携,自然对白,,不要字幕\n"
    ).encode("utf-8-sig")


def test_batch_upload_and_review_page_show_auditable_match(local_system) -> None:
    product_id = local_system.create_confirmed_product()
    services = local_system.services
    client = TestClient(create_app(services))
    page = client.get("/batches/new")
    assert page.status_code == 200
    assert 'accept=".docx,.xlsx,.csv"' in page.text

    response = client.post(
        "/batches/new",
        files={"brief_file": ("brief.csv", brief_csv("TEST-CUP"), "text/csv")},
        follow_redirects=False,
    )
    assert response.status_code == 303
    review = client.get(response.headers["location"])
    assert review.status_code == 200
    assert "row:2" in review.text
    assert "痛点开场" in review.text
    assert "TEST-CUP" in review.text
    assert "选择并预估" in review.text
    assert product_id in review.text


def test_batch_upload_page_offers_xlsx_template(local_system) -> None:
    client = TestClient(create_app(local_system.services))

    page = client.get("/batches/new")
    template = client.get("/batches/template.xlsx")

    assert page.status_code == 200
    assert "下载 XLSX 模板" in page.text
    assert template.status_code == 200
    assert template.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert template.content.startswith(b"PK")


def test_manual_review_requires_actor_and_reason(local_system) -> None:
    product_id = local_system.create_confirmed_product()
    services = local_system.services
    batch_id = services.batch_service.import_and_match("brief.csv", brief_csv("TEST-CUP"))
    item_id = str(services.batches.list_items(batch_id)[0]["id"])
    client = TestClient(create_app(services))
    response = client.post(
        f"/batch-items/{item_id}/review",
        data={"product_id": product_id, "reviewer": "", "reason": ""},
    )
    assert response.status_code == 422
