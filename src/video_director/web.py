from dataclasses import dataclass
import csv
from datetime import UTC, datetime
import io
import json
from pathlib import Path
import shutil
import tempfile
from typing import Annotated
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile
from zoneinfo import ZoneInfo

import httpx
from qdrant_client import QdrantClient
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse
from fastapi import APIRouter, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from starlette.background import BackgroundTask
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from video_director.batch_budget import BatchBudgetService
from video_director.batch_files import build_batch_template
from video_director.catalog_images import ImageZipLimits, SafeImageFetcher, validate_image
from video_director.catalog_import import CatalogImporter
from video_director.catalog import CatalogRow, ProductDimensions
from video_director.batch_repos import BatchRepository
from video_director.batch_scheduler import BatchScheduler
from video_director.batch_service import BatchService
from video_director.brief_parser import BriefParser
from video_director.importers.catalog_files import (
    build_catalog_template,
    build_simple_catalog_template,
)
from video_director.product_index import ProductVectorIndex, QdrantTransport
from video_director.product_matcher import LlmEvidenceReviewer, ProductMatcher
from video_director.prompt_presets import PromptPresetRepository
from video_director.product_folder_import import ProductFolderImporter
from video_director.product_review import (
    format_product_analysis_json,
    parse_product_analysis_json,
)
from video_director.product_analysis_queue import ProductAnalysisQueue
from video_director.providers.errors import TransientProviderError
from video_director.quick_batch import (
    QuickBatchService,
    QuickBatchStartKeyError,
    QuickBatchValidationError,
)
from video_director.config import Settings
from video_director.db import Database
from video_director.dimension_profiles import parse_dimension_selection
from video_director.media import MediaValidator
from video_director.providers.openai_provider import OpenAIProvider
from video_director.providers.seedance import SeedanceProvider
from video_director.repos import (
    STAGES,
    ApiAttemptRepository,
    ArtifactRepository,
    ProductRepository,
    RunRepository,
)
from video_director.services import ProductService
from video_director.storage import ArtifactStore
from video_director.workflow import StageHandlers, Worker

ROOT = Path(__file__).parent
templates = Jinja2Templates(directory=ROOT / "templates")
router = APIRouter()
BEIJING_TZ = ZoneInfo("Asia/Shanghai")
XLSX_MEDIA_TYPE = (
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
)
def format_beijing_time(value: object) -> str:
    parsed = datetime.fromisoformat(str(value))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(BEIJING_TZ).strftime("%Y-%m-%d %H:%M")

STAGE_LABELS = {
    "prepare_input": "固化产品输入",
    "generate_creative_plan": "生成创意方案",
    "compile_board_prompt": "编译画板提示词",
    "generate_board": "生成视觉画板",
    "generate_storyboard": "生成连续分镜",
    "compile_seedance_prompt": "编译视频提示词",
    "submit_seedance": "提交 Seedance",
    "poll_seedance": "等待视频生成",
    "download_video": "下载成片",
    "validate_media": "媒体质量检查",
}

STAGE_COST_LABELS = {
    "prepare_input": "本地处理",
    "generate_creative_plan": "GPT 文本/视觉",
    "compile_board_prompt": "本地处理",
    "generate_board": "GPT Image",
    "generate_storyboard": "GPT 文本/视觉",
    "compile_seedance_prompt": "本地处理",
    "submit_seedance": "Seedance 15 秒",
    "poll_seedance": "状态查询",
    "download_video": "本地下载/升清",
    "validate_media": "本地验收",
}

STATUS_LABELS = {
    "waiting": "等待调度",
    "queued": "等待执行",
    "running": "生成中",
    "completed": "已完成",
    "completed_with_warnings": "完成但有提醒",
    "failed": "执行失败",
    "submission_unknown": "提交状态未知",
    "cancelled": "已停止",
}


@dataclass
class Services:
    """The web layer's explicit dependencies, kept injectable for offline tests."""

    settings: Settings
    db: Database
    store: ArtifactStore
    products: ProductRepository
    runs: RunRepository
    artifacts: ArtifactRepository
    attempts: ApiAttemptRepository
    product_service: ProductService
    worker: Worker
    catalog_importer: CatalogImporter
    batches: BatchRepository
    batch_service: BatchService
    batch_budget: BatchBudgetService
    batch_scheduler: BatchScheduler
    quick_batch: QuickBatchService
    product_index: ProductVectorIndex
    prompt_presets: PromptPresetRepository
    product_folder_importer: ProductFolderImporter
    product_analysis_queue: ProductAnalysisQueue


def cost_context(settings: Settings) -> dict[str, object]:
    """Keep every budget label sourced from the same validated settings."""

    breakdown = settings.cost_breakdown_cny
    return {
        "cost_breakdown": breakdown,
        "cost_by_key": {str(item["key"]): float(item["cost_cny"]) for item in breakdown},
        "estimated_cost_cny": settings.estimated_run_cost_cny,
        "max_cost_cny": settings.max_run_cost_cny,
    }


