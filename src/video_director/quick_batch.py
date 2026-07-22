from dataclasses import dataclass
from datetime import datetime
import hashlib
import json
from math import isfinite
import sqlite3
from types import MappingProxyType
from typing import Mapping

from video_director.batch_repos import BatchRepository
from video_director.batches import NormalizedBrief
from video_director.config import Settings
from video_director.db import Database
from video_director.repos import ProductRepository, RunRepository


@dataclass(frozen=True, slots=True)
class QuickBatchProduct:
    id: str
    sku: str
    name: str
    dimension_label: str
    thumbnail_url: str


@dataclass(frozen=True, slots=True)
class QuickBatchPreview:
    products: tuple[QuickBatchProduct, ...]
    selected_count: int
    product_count: int
    video_count: int
    variant_counts: Mapping[str, int]
    estimated_cost_per_item: float
    estimated_total_cost: float
    concurrency_limit: int

    @property
    def resolved_variant_counts(self) -> Mapping[str, int]:
        return self.variant_counts


@dataclass(frozen=True, slots=True)
class QuickBatchIssue:
    product_id: str
    product_name: str
    reason: str


class QuickBatchValidationError(ValueError):
    def __init__(self, issues: list[QuickBatchIssue]) -> None:
        self.issues = tuple(issues)
        super().__init__(
            "；".join(
                f"{item.product_name or item.product_id}：{item.reason}" for item in issues
            )
        )


class QuickBatchStartKeyError(ValueError):
    """A start credential that cannot safely identify this request."""