def build_services(
    settings: Settings,
    openai_provider: object | None = None,
    seedance_provider: object | None = None,
) -> Services:
    """Build the local application graph without making provider requests."""
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    db = Database(settings.data_dir / "app.db")
    db.migrate()
    store = ArtifactStore(settings.data_dir)
    products = ProductRepository(db, settings.data_dir)
    runs = RunRepository(db)
    artifacts = ArtifactRepository(db)
    attempts = ApiAttemptRepository(db)
    openai = openai_provider or OpenAIProvider(settings)
    seedance = seedance_provider or SeedanceProvider(settings)
    handlers = StageHandlers(
        runs,
        products,
        artifacts,
        attempts,
        store,
        openai,
        seedance,
        MediaValidator(),
        settings,
    )
    image_fetcher = SafeImageFetcher(
        httpx.Client(
            follow_redirects=False,
            trust_env=False,
            limits=httpx.Limits(max_keepalive_connections=0),
        ),
        settings.catalog_image_max_bytes,
        settings.catalog_image_timeout_seconds,
        settings.catalog_image_max_redirects,
    )
    batches = BatchRepository(db)
    qdrant_client = QdrantClient(
        url=settings.qdrant_url,
        api_key=settings.qdrant_api_key.get_secret_value() or None,
        timeout=settings.qdrant_timeout_seconds,
        check_compatibility=False,
    )
    product_index = ProductVectorIndex(
        products,
        openai,
        QdrantTransport(qdrant_client, settings.qdrant_collection),
        settings.embedding_vector_size,
    )
    matcher = ProductMatcher(products, product_index, LlmEvidenceReviewer(openai))
    brief_parser = BriefParser(
        openai, settings.batch_parse_max_retries, settings.batch_max_items
    )
    batch_budget = BatchBudgetService(db, batches, settings)
    batch_scheduler = BatchScheduler(
        db,
        products,
        runs,
        settings.global_batch_concurrency,
    )
    product_service = ProductService(products, openai)
    product_analysis_queue = ProductAnalysisQueue(db, product_service, products)
    return Services(
        settings=settings,
        db=db,
        store=store,
        products=products,
        runs=runs,
        artifacts=artifacts,
        attempts=attempts,
        product_service=product_service,
        worker=Worker(
            runs,
            handlers.mapping(),
            store,
            settings.worker_lease_seconds,
            batch_scheduler,
            analysis_queue=product_analysis_queue,
        ),
        catalog_importer=CatalogImporter(products, store, settings, image_fetcher),
        batches=batches,
        batch_service=BatchService(
            batches,
            matcher,
            brief_parser,
            settings.batch_document_max_bytes,
            settings.batch_max_items,
        ),
        batch_budget=batch_budget,
        batch_scheduler=batch_scheduler,
        quick_batch=QuickBatchService(db, settings, products, runs),
        product_index=product_index,
        prompt_presets=PromptPresetRepository(db),
        product_folder_importer=ProductFolderImporter(
            store,
            products,
            ImageZipLimits(
                settings.catalog_zip_max_bytes,
                settings.catalog_unpacked_max_bytes,
                settings.catalog_max_files,
                settings.catalog_image_max_bytes,
            ),
            settings.catalog_import_preview_ttl_seconds,
        ),
        product_analysis_queue=product_analysis_queue,
    )


def decode_image(payload: bytes, max_bytes: int) -> tuple[str, int, int, str]:
    """Validate image bytes independently of the browser-provided content type."""
    try:
        image = validate_image(payload, max_bytes)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return image.mime_type, image.width, image.height, image.suffix


@router.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    return RedirectResponse("/products", status_code=303)


@router.get("/products", response_class=HTMLResponse)
def products_page(request: Request) -> HTMLResponse:
    services: Services = request.app.state.services
    archived_mode = request.query_params.get("archived") == "1"
    workspace_mode = request.query_params.get("workspace") == "1"
    selection_mode = workspace_mode and request.query_params.get("select") == "1"
    products = (
        services.products.list_archived()
        if archived_mode
        else services.products.list_all()
    )
    for product in products:
        reasons = QuickBatchService.ineligibility_reasons(product)
        product["quick_batch_eligible"] = not reasons
        product["quick_batch_reason"] = "；".join(reasons)
        product["analysis"] = (
            json.loads(str(product["analysis_json"])) if product["analysis_json"] else None
        )
        product["analysis_json_display"] = (
            format_product_analysis_json(str(product["analysis_json"]))
            if product["analysis_json"]
            else ""
        )
        profile = str(product.get("dimension_profile") or "standard")
        product["dimension_value_1"] = product.get("dimension_length")
        product["dimension_value_2"] = (
            product.get("dimension_height")
            if profile == "round"
            else product.get("dimension_width")
        )
        product["dimension_value_3"] = (
            None if profile in {"round", "cable"} else product.get("dimension_height")
        )
        try:
            product["dimension_labels"] = json.loads(
                str(product.get("dimension_labels_json") or '["长","宽","高"]')
            )
        except json.JSONDecodeError:
            product["dimension_labels"] = ["长", "宽", "高"]
    return templates.TemplateResponse(
        request,
        "products.html",
        {
            "products": products,
            "archived_mode": archived_mode,
            "selection_mode": selection_mode,
            **cost_context(services.settings),
        },
    )


@router.get("/batches/new", response_class=HTMLResponse)
def batch_new_page(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "batch_new.html",
        {"limits": request.app.state.services.settings},
    )


@router.get("/batches/template.xlsx")
def batch_template() -> Response:
    return Response(
        build_batch_template(),
        media_type=XLSX_MEDIA_TYPE,
        headers={
            "Content-Disposition": 'attachment; filename="batch-video-template.xlsx"'
        },
    )


@router.post("/batches/new")
async def create_batch(
    request: Request, brief_file: Annotated[UploadFile, File()]
) -> RedirectResponse:
    payload = await brief_file.read()
    try:
        batch_id = request.app.state.services.batch_service.import_and_match(
            brief_file.filename or "brief.csv", payload
        )
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return RedirectResponse(f"/batches/{batch_id}/review", status_code=303)


def quick_batch_confirmation_response(
    request: Request,
    *,
    preview: object | None,
    issues: list[str] | None = None,
    global_creative_request: str = "",
    overrides: dict[str, str] | None = None,
    budget_limit: str | float | None = None,
    concurrency_limit: str | int | None = None,
    start_key: str = "",
    status_code: int = 200,
) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "quick_batch_confirm.html",
        {
            "preview": preview,
            "issues": issues or [],
            "global_creative_request": global_creative_request,
            "overrides": overrides or {},
            "budget_limit": budget_limit,
            "concurrency_limit": concurrency_limit,
            "start_key": start_key,
        },
        status_code=status_code,
    )


def quick_batch_issue_messages(error: ValueError) -> list[str]:
    if isinstance(error, QuickBatchValidationError):
        return [
            f"{issue.product_name or issue.product_id}：{issue.reason}"
            for issue in error.issues
        ]
    return [str(error)]


@router.get("/batches/quick/confirm")
def quick_batch_confirm_get() -> RedirectResponse:
    return RedirectResponse("/products?workspace=1&select=1", status_code=303)


@router.post("/batches/quick/confirm", response_class=HTMLResponse)
def quick_batch_confirm(
    request: Request,
    product_ids: Annotated[list[str] | None, Form()] = None,
) -> HTMLResponse:
    try:
        preview = request.app.state.services.quick_batch.preview(product_ids or [])
    except ValueError as error:
        return quick_batch_confirmation_response(
            request,
            preview=None,
            issues=quick_batch_issue_messages(error),
            status_code=422,
        )
    return quick_batch_confirmation_response(
        request,
        preview=preview,
        start_key=uuid4().hex,
    )


@router.post("/batches/quick/start")
async def quick_batch_start(request: Request) -> Response:
    services: Services = request.app.state.services
    form = await request.form()
    product_ids = [str(value) for value in form.getlist("product_ids")]
    global_request = str(form.get("global_creative_request", ""))
    unique_ids = list(dict.fromkeys(product_ids))
    overrides = {
        product_id: str(form.get(f"creative_request__{product_id}", ""))
        for product_id in unique_ids
    }
    default_variant_value = str(form.get("default_variant_count", "1"))
    budget_value = str(form.get("budget_limit", ""))
    concurrency_value = str(form.get("concurrency_limit", ""))
    start_key = str(form.get("start_key", ""))
    try:
        if not product_ids:
            raise ValueError("请至少选择一个可生成产品")
        try:
            default_variant_count = int(default_variant_value)
        except ValueError as error:
            raise ValueError("每个产品生成数量必须是整数") from error
        variant_count_overrides: dict[str, int] = {}
        for product_id in unique_ids:
            value = str(form.get(f"variant_count__{product_id}", "")).strip()
            if not value:
                continue
            try:
                variant_count_overrides[product_id] = int(value)
            except ValueError as error:
                raise ValueError("单个产品生成数量必须是整数") from error
        try:
            budget_limit = float(budget_value)
        except ValueError as error:
            raise ValueError("预算上限必须是数字") from error
        try:
            concurrency_limit = int(concurrency_value)
        except ValueError as error:
            raise ValueError("并发必须是整数") from error
        batch_id = services.quick_batch.start(
            product_ids,
            global_request,
            overrides,
            budget_limit,
            concurrency_limit,
            default_variant_count=default_variant_count,
            per_product_variant_counts=variant_count_overrides,
            start_key=start_key,
        )
        services.batch_scheduler.tick()
    except ValueError as error:
        try:
            preview = services.quick_batch.preview(product_ids)
        except ValueError:
            preview = None
        retry_start_key = (
            uuid4().hex if isinstance(error, QuickBatchStartKeyError) else start_key
        )
        return quick_batch_confirmation_response(
            request,
            preview=preview,
            issues=quick_batch_issue_messages(error),
            global_creative_request=global_request,
            overrides=overrides,
            budget_limit=budget_value or None,
            concurrency_limit=concurrency_value or None,
            start_key=retry_start_key,
            status_code=422,
        )
    return RedirectResponse(f"/batches/{batch_id}/results", status_code=303)


@router.get("/batches/{batch_id}/review", response_class=HTMLResponse)
def batch_review_page(request: Request, batch_id: str) -> HTMLResponse:
    services: Services = request.app.state.services
    try:
        batch = services.batches.get(batch_id)
    except ValueError as error:
        raise HTTPException(404, "批次不存在") from error
    items = services.batches.list_items(batch_id)
    eligible_ids = set(services.batch_budget.eligible_item_ids(batch_id))
    for item in items:
        item["candidates"] = json.loads(str(item["candidates_json"]))
        item["eligible"] = str(item["id"]) in eligible_ids
    products = services.products.list_all()
    return templates.TemplateResponse(
        request,
        "batch_review.html",
        {
            "batch": batch,
            "items": items,
            "products": products,
            "products_by_id": {str(product["id"]): product for product in products},
        },
    )


@router.post("/batches/{batch_id}/start/preview", response_class=HTMLResponse)
def preview_batch_start(
    request: Request,
    batch_id: str,
    scope: Annotated[str, Form()],
    item_ids: Annotated[list[str] | None, Form()] = None,
) -> HTMLResponse:
    services: Services = request.app.state.services
    if scope not in {"selected", "all"}:
        raise HTTPException(422, "启动范围无效")
    selected = (
        services.batch_budget.eligible_item_ids(batch_id)
        if scope == "all"
        else (item_ids or [])
    )
    try:
        batch = services.batches.get(batch_id)
        preview = services.batch_budget.preview(batch_id, selected)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return templates.TemplateResponse(
        request,
        "batch_start_preview.html",
        {
            "batch": batch,
            "item_ids": selected,
            "preview": preview,
        },
    )