class QuickBatchService:
    def __init__(
        self,
        db: Database,
        settings: Settings,
        products: ProductRepository | None = None,
        runs: RunRepository | None = None,
    ) -> None:
        self.db = db
        self.settings = settings
        self.products = products or ProductRepository(db)
        self.runs = runs or RunRepository(db)
        self.batches = BatchRepository(db)

    def preview(
        self,
        product_ids: list[str],
        *,
        default_variant_count: int = 1,
        per_product_variant_counts: dict[str, int] | None = None,
    ) -> QuickBatchPreview:
        self.settings.assert_budget_profile()
        unique_ids = list(dict.fromkeys(product_ids))
        if not unique_ids:
            raise ValueError("请至少选择一个可生成产品")
        if len(unique_ids) > self.settings.batch_max_items:
            raise ValueError(f"一次最多选择 {self.settings.batch_max_items} 个产品，不能超过 {self.settings.batch_max_items}")
        if self.settings.default_batch_concurrency > self.settings.global_batch_concurrency:
            raise ValueError("默认并发不能超过全局并发")
        resolved_counts = self._resolve_variant_counts(
            unique_ids,
            default_variant_count,
            per_product_variant_counts or {},
        )
        video_count = sum(resolved_counts.values())
        self._assert_video_limit(video_count)
        with self.db.connect() as connection:
            products = self._validated_products(connection, unique_ids)
        per_item = self.settings.estimated_run_cost_cny
        return QuickBatchPreview(
            products=tuple(products),
            selected_count=len(products),
            product_count=len(products),
            video_count=video_count,
            variant_counts=MappingProxyType(dict(resolved_counts)),
            estimated_cost_per_item=per_item,
            estimated_total_cost=round(video_count * per_item, 2),
            concurrency_limit=self.settings.default_batch_concurrency,
        )

    def start(
        self,
        product_ids: list[str],
        global_creative_request: str,
        per_product_creative_requests: dict[str, str],
        budget_limit: float,
        concurrency_limit: int,
        *,
        default_variant_count: int = 1,
        per_product_variant_counts: dict[str, int] | None = None,
        global_character_prompt: str = "",
        global_fixed_scene_prompt: str = "",
        per_product_character_prompts: dict[str, str] | None = None,
        per_product_fixed_scene_prompts: dict[str, str] | None = None,
        start_key: str,
    ) -> str:
        unique_ids = list(dict.fromkeys(product_ids))
        if not unique_ids:
            raise ValueError("请至少选择一个可生成产品")
        normalized_start_key = start_key.strip()
        if not normalized_start_key or len(normalized_start_key) > 128:
            raise QuickBatchStartKeyError("快速批次启动凭证无效")
        if not isfinite(budget_limit):
            raise ValueError("预算上限低于当前预估")
        if type(concurrency_limit) is not int:
            raise ValueError("并发必须是整数")
        variant_count_overrides = per_product_variant_counts or {}
        character_overrides = per_product_character_prompts or {}
        scene_overrides = per_product_fixed_scene_prompts or {}
        resolved_counts = self._resolve_variant_counts(
            unique_ids,
            default_variant_count,
            variant_count_overrides,
        )
        request_sha256 = self._request_sha256(
            unique_ids,
            global_creative_request,
            per_product_creative_requests,
            budget_limit,
            concurrency_limit,
            default_variant_count,
            variant_count_overrides,
            global_character_prompt,
            global_fixed_scene_prompt,
            character_overrides,
            scene_overrides,
        )
        with self.db.transaction() as connection:
            existing = connection.execute(
                """SELECT id,quick_request_sha256 FROM batches
                   WHERE quick_start_key=?""",
                (normalized_start_key,),
            ).fetchone()
            if existing is not None:
                if existing["quick_request_sha256"] != request_sha256:
                    raise QuickBatchStartKeyError(
                        "快速批次启动凭证已用于不同请求"
                    )
                return str(existing["id"])
            if len(unique_ids) > self.settings.batch_max_items:
                raise ValueError(
                    f"一次最多选择 {self.settings.batch_max_items} 个产品，"
                    f"不能超过 {self.settings.batch_max_items}"
                )
            if not 1 <= concurrency_limit <= self.settings.global_batch_concurrency:
                raise ValueError(
                    f"并发必须为 1 到 {self.settings.global_batch_concurrency} 之间的整数"
                )
            self.settings.assert_budget_profile()
            video_count = sum(resolved_counts.values())
            self._assert_video_limit(video_count)
            products = self._validated_products(connection, unique_ids)
            estimated_cost_per_item = self.settings.estimated_run_cost_cny
            estimated_total_cost = round(
                video_count * estimated_cost_per_item,
                2,
            )
            if budget_limit < estimated_total_cost:
                raise ValueError("预算上限低于当前预估")
            source_name = (
                f"产品库快速批次 · {datetime.now().astimezone():%Y-%m-%d %H:%M}"
            )
            batch_id = self.batches.create_quick_in_transaction(
                connection,
                source_name,
                estimated_cost_per_item,
                estimated_total_cost,
                budget_limit,
                concurrency_limit,
                normalized_start_key,
                request_sha256,
            )
            global_request = global_creative_request.strip()
            global_character = global_character_prompt.strip()
            global_scene = global_fixed_scene_prompt.strip()
            for product in products:
                base_request = (
                    per_product_creative_requests.get(product.id, "").strip()
                    or global_request
                )
                character = (
                    character_overrides.get(product.id, "").strip()
                    or global_character
                )
                scene = scene_overrides.get(product.id, "").strip() or global_scene
                count = resolved_counts[product.id]
                for variant_index in range(1, count + 1):
                    request = (
                        base_request
                        if count == 1
                        else self._variant_creative_request(
                            base_request,
                            variant_index,
                            count,
                            fixed_scene=bool(scene),
                        )
                    )
                    item_id = self.batches.add_quick_item_in_transaction(
                        connection,
                        batch_id,
                        product.id,
                        NormalizedBrief(
                            source_locator=(
                                f"{product.sku or product.name} · "
                                f"变体 {variant_index}/{count}"
                            ),
                            source_excerpt=product.name,
                            raw_fields={
                                "product_id": product.id,
                                "variant_index": variant_index,
                                "variant_count": count,
                            },
                            sku=product.sku,
                            product_name=product.name,
                            specifications={
                                "variant_index": str(variant_index),
                                "variant_count": str(count),
                            },
                            creative_request=request,
                            character_prompt=character,
                            fixed_scene_prompt=scene,
                        ),
                    )
                    snapshot = self.products.snapshot_in_transaction(
                        connection,
                        product.id,
                    )
                    run_id = self.runs.create_in_transaction(
                        connection,
                        product.id,
                        snapshot,
                        request,
                        character_prompt=character,
                        fixed_scene_prompt=scene,
                        initial_status="waiting",
                    )
                    self.batches.bind_quick_run_in_transaction(
                        connection,
                        item_id,
                        run_id,
                    )
        return batch_id

    @staticmethod
    def _request_sha256(
        product_ids: list[str],
        global_creative_request: str,
        per_product_creative_requests: dict[str, str],
        budget_limit: float,
        concurrency_limit: int,
        default_variant_count: int,
        per_product_variant_counts: dict[str, int],
        global_character_prompt: str,
        global_fixed_scene_prompt: str,
        per_product_character_prompts: dict[str, str],
        per_product_fixed_scene_prompts: dict[str, str],
    ) -> str:
        selected_ids = set(product_ids)
        canonical = {
            "budget_limit": budget_limit,
            "concurrency_limit": concurrency_limit,
            "default_variant_count": default_variant_count,
            "global_creative_request": global_creative_request.strip(),
            "global_character_prompt": global_character_prompt.strip(),
            "global_fixed_scene_prompt": global_fixed_scene_prompt.strip(),
            "per_product_creative_requests": [
                {
                    "creative_request": per_product_creative_requests.get(
                        product_id, ""
                    ).strip(),
                    "product_id": product_id,
                }
                for product_id in product_ids
            ],
            "per_product_variant_counts": [
                {
                    "product_id": product_id,
                    "variant_count": per_product_variant_counts[product_id],
                }
                for product_id in sorted(per_product_variant_counts)
                if product_id in selected_ids
            ],
            "per_product_character_prompts": [
                {
                    "character_prompt": per_product_character_prompts.get(
                        product_id, ""
                    ).strip(),
                    "product_id": product_id,
                }
                for product_id in sorted(product_ids)
            ],
            "per_product_fixed_scene_prompts": [
                {
                    "fixed_scene_prompt": per_product_fixed_scene_prompts.get(
                        product_id, ""
                    ).strip(),
                    "product_id": product_id,
                }
                for product_id in sorted(product_ids)
            ],
            "product_ids": product_ids,
        }
        encoded = json.dumps(
            canonical,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    @staticmethod
    def _resolve_variant_counts(
        product_ids: list[str],
        default_variant_count: int,
        per_product_variant_counts: dict[str, int],
    ) -> dict[str, int]:
        QuickBatchService._assert_variant_count(
            default_variant_count,
            label="每个产品生成数量",
        )
        resolved: dict[str, int] = {}
        for product_id in product_ids:
            if product_id in per_product_variant_counts:
                count = per_product_variant_counts[product_id]
                QuickBatchService._assert_variant_count(
                    count,
                    label="单个产品生成数量",
                )
            else:
                count = default_variant_count
            resolved[product_id] = count
        return resolved

    @staticmethod
    def _assert_variant_count(count: int, *, label: str) -> None:
        if type(count) is not int:
            raise ValueError(f"{label}必须是整数")
        if not 1 <= count <= 10:
            raise ValueError(f"{label}必须为 1 到 10 之间的整数")

    def _assert_video_limit(self, video_count: int) -> None:
        if video_count > self.settings.batch_max_items:
            raise ValueError(
                f"视频任务总数一次不能超过 {self.settings.batch_max_items} 条"
            )

    @staticmethod
    def _variant_creative_request(
        base_request: str,
        variant_index: int,
        variant_count: int,
        *,
        fixed_scene: bool,
    ) -> str:
        directive = (
            f"系统变体要求：当前为同产品变体 {variant_index}/{variant_count}；"
            "与其他变体使用不同的前三秒钩子、动作、机位和镜头组织。"
        )
        if fixed_scene:
            directive += (
                "固定场景时保持主要环境不变，"
                "仅变化场景内子区域、构图、动作和机位。"
            )
        else:
            directive += "未固定场景，可变化使用场景。"
        normalized_base = base_request.strip()
        return f"{normalized_base}\n{directive}" if normalized_base else directive

    def _validated_products(
        self, connection: sqlite3.Connection, product_ids: list[str]
    ) -> list[QuickBatchProduct]:
        placeholders = ",".join("?" for _ in product_ids)
        rows = connection.execute(
            f"""SELECT p.id,p.name,p.sku,p.dimension_length,p.dimension_width,
               p.dimension_height,p.dimension_unit,p.archived_at,p.analysis_status,
               p.confirmed_at,COUNT(pi.id) AS image_count
               FROM products p
               LEFT JOIN product_images pi ON pi.product_id=p.id
               WHERE p.id IN ({placeholders})
               GROUP BY p.id""",
            product_ids,
        ).fetchall()
        by_id = {str(row["id"]): row for row in rows}
        issues: list[QuickBatchIssue] = []
        products: list[QuickBatchProduct] = []
        for product_id in product_ids:
            row = by_id.get(product_id)
            if row is None:
                issues.append(QuickBatchIssue(product_id, "", "产品不存在"))
                continue
            reasons = self.ineligibility_reasons(row)
            if reasons:
                issues.append(
                    QuickBatchIssue(str(row["id"]), str(row["name"]), "；".join(reasons))
                )
                continue
            products.append(
                QuickBatchProduct(
                    id=str(row["id"]),
                    sku=str(row["sku"] or ""),
                    name=str(row["name"]),
                    dimension_label=(
                        f"{row['dimension_length']:g} × {row['dimension_width']:g} × "
                        f"{row['dimension_height']:g} {row['dimension_unit']}"
                    ),
                    thumbnail_url=f"/products/{row['id']}/thumbnail",
                )
            )
        if issues:
            raise QuickBatchValidationError(issues)
        return products

    @staticmethod
    def ineligibility_reasons(
        row: sqlite3.Row | dict[str, object],
    ) -> list[str]:
        reasons: list[str] = []
        if row["archived_at"] is not None:
            reasons.append("已归档")
        if row["analysis_status"] == "draft":
            reasons.append("待 AI 分析")
        elif row["analysis_status"] != "confirmed" or row["confirmed_at"] is None:
            reasons.append("待人工确认")
        if not QuickBatchService._has_valid_dimensions(row):
            reasons.append("待补尺寸")
        if int(row["image_count"] or 0) < 1:
            reasons.append("缺少图片")
        return reasons

    @staticmethod
    def _has_valid_dimensions(row: sqlite3.Row | dict[str, object]) -> bool:
        try:
            values = (
                float(row["dimension_length"]),
                float(row["dimension_width"]),
                float(row["dimension_height"]),
            )
        except (TypeError, ValueError):
            return False
        return (
            all(isfinite(value) and value > 0 for value in values)
            and row["dimension_unit"] in {"mm", "cm"}
        )