@router.post("/batches/{batch_id}/start")
def start_batch(
    request: Request,
    batch_id: str,
    item_ids: Annotated[list[str], Form()],
    budget_limit: Annotated[float, Form()],
) -> RedirectResponse:
    services: Services = request.app.state.services
    try:
        services.batch_budget.confirm(batch_id, item_ids, budget_limit)
        batch = services.batches.get(batch_id)
        if batch["status"] in {"ready", "review_required"}:
            services.batches.set_batch_state(batch_id, "running")
        elif batch["status"] != "running":
            raise ValueError("batch cannot be started from its current state")
        services.batch_scheduler.tick()
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return RedirectResponse(f"/batches/{batch_id}/results", status_code=303)


def batch_result_context(services: Services, batch_id: str) -> dict[str, object]:
    services.batch_scheduler.reconcile()
    batch = services.batches.get(batch_id)
    items = [
        item for item in services.batches.list_items(batch_id) if item["selected"] == 1
    ]
    completed = 0
    failed = 0
    waiting = 0
    active = 0
    for item in items:
        item["product"] = services.products.get(str(item["product_id"]))
        item["run"] = None
        item["progress"] = 0
        if item["run_id"] is not None:
            run_id = str(item["run_id"])
            run = services.runs.get(run_id)
            stages = services.runs.list_stages(run_id)
            item["run"] = run
            raw_fields = json.loads(str(item["raw_fields_json"] or "{}"))
            item["variant_index"] = raw_fields.get("variant_index", "")
            item["variant_count"] = raw_fields.get("variant_count", "")
            item["progress"] = round(
                sum(stage["status"] == "succeeded" for stage in stages)
                / len(STAGES)
                * 100
            )
        if item["generation_status"] == "completed":
            completed += 1
        if item["generation_status"] in {"failed", "submission_unknown"}:
            failed += 1
        elif item["run"] and item["run"]["status"] == "waiting":
            waiting += 1
        elif item["generation_status"] != "completed":
            active += 1
    recent_failures = [
        item for item in reversed(items)
        if item["generation_status"] in {"failed", "submission_unknown"}
    ][:3]
    return {
        "batch": batch,
        "items": items,
        "completed_count": completed,
        "failed_count": failed,
        "active_count": active,
        "waiting_count": waiting,
        "recent_failures": recent_failures,
    }


@router.get("/batches/{batch_id}/results", response_class=HTMLResponse)
def batch_results_page(request: Request, batch_id: str) -> HTMLResponse:
    try:
        context = batch_result_context(request.app.state.services, batch_id)
    except ValueError as error:
        raise HTTPException(404, "批次不存在") from error
    return templates.TemplateResponse(
        request,
        "batch_result.html",
        context,
    )


@router.post("/batches/{batch_id}/pause")
def pause_batch(request: Request, batch_id: str) -> RedirectResponse:
    try:
        request.app.state.services.batch_scheduler.pause(batch_id)
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    return RedirectResponse(f"/batches/{batch_id}/results", status_code=303)


@router.post("/batches/{batch_id}/resume")
def resume_batch(request: Request, batch_id: str) -> RedirectResponse:
    try:
        request.app.state.services.batch_scheduler.resume(batch_id)
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    return RedirectResponse(f"/batches/{batch_id}/results", status_code=303)


@router.post("/batches/{batch_id}/resume-after-failures")
def resume_batch_after_failures(request: Request, batch_id: str) -> RedirectResponse:
    try:
        request.app.state.services.batch_scheduler.resume_after_failures(batch_id)
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    return RedirectResponse(f"/batches/{batch_id}/results", status_code=303)


@router.post("/batch-items/{item_id}/retry")
def retry_batch_item(request: Request, item_id: str) -> RedirectResponse:
    services: Services = request.app.state.services
    try:
        item = services.batches.get_item(item_id)
        services.batch_scheduler.retry_failed_item(item_id)
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    return RedirectResponse(
        f"/batches/{item['batch_id']}/results",
        status_code=303,
    )


@router.get("/batches/{batch_id}/results.csv")
def export_batch_results(request: Request, batch_id: str) -> Response:
    services: Services = request.app.state.services
    try:
        context = batch_result_context(services, batch_id)
    except ValueError as error:
        raise HTTPException(404, "批次不存在") from error
    output = io.StringIO(newline="")
    fields = (
        "source_locator",
        "source_excerpt",
        "sku",
        "match_status",
        "match_score",
        "run_id",
        "run_status",
        "current_stage",
        "error_code",
        "error_message",
        "variant_index",
        "variant_count",
        "failure_stage",
        "failure_reason",
        "estimated_cost_cny",
        "video_url",
    )
    writer = csv.DictWriter(output, fieldnames=fields)
    writer.writeheader()
    batch = context["batch"]
    for item in context["items"]:
        run = item["run"] or {}
        product = item["product"]
        writer.writerow(
            {
                "source_locator": item["source_locator"],
                "source_excerpt": item["source_excerpt"],
                "sku": product["sku"],
                "match_status": item["match_status"],
                "match_score": item["match_score"],
                "run_id": item["run_id"] or "",
                "run_status": run.get("status", "not_started"),
                "current_stage": run.get("current_stage", ""),
                "error_code": run.get("error_code", ""),
                "error_message": run.get("error_message", ""),
                "variant_index": item.get("variant_index", ""),
                "variant_count": item.get("variant_count", ""),
                "failure_stage": run.get("current_stage", "") if run.get("status") in {"failed", "submission_unknown"} else "",
                "failure_reason": run.get("error_message", "") if run.get("status") in {"failed", "submission_unknown"} else "",
                "estimated_cost_cny": batch["estimated_cost_per_item"],
                "video_url": run.get("video_url", ""),
            }
        )
    return Response(
        output.getvalue().encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="batch-{batch_id}.csv"'
        },
    )


@router.post("/batch-items/{item_id}/review")
def review_batch_item(
    request: Request,
    item_id: str,
    product_id: Annotated[str, Form()],
    reviewer: Annotated[str, Form()],
    reason: Annotated[str, Form()],
) -> RedirectResponse:
    services: Services = request.app.state.services
    try:
        item = services.batches.get_item(item_id)
        services.batches.review(item_id, product_id, reviewer, reason)
        services.batches.recompute_counts(str(item["batch_id"]))
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return RedirectResponse(f"/batches/{item['batch_id']}/review", status_code=303)


@router.post("/batch-items/{item_id}/rematch")
def rematch_batch_item(request: Request, item_id: str) -> RedirectResponse:
    services: Services = request.app.state.services
    try:
        item = services.batches.get_item(item_id)
        services.batch_service.rematch_item(item_id)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return RedirectResponse(f"/batches/{item['batch_id']}/review", status_code=303)


@router.get("/products/import", response_class=HTMLResponse)
def product_import_page(request: Request) -> HTMLResponse:
    services: Services = request.app.state.services
    return templates.TemplateResponse(
        request, "product_import.html", {"report": None, "folder_preview": None, "folder_result": None, "limits": services.settings}
    )


def product_import_response(
    request: Request,
    *,
    folder_preview=None,
    folder_result=None,
    report=None,
    status_code: int = 200,
) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "product_import.html",
        {
            "report": report,
            "folder_preview": folder_preview,
            "folder_result": folder_result,
            "limits": request.app.state.services.settings,
        },
        status_code=status_code,
    )


@router.post("/products/import/folder-preview", response_class=HTMLResponse)
async def preview_product_folders(
    request: Request,
    product_zip: Annotated[UploadFile | None, File()] = None,
    folder_files: Annotated[list[UploadFile] | None, File()] = None,
) -> HTMLResponse:
    try:
        if product_zip is not None and product_zip.filename:
            payload = await product_zip.read()
        elif folder_files:
            output = io.BytesIO()
            with ZipFile(output, "w", ZIP_DEFLATED) as archive:
                for uploaded in folder_files:
                    if uploaded.filename:
                        archive.writestr(uploaded.filename, await uploaded.read())
            payload = output.getvalue()
        else:
            raise ValueError("请选择产品文件夹或 ZIP")
        preview = request.app.state.services.product_folder_importer.preview(payload)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return product_import_response(request, folder_preview=preview)


@router.get("/products/import/previews/{session_id}/images/{sha256}")
def product_import_preview_image(
    request: Request, session_id: str, sha256: str
) -> FileResponse:
    try:
        session = request.app.state.services.product_folder_importer.get_preview(session_id)
        image = next(
            image
            for row in session.rows
            for image in row["images"]
            if image["sha256"] == sha256
        )
        path = request.app.state.services.store.resolve(
            Path("catalog-import-previews") / session_id / "images" /
            f"{sha256}{image['suffix']}"
        )
    except (ValueError, StopIteration) as error:
        raise HTTPException(404, "预览图片不存在") from error
    return FileResponse(path, media_type=str(image["mime_type"]))


@router.post("/products/import/folder-confirm", response_class=HTMLResponse)
async def confirm_product_folders(request: Request) -> HTMLResponse:
    form = await request.form()
    session_id = str(form.get("session_id", ""))
    try:
        preview = request.app.state.services.product_folder_importer.get_preview(session_id)
        edits = []
        for row in preview.rows:
            row_id = str(row["row_id"])
            edits.append(
                {
                    "row_id": row_id,
                    "name": form.get(f"name__{row_id}", ""),
                    "sku": form.get(f"sku__{row_id}", ""),
                    "dimension_profile": form.get(f"dimension_profile__{row_id}", "standard"),
                    "dimension_value_1": form.get(f"dimension_value_1__{row_id}", ""),
                    "dimension_value_2": form.get(f"dimension_value_2__{row_id}", ""),
                    "dimension_value_3": form.get(f"dimension_value_3__{row_id}", ""),
                    "dimension_unit": form.get(f"dimension_unit__{row_id}", ""),
                    "dimension_label_1": form.get(f"dimension_label_1__{row_id}", ""),
                    "dimension_label_2": form.get(f"dimension_label_2__{row_id}", ""),
                    "dimension_label_3": form.get(f"dimension_label_3__{row_id}", ""),
                    "dimension_notes": form.get(f"dimension_notes__{row_id}", ""),
                    "main_image_sha256": form.get(f"main_image_sha256__{row_id}", ""),
                    "removed": form.get(f"removed__{row_id}") == "1",
                }
            )
        result = request.app.state.services.product_folder_importer.confirm(
            session_id, edits
        )
        if form.get("analyze_after_import") == "1":
            for item in result.items:
                if item["status"] != "created":
                    continue
                try:
                    request.app.state.services.product_analysis_queue.enqueue(
                        str(item["product_id"])
                    )
                    item["analysis_queue_status"] = "queued"
                except ValueError as error:
                    item["analysis_queue_status"] = "failed"
                    item["message"] = f"产品已导入；AI 分析排队失败：{error}"
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return product_import_response(
        request, folder_preview=preview, folder_result=result
    )


@router.get("/products/import/template.xlsx")
def product_import_template() -> Response:
    return Response(
        build_catalog_template(),
        media_type=XLSX_MEDIA_TYPE,
        headers={"Content-Disposition": 'attachment; filename="product-catalog-template.xlsx"'},
    )


@router.get("/products/import/simple-template.xlsx")
def product_import_simple_template() -> Response:
    return Response(
        build_simple_catalog_template(),
        media_type=XLSX_MEDIA_TYPE,
        headers={
            "Content-Disposition": (
                'attachment; filename="product-catalog-simple-template.xlsx"'
            )
        },
    )


@router.post("/products/import", response_class=HTMLResponse)
async def import_products(
    request: Request,
    catalog_file: Annotated[UploadFile, File()],
    image_zip: Annotated[UploadFile | None, File()] = None,
) -> HTMLResponse:
    catalog_payload = await catalog_file.read()
    zip_payload = await image_zip.read() if image_zip and image_zip.filename else None
    try:
        report = request.app.state.services.catalog_importer.import_files(
            catalog_file.filename or "catalog.csv", catalog_payload, zip_payload
        )
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return templates.TemplateResponse(
        request,
        "product_import.html",
        {"report": report, "limits": request.app.state.services.settings},
    )


@router.get("/products/{product_id}/thumbnail")
def product_thumbnail(request: Request, product_id: str) -> FileResponse:
    services: Services = request.app.state.services
    try:
        images = services.products.image_paths(product_id)
    except ValueError as error:
        raise HTTPException(404, "产品不存在") from error
    if not images:
        raise HTTPException(404, "产品图片不存在")
    return FileResponse(
        images[0],
        headers={
            "Cache-Control": "no-store, max-age=0",
            "Pragma": "no-cache",
        },
    )


@router.post("/products")
async def create_product(
    request: Request,
    name: Annotated[str, Form()],
    sku: Annotated[str, Form()],
    family_name: Annotated[str, Form()],
    brand: Annotated[str, Form()] = "",
    model_number: Annotated[str, Form()] = "",
    color: Annotated[str, Form()] = "",
    dimension_profile: Annotated[str, Form()] = "standard",
    dimension_value_1: Annotated[str, Form()] = "",
    dimension_value_2: Annotated[str, Form()] = "",
    dimension_value_3: Annotated[str, Form()] = "",
    dimension_unit: Annotated[str, Form()] = "cm",
    dimension_label_1: Annotated[str, Form()] = "",
    dimension_label_2: Annotated[str, Form()] = "",
    dimension_label_3: Annotated[str, Form()] = "",
    dimension_notes: Annotated[str, Form()] = "",
    user_notes: Annotated[str, Form()] = "",
    images: Annotated[list[UploadFile], File()] = [],
) -> RedirectResponse:
    if not name.strip() or not sku.strip() or not family_name.strip() or not images:
        raise HTTPException(422, "产品名称、SKU、系列和图片必填")

    services: Services = request.app.state.services
    decoded: list[tuple[bytes, str, int, int, str]] = []
    for upload in images:
        payload = await upload.read()
        decoded.append(
            (payload, *decode_image(payload, services.settings.catalog_image_max_bytes))
        )
    try:
        selection = parse_dimension_selection(
            {
                "dimension_profile": dimension_profile,
                "dimension_value_1": dimension_value_1,
                "dimension_value_2": dimension_value_2,
                "dimension_value_3": dimension_value_3,
                "dimension_unit": dimension_unit,
                "dimension_label_1": dimension_label_1,
                "dimension_label_2": dimension_label_2,
                "dimension_label_3": dimension_label_3,
                "dimension_notes": dimension_notes,
            }
        )
        product_id, _ = services.products.upsert_catalog_product(
            CatalogRow(
                source_row=2,
                sku=sku.strip(),
                product_name=name.strip(),
                family_name=family_name.strip(),
                brand=brand.strip(),
                model_number=model_number.strip(),
                color=color.strip(),
                dimensions=selection.dimensions,
                dimension_profile=selection.profile,
                dimension_labels=list(selection.labels),
                dimension_notes=selection.notes,
                user_notes=user_notes,
            ),
            replace_aliases=False,
        )
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    image_offset = len(services.products.image_paths(product_id))
    for index, (payload, mime, width, height, suffix) in enumerate(decoded, image_offset):
        relative = Path("products") / product_id / f"{uuid4()}{suffix}"
        stored = services.store.atomic_write(relative, payload)
        services.products.add_image(
            product_id,
            relative,
            mime,
            width,
            height,
            stored.size_bytes,
            stored.sha256,
            index,
        )
    return RedirectResponse("/products", status_code=303)


@router.post("/products/{product_id}/dimensions")
def update_product_dimensions(
    request: Request,
    product_id: str,
    length: Annotated[float, Form()],
    width: Annotated[float, Form()],
    height: Annotated[float, Form()],
    unit: Annotated[str, Form()],
) -> RedirectResponse:
    try:
        dimensions = ProductDimensions(length=length, width=width, height=height, unit=unit)
        request.app.state.services.products.set_dimensions(product_id, dimensions)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return RedirectResponse(f"/products?workspace=1#product-{product_id}", status_code=303)


@router.post("/products/{product_id}/images/replace")
async def replace_product_images(
    request: Request,
    product_id: str,
    images: Annotated[list[UploadFile], File()] = [],
) -> RedirectResponse:
    if not images:
        raise HTTPException(422, "至少上传一张产品图片")
    services: Services = request.app.state.services
    prepared = []
    try:
        for upload in images:
            payload = await upload.read()
            mime, width, height, suffix = decode_image(
                payload, services.settings.catalog_image_max_bytes
            )
            relative = Path("products") / product_id / f"{uuid4()}{suffix}"
            stored = services.store.atomic_write(relative, payload)
            prepared.append((relative, mime, width, height, stored))
        obsolete = services.products.replace_images(product_id, prepared)
    except ValueError as error:
        for relative, *_ in prepared:
            services.store.resolve(relative).unlink(missing_ok=True)
        raise HTTPException(422, str(error)) from error
    for relative in obsolete:
        services.store.resolve(relative).unlink(missing_ok=True)
    return RedirectResponse(f"/products?workspace=1#product-{product_id}", status_code=303)


@router.post("/products/{product_id}/remove")
def remove_product(request: Request, product_id: str) -> RedirectResponse:
    services: Services = request.app.state.services
    try:
        result = services.products.remove(product_id)
    except ValueError as error:
        raise HTTPException(404, "产品不存在") from error
    for relative in result.obsolete_paths:
        services.store.resolve(relative).unlink(missing_ok=True)
    for relative in result.obsolete_directories:
        shutil.rmtree(services.store.resolve(relative), ignore_errors=True)
    try:
        services.product_index.delete(product_id)
    except (OSError, ValueError, TransientProviderError, UnexpectedResponse, ResponseHandlingException):
        pass
    return RedirectResponse(f"/products?workspace=1&result={result.mode}", status_code=303)


@router.post("/products/{product_id}/restore")
def restore_product(request: Request, product_id: str) -> RedirectResponse:
    try:
        request.app.state.services.products.restore(product_id)
    except ValueError as error:
        raise HTTPException(404, "归档产品不存在") from error
    return RedirectResponse("/products?workspace=1&archived=1", status_code=303)


@router.post("/products/{product_id}/analyze")
def analyze_product(request: Request, product_id: str) -> RedirectResponse:
    services: Services = request.app.state.services
    try:
        services.settings.assert_budget_profile()
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    try:
        services.product_service.analyze(product_id, services.products.image_paths(product_id))
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return RedirectResponse("/products", status_code=303)


@router.post("/products/{product_id}/confirm")
def confirm_product(
    request: Request,
    product_id: str,
    analysis_json: Annotated[str, Form()],
) -> RedirectResponse:
    services: Services = request.app.state.services
    try:
        analysis = parse_product_analysis_json(analysis_json)
        services.products.confirm(product_id, analysis)
    except ValueError as error:
        raise HTTPException(422, "产品分析 JSON 无效") from error
    try:
        services.product_index.upsert(product_id)
    except (
        OSError,
        ValueError,
        TransientProviderError,
        UnexpectedResponse,
        ResponseHandlingException,
    ):
        pass
    return RedirectResponse("/products", status_code=303)


@router.get("/runs/new", response_class=HTMLResponse)
def new_run_page(request: Request, product_id: str | None = None) -> HTMLResponse:
    services: Services = request.app.state.services
    return templates.TemplateResponse(
        request,
        "run_new.html",
        {
            "products": services.products.list_confirmed(),
            "selected_product_id": product_id,
            **cost_context(services.settings),
        },
    )


@router.post("/runs/new")
def create_run(
    request: Request,
    product_id: Annotated[str, Form()],
    creative_request: Annotated[str, Form()] = "",
) -> RedirectResponse:
    services: Services = request.app.state.services
    try:
        services.settings.assert_budget_profile()
        snapshot = services.products.snapshot(product_id)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    run_id = services.runs.create(
        product_id,
        snapshot,
        creative_request,
    )
    return RedirectResponse(f"/runs/{run_id}", status_code=303)


@router.post("/prompt-presets/{preset_id}/delete")
def delete_prompt_preset(
    request: Request,
    preset_id: str,
    return_to: Annotated[str, Form()] = "/runs/new",
) -> RedirectResponse:
    if return_to not in {"/runs/new", "/batches/quick/confirm"}:
        raise HTTPException(422, "返回地址无效")
    services: Services = request.app.state.services
    services.prompt_presets.delete(preset_id)
    return RedirectResponse(return_to, status_code=303)


@router.get("/runs", response_class=HTMLResponse)
def runs_page(request: Request) -> HTMLResponse:
    services: Services = request.app.state.services
    runs = services.runs.list_recent()
    for run in runs:
        run["created_at_display"] = format_beijing_time(run["created_at"])
        stages = services.runs.list_stages(str(run["id"]))
        succeeded = sum(stage["status"] == "succeeded" for stage in stages)
        run["progress"] = round(succeeded / len(STAGES) * 100)
        video = services.artifacts.latest(str(run["id"]), "final.mp4")
        run["downloadable"] = bool(
            run["status"] in {"completed", "completed_with_warnings"}
            and video
            and services.store.resolve(Path(str(video["relative_path"]))).is_file()
        )
    return templates.TemplateResponse(
        request,
        "runs.html",
        {
            "runs": runs,
            "stage_labels": STAGE_LABELS,
            "status_labels": STATUS_LABELS,
        },
    )


@router.post("/runs/download")
def download_run_archive(
    request: Request,
    run_ids: Annotated[list[str], Form()] = [],
) -> FileResponse:
    unique_ids = list(dict.fromkeys(run_ids))
    if not unique_ids:
        raise HTTPException(422, "请至少选择一个已完成任务")
    if len(unique_ids) > 100:
        raise HTTPException(422, "每次最多批量下载 100 个任务")

    services: Services = request.app.state.services
    selected: list[tuple[str, Path, str]] = []
    for run_id in unique_ids:
        try:
            run = services.runs.get(run_id)
        except ValueError:
            continue
        if run["status"] not in {"completed", "completed_with_warnings"}:
            continue
        artifact = services.artifacts.latest(run_id, "final.mp4")
        if artifact is None:
            continue
        video_path = services.store.resolve(Path(str(artifact["relative_path"])))
        if not video_path.is_file():
            continue
        try:
            snapshot = json.loads(str(run["product_snapshot_json"]))
        except (TypeError, json.JSONDecodeError):
            snapshot = {}
        label = str(snapshot.get("sku") or snapshot.get("name") or "product")
        safe_label = "".join(
            character if character.isalnum() or character in "-_" else "_"
            for character in label
        ).strip("_")[:60] or "product"
        selected.append((run_id, video_path, safe_label))
    if not selected:
        raise HTTPException(422, "所选任务中没有可下载的已完成成片")

    handle = tempfile.NamedTemporaryFile(prefix="ouzhi-history-", suffix=".zip", delete=False)
    archive_path = Path(handle.name)
    handle.close()
    try:
        with ZipFile(archive_path, "w") as archive:
            for index, (run_id, video_path, label) in enumerate(selected, 1):
                archive.write(video_path, f"{index:03d}_{label}_{run_id[:8]}.mp4")
    except Exception:
        archive_path.unlink(missing_ok=True)
        raise
    filename = f"欧智历史成片-{datetime.now(BEIJING_TZ):%Y%m%d-%H%M%S}.zip"
    return FileResponse(
        archive_path,
        media_type="application/zip",
        filename=filename,
        background=BackgroundTask(archive_path.unlink, missing_ok=True),
    )


@router.get("/runs/{run_id}", response_class=HTMLResponse)
def run_page(request: Request, run_id: str) -> HTMLResponse:
    services: Services = request.app.state.services
    try:
        run = services.runs.get(run_id)
    except ValueError as error:
        raise HTTPException(404, "任务不存在") from error
    run["created_at_display"] = format_beijing_time(run["created_at"])
    stages = services.runs.list_stages(run_id)
    succeeded = sum(stage["status"] == "succeeded" for stage in stages)
    progress = round(succeeded / len(STAGES) * 100)
    validation = services.artifacts.latest(run_id, "validation-report.json")
    validation_text = None
    if validation:
        validation_text = services.store.resolve(Path(str(validation["relative_path"]))).read_text(
            encoding="utf-8"
        )
    return templates.TemplateResponse(
        request,
        "run_detail.html",
        {
            "run": run,
            "stages": stages,
            "progress": progress,
            "validation": validation_text,
            "stage_labels": STAGE_LABELS,
            "stage_cost_labels": STAGE_COST_LABELS,
            "stage_costs": services.settings.stage_costs_cny,
            "status_labels": STATUS_LABELS,
            **cost_context(services.settings),
        },
    )


@router.get("/runs/{run_id}/video")
def run_video(request: Request, run_id: str) -> FileResponse:
    services: Services = request.app.state.services
    row = services.artifacts.latest(run_id, "final.mp4")
    if row is None:
        raise HTTPException(404, "视频尚未生成")
    return FileResponse(
        services.store.resolve(Path(str(row["relative_path"]))),
        media_type="video/mp4",
        filename=f"{run_id}.mp4",
    )


@router.get("/runs/{run_id}/video/download")
def download_run_video(request: Request, run_id: str) -> FileResponse:
    services: Services = request.app.state.services
    row = services.artifacts.latest(run_id, "final.mp4")
    if row is None:
        raise HTTPException(404, "视频尚未生成")
    path = services.store.resolve(Path(str(row["relative_path"])))
    if not path.is_file():
        raise HTTPException(404, "成片文件不存在")
    services.runs.clear_edit_later(run_id)
    return FileResponse(
        path,
        media_type="video/mp4",
        filename=f"{run_id}.mp4",
    )


@router.post("/runs/{run_id}/edit-later")
def mark_run_edit_later(request: Request, run_id: str) -> RedirectResponse:
    try:
        request.app.state.services.runs.mark_edit_later(run_id)
    except ValueError as error:
        if str(error) == "run not found":
            raise HTTPException(404, "任务不存在") from error
        raise HTTPException(409, "只能标记已生成成片的任务") from error
    return RedirectResponse(f"/runs/{run_id}", status_code=303)


@router.post("/runs/{run_id}/edit-later/clear")
def clear_run_edit_later(request: Request, run_id: str) -> RedirectResponse:
    try:
        request.app.state.services.runs.clear_edit_later(run_id)
    except ValueError as error:
        raise HTTPException(404, "任务不存在") from error
    return RedirectResponse(f"/runs/{run_id}", status_code=303)


@router.post("/runs/{run_id}/retry")
def retry_run(request: Request, run_id: str) -> RedirectResponse:
    try:
        request.app.state.services.runs.manual_retry(run_id)
    except ValueError as error:
        raise HTTPException(409, "该任务不能安全重试") from error
    return RedirectResponse(f"/runs/{run_id}", status_code=303)


@router.post("/runs/{run_id}/cancel")
def cancel_run(request: Request, run_id: str) -> RedirectResponse:
    try:
        request.app.state.services.runs.cancel(run_id)
    except ValueError as error:
        raise HTTPException(409, "该任务不能停止") from error
    return RedirectResponse(f"/runs/{run_id}", status_code=303)


def create_app(services: Services) -> FastAPI:
    app = FastAPI(title="AI Video Director")
    app.state.services = services
    app.include_router(router)
    app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
    return app
