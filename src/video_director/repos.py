import json
import hashlib
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

from video_director.catalog import CatalogRow, ProductDimensions, normalize_identifier
from video_director.db import Database
from video_director.dimension_profiles import DimensionSelection, selection_from_stored
from video_director.models import ProductAnalysis
from video_director.product_review import ProductReview
from video_director.storage import StoredFile

STAGES = (
    "prepare_input",
    "generate_creative_plan",
    "compile_board_prompt",
    "generate_board",
    "generate_storyboard",
    "compile_seedance_prompt",
    "submit_seedance",
    "poll_seedance",
    "download_video",
    "validate_media",
)


@dataclass(frozen=True)
class ProductRemoval:
    mode: Literal["deleted", "archived"]
    obsolete_paths: tuple[Path, ...] = ()
    obsolete_directories: tuple[Path, ...] = ()


def now() -> str:
    return datetime.now(UTC).isoformat()


class ProductRepository:
    def __init__(self, db: Database, data_dir: Path | None = None) -> None:
        self.db = db
        self.data_dir = data_dir

    def create(
        self,
        name: str,
        user_notes: str,
        *,
        sku: str | None = None,
        family_name: str | None = None,
        brand: str = "",
        model_number: str = "",
        color: str = "",
        variant_attributes: dict[str, str] | None = None,
        family_selling_points: list[str] | None = None,
        family_forbidden_claims: list[str] | None = None,
    ) -> str:
        if sku is not None:
            product_id, _ = self.upsert_catalog_product(
                CatalogRow(
                    source_row=2,
                    sku=sku,
                    product_name=name,
                    family_name=family_name or name,
                    brand=brand,
                    model_number=model_number,
                    color=color,
                    variant_attributes=variant_attributes or {},
                    family_selling_points=family_selling_points or [],
                    family_forbidden_claims=family_forbidden_claims or [],
                    user_notes=user_notes,
                ),
                update_existing=False,
            )
            return product_id
        product_id = str(uuid.uuid4())
        timestamp = now()
        with self.db.transaction() as connection:
            family_id = self._upsert_family(connection, family_name or name, "", [], [], timestamp)
            connection.execute(
                "INSERT INTO products(id,family_id,name,user_notes,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                (product_id, family_id, name.strip(), user_notes.strip(), timestamp, timestamp),
            )
        return product_id

    def _upsert_family(
        self,
        connection: sqlite3.Connection,
        name: str,
        brand: str,
        selling_points: list[str],
        forbidden_claims: list[str],
        timestamp: str,
    ) -> str:
        name_normalized = " ".join(name.strip().upper().split())
        brand_normalized = " ".join(brand.strip().upper().split())
        existing = connection.execute(
            "SELECT id,name,brand,shared_selling_points_json,shared_forbidden_claims_json FROM product_families WHERE name_normalized=? AND brand_normalized=?",
            (name_normalized, brand_normalized),
        ).fetchone()
        selling_json = json.dumps(selling_points, ensure_ascii=False, sort_keys=True)
        forbidden_json = json.dumps(forbidden_claims, ensure_ascii=False, sort_keys=True)
        if existing is not None:
            family_id = str(existing["id"])
            if not selling_points:
                selling_json = str(existing["shared_selling_points_json"])
            if not forbidden_claims:
                forbidden_json = str(existing["shared_forbidden_claims_json"])
            changed = any(
                (
                    existing["name"] != name,
                    existing["brand"] != brand,
                    existing["shared_selling_points_json"] != selling_json,
                    existing["shared_forbidden_claims_json"] != forbidden_json,
                )
            )
            connection.execute(
                "UPDATE product_families SET name=?,brand=?,shared_selling_points_json=?,shared_forbidden_claims_json=?,updated_at=? WHERE id=?",
                (name, brand, selling_json, forbidden_json, timestamp, family_id),
            )
            if changed:
                connection.execute(
                    """UPDATE products SET analysis_status=CASE
                       WHEN analysis_json IS NOT NULL THEN 'analyzed' ELSE 'draft' END,
                       confirmed_at=NULL,index_status='pending',updated_at=? WHERE family_id=?""",
                    (timestamp, family_id),
                )
            return family_id
        family_id = str(uuid.uuid4())
        connection.execute(
            "INSERT INTO product_families(id,name,name_normalized,brand,brand_normalized,shared_selling_points_json,shared_forbidden_claims_json,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (
                family_id,
                name,
                name_normalized,
                brand,
                brand_normalized,
                selling_json,
                forbidden_json,
                timestamp,
                timestamp,
            ),
        )
        return family_id

    def _replace_aliases(
        self, connection: sqlite3.Connection, product_id: str, aliases: list[str]
    ) -> None:
        normalized = list(
            dict.fromkeys(
                (alias.strip(), normalize_identifier(alias)) for alias in aliases if alias.strip()
            )
        )
        for alias, key in normalized:
            sku_owner = connection.execute(
                "SELECT id FROM products WHERE sku_normalized=?", (key,)
            ).fetchone()
            if sku_owner is not None and sku_owner["id"] != product_id:
                raise ValueError(f"identifier already belongs to another product: {alias}")
            owner = connection.execute(
                "SELECT product_id FROM product_aliases WHERE alias_normalized=?", (key,)
            ).fetchone()
            if owner is not None and owner["product_id"] != product_id:
                raise ValueError(f"alias already belongs to another product: {alias}")
        connection.execute("DELETE FROM product_aliases WHERE product_id=?", (product_id,))
        for alias, key in normalized:
            connection.execute(
                "INSERT INTO product_aliases(id,product_id,alias,alias_normalized,created_at) VALUES(?,?,?,?,?)",
                (str(uuid.uuid4()), product_id, alias, key, now()),
            )
        connection.execute("UPDATE products SET index_status='pending' WHERE id=?", (product_id,))

    def upsert_catalog_product(
        self,
        row: CatalogRow,
        *,
        update_existing: bool = True,
        replace_aliases: bool = True,
    ) -> tuple[str, bool]:
        key = normalize_identifier(row.sku)
        timestamp = now()
        with self.db.transaction() as connection:
            existing = connection.execute(
                """SELECT id,family_id,name,user_notes,model_number,color,
                   variant_attributes_json FROM products WHERE sku_normalized=?""",
                (key,),
            ).fetchone()
            alias_owner = connection.execute(
                "SELECT product_id FROM product_aliases WHERE alias_normalized=?", (key,)
            ).fetchone()
            if alias_owner is not None and (
                existing is None or alias_owner["product_id"] != existing["id"]
            ):
                raise ValueError(f"identifier already belongs to another product: {row.sku}")
            if existing is not None and not update_existing:
                raise ValueError(f"SKU already exists: {row.sku}")
            family_id = self._upsert_family(
                connection,
                row.family_name,
                row.brand,
                row.family_selling_points,
                row.family_forbidden_claims,
                timestamp,
            )
            attributes = json.dumps(row.variant_attributes, ensure_ascii=False, sort_keys=True)
            if existing is None:
                product_id = str(uuid.uuid4())
                connection.execute(
                    "INSERT INTO products(id,family_id,name,sku,sku_normalized,model_number,color,variant_attributes_json,user_notes,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        product_id,
                        family_id,
                        row.product_name,
                        row.sku,
                        key,
                        row.model_number,
                        row.color,
                        attributes,
                        row.user_notes,
                        timestamp,
                        timestamp,
                    ),
                )
                created = True
            else:
                product_id = str(existing["id"])
                identity_changed = any(
                    (
                        existing["family_id"] != family_id,
                        existing["name"] != row.product_name,
                        existing["user_notes"] != row.user_notes,
                        existing["model_number"] != row.model_number,
                        existing["color"] != row.color,
                        existing["variant_attributes_json"] != attributes,
                    )
                )
                connection.execute(
                    """UPDATE products SET family_id=?,name=?,sku=?,model_number=?,color=?,
                       variant_attributes_json=?,user_notes=?,
                       analysis_status=CASE
                           WHEN ? AND analysis_json IS NOT NULL THEN 'analyzed'
                           WHEN ? THEN 'draft' ELSE analysis_status END,
                       confirmed_at=CASE WHEN ? THEN NULL ELSE confirmed_at END,
                       index_status=CASE WHEN ? THEN 'pending' ELSE index_status END,
                       updated_at=? WHERE id=?""",
                    (
                        family_id,
                        row.product_name,
                        row.sku,
                        row.model_number,
                        row.color,
                        attributes,
                        row.user_notes,
                        identity_changed,
                        identity_changed,
                        identity_changed,
                        identity_changed,
                        timestamp,
                        product_id,
                    ),
                )
                created = False
            if replace_aliases:
                self._replace_aliases(connection, product_id, row.aliases)
            if row.dimensions is not None:
                connection.execute(
                    """UPDATE products SET dimension_length=?,dimension_width=?,
                       dimension_height=?,dimension_unit=?,dimension_profile=?,
                       dimension_labels_json=?,dimension_notes=?,analysis_json=NULL,
                       analysis_status='draft',confirmed_at=NULL,index_status='pending',
                       updated_at=? WHERE id=?""",
                    (
                        row.dimensions.length,
                        row.dimensions.width,
                        row.dimensions.height,
                        row.dimensions.unit,
                        row.dimension_profile,
                        json.dumps(row.dimension_labels, ensure_ascii=False),
                        row.dimension_notes,
                        timestamp,
                        product_id,
                    ),
                )
            return product_id, created

    def replace_aliases(self, product_id: str, aliases: list[str]) -> None:
        with self.db.transaction() as connection:
            if (
                connection.execute("SELECT 1 FROM products WHERE id=?", (product_id,)).fetchone()
                is None
            ):
                raise ValueError("product not found")
            self._replace_aliases(connection, product_id, aliases)

    def find_by_identifier(self, value: str) -> dict[str, object] | None:
        key = normalize_identifier(value)
        with self.db.connect() as connection:
            row = connection.execute(
                "SELECT * FROM products WHERE sku_normalized=? AND archived_at IS NULL", (key,)
            ).fetchone()
            if row is None:
                row = connection.execute(
                    "SELECT p.* FROM product_aliases a JOIN products p ON p.id=a.product_id WHERE a.alias_normalized=? AND p.archived_at IS NULL",
                    (key,),
                ).fetchone()
        return dict(row) if row is not None else None

    def index_records(self) -> list[dict[str, object]]:
        with self.db.connect() as connection:
            products = connection.execute(
                """SELECT p.*,f.name AS family_name,f.brand AS family_brand,
                   f.shared_selling_points_json,f.shared_forbidden_claims_json
                   FROM products p JOIN product_families f ON f.id=p.family_id
                   WHERE p.analysis_status='confirmed' AND p.sku_normalized IS NOT NULL
                     AND p.archived_at IS NULL
                   ORDER BY p.id"""
            ).fetchall()
            result: list[dict[str, object]] = []
            for product in products:
                record = dict(product)
                aliases = connection.execute(
                    "SELECT alias FROM product_aliases WHERE product_id=? ORDER BY alias_normalized",
                    (product["id"],),
                ).fetchall()
                record["aliases"] = [str(alias["alias"]) for alias in aliases]
                result.append(record)
        return result

    def index_record(self, product_id: str) -> dict[str, object] | None:
        return next(
            (record for record in self.index_records() if record["id"] == product_id),
            None,
        )

    def mark_index_status(self, product_id: str, status: str) -> None:
        if status not in {"pending", "current"}:
            raise ValueError("invalid product index status")
        with self.db.transaction() as connection:
            changed = connection.execute(
                "UPDATE products SET index_status=?,updated_at=? WHERE id=?",
                (status, now(), product_id),
            ).rowcount
        if changed != 1:
            raise ValueError("product not found")

    def add_image(
        self,
        product_id: str,
        relative_path: Path,
        mime_type: str,
        width: int,
        height: int,
        size_bytes: int,
        sha256: str,
        sort_order: int,
    ) -> str:
        with self.db.transaction() as connection:
            existing = connection.execute(
                "SELECT id FROM product_images WHERE product_id=? AND sha256=?",
                (product_id, sha256),
            ).fetchone()
            if existing is not None:
                return str(existing["id"])
            image_id = str(uuid.uuid4())
            connection.execute(
                """INSERT INTO product_images(
                   id,product_id,relative_path,sort_order,mime_type,width,height,
                   size_bytes,sha256,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (
                    image_id,
                    product_id,
                    str(relative_path),
                    sort_order,
                    mime_type,
                    width,
                    height,
                    size_bytes,
                    sha256,
                    now(),
                ),
            )
        return image_id

    def replace_images(
        self,
        product_id: str,
        images: list[tuple[Path, str, int, int, StoredFile]],
    ) -> list[Path]:
        if not images:
            raise ValueError("至少上传一张产品图片")
        with self.db.transaction() as connection:
            if connection.execute("SELECT 1 FROM products WHERE id=?", (product_id,)).fetchone() is None:
                raise ValueError("product not found")
            old_rows = connection.execute(
                "SELECT relative_path FROM product_images WHERE product_id=?", (product_id,)
            ).fetchall()
            connection.execute("DELETE FROM product_images WHERE product_id=?", (product_id,))
            for order, (relative, mime, width, height, stored) in enumerate(images):
                connection.execute(
                    """INSERT INTO product_images(id,product_id,relative_path,sort_order,
                       mime_type,width,height,size_bytes,sha256,created_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?)""",
                    (str(uuid.uuid4()), product_id, str(relative), order, mime, width, height,
                     stored.size_bytes, stored.sha256, now()),
                )
            connection.execute(
                """UPDATE products SET analysis_json=NULL,analysis_status='draft',
                   confirmed_at=NULL,index_status='pending',updated_at=? WHERE id=?""",
                (now(), product_id),
            )
        return [Path(str(row["relative_path"])) for row in old_rows]

    def list_all(self) -> list[dict[str, object]]:
        with self.db.connect() as connection:
            rows = connection.execute(
                """SELECT p.*,f.name AS family_name,f.brand AS family_brand,
                   COUNT(i.id) AS image_count FROM products p
                   LEFT JOIN product_families f ON f.id=p.family_id
                   LEFT JOIN product_images i ON i.product_id=p.id
                   WHERE p.archived_at IS NULL
                   GROUP BY p.id ORDER BY p.updated_at DESC"""
            ).fetchall()
        return [dict(row) for row in rows]

    def list_confirmed(self) -> list[dict[str, object]]:
        with self.db.connect() as connection:
            rows = connection.execute(
                """SELECT * FROM products WHERE analysis_status='confirmed'
                   AND archived_at IS NULL
                   ORDER BY updated_at DESC"""
            ).fetchall()
        return [dict(row) for row in rows]

    def list_archived(self) -> list[dict[str, object]]:
        with self.db.connect() as connection:
            rows = connection.execute(
                """SELECT p.*,f.name AS family_name,f.brand AS family_brand,
                   COUNT(i.id) AS image_count FROM products p
                   LEFT JOIN product_families f ON f.id=p.family_id
                   LEFT JOIN product_images i ON i.product_id=p.id
                   WHERE p.archived_at IS NOT NULL
                   GROUP BY p.id ORDER BY p.archived_at DESC"""
            ).fetchall()
        return [dict(row) for row in rows]

    def remove(self, product_id: str) -> ProductRemoval:
        with self.db.transaction() as connection:
            product = connection.execute(
                "SELECT family_id FROM products WHERE id=?", (product_id,)
            ).fetchone()
            if product is None:
                raise ValueError("product not found")
            image_paths = tuple(
                Path(str(row["relative_path"]))
                for row in connection.execute(
                    "SELECT relative_path FROM product_images WHERE product_id=?", (product_id,)
                ).fetchall()
            )
            run_ids = tuple(
                str(row["id"])
                for row in connection.execute(
                    "SELECT id FROM runs WHERE product_id=?", (product_id,)
                ).fetchall()
            )
            artifact_paths: tuple[Path, ...] = ()
            batch_ids = {
                str(row["batch_id"])
                for row in connection.execute(
                    "SELECT DISTINCT batch_id FROM batch_items WHERE product_id=?",
                    (product_id,),
                ).fetchall()
            }
            if run_ids:
                placeholders = ",".join("?" for _ in run_ids)
                artifact_paths = tuple(
                    Path(str(row["relative_path"]))
                    for row in connection.execute(
                        f"SELECT relative_path FROM artifacts WHERE run_id IN ({placeholders})",
                        run_ids,
                    ).fetchall()
                )
                batch_ids.update(
                    str(row["batch_id"])
                    for row in connection.execute(
                        f"SELECT DISTINCT batch_id FROM batch_items WHERE run_id IN ({placeholders})",
                        run_ids,
                    ).fetchall()
                )
                connection.execute(
                    f"DELETE FROM batch_items WHERE run_id IN ({placeholders})", run_ids
                )
                connection.execute(
                    f"DELETE FROM api_attempts WHERE run_id IN ({placeholders})", run_ids
                )
                connection.execute(
                    f"DELETE FROM artifacts WHERE run_id IN ({placeholders})", run_ids
                )
                connection.execute(
                    f"DELETE FROM stages WHERE run_id IN ({placeholders})", run_ids
                )
                connection.execute(f"DELETE FROM runs WHERE id IN ({placeholders})", run_ids)
            connection.execute("DELETE FROM batch_items WHERE product_id=?", (product_id,))
            for batch_id in batch_ids:
                remaining = connection.execute(
                    "SELECT COUNT(*) AS total FROM batch_items WHERE batch_id=?", (batch_id,)
                ).fetchone()
                if int(remaining["total"] or 0) == 0:
                    connection.execute("DELETE FROM batches WHERE id=?", (batch_id,))
                    continue
                counts = connection.execute(
                    """SELECT COUNT(*) AS total,
                       SUM(match_status='matched_auto') AS automatic,
                       SUM(match_status IN ('review_required','ready')) AS review_count,
                       SUM(match_status='unmatched') AS unmatched,
                       SUM(match_status='invalid') AS invalid
                       FROM batch_items WHERE batch_id=?""",
                    (batch_id,),
                ).fetchone()
                review_count = int(counts["review_count"] or 0)
                unmatched = int(counts["unmatched"] or 0)
                invalid = int(counts["invalid"] or 0)
                status = "review_required" if review_count or unmatched or invalid else "ready"
                connection.execute(
                    """UPDATE batches SET status=?,total_items=?,matched_auto_count=?,
                       review_required_count=?,unmatched_count=?,invalid_count=?,updated_at=?
                       WHERE id=?""",
                    (
                        status,
                        int(counts["total"] or 0),
                        int(counts["automatic"] or 0),
                        review_count,
                        unmatched,
                        invalid,
                        now(),
                        batch_id,
                    ),
                )
            connection.execute(
                "DELETE FROM product_analysis_jobs WHERE product_id=?", (product_id,)
            )
            connection.execute("DELETE FROM product_aliases WHERE product_id=?", (product_id,))
            connection.execute("DELETE FROM product_images WHERE product_id=?", (product_id,))
            connection.execute("DELETE FROM products WHERE id=?", (product_id,))
            connection.execute(
                "DELETE FROM product_families WHERE id=? AND NOT EXISTS "
                "(SELECT 1 FROM products WHERE family_id=?)",
                (product["family_id"], product["family_id"]),
            )
        directories = (Path("products") / product_id,) + tuple(
            Path("runs") / run_id for run_id in run_ids
        )
        return ProductRemoval("deleted", image_paths + artifact_paths, directories)

    def restore(self, product_id: str) -> None:
        with self.db.transaction() as connection:
            changed = connection.execute(
                "UPDATE products SET archived_at=NULL,index_status='pending',updated_at=? "
                "WHERE id=? AND archived_at IS NOT NULL",
                (now(), product_id),
            ).rowcount
        if changed != 1:
            raise ValueError("archived product not found")

    def get(self, product_id: str) -> dict[str, object]:
        with self.db.connect() as connection:
            row = connection.execute("SELECT * FROM products WHERE id=?", (product_id,)).fetchone()
        if row is None:
            raise ValueError("product not found")
        return dict(row)

    def set_dimensions(self, product_id: str, dimensions: ProductDimensions) -> None:
        with self.db.transaction() as connection:
            changed = connection.execute(
                """UPDATE products SET dimension_length=?,dimension_width=?,
                   dimension_height=?,dimension_unit=?,dimension_profile='standard',
                   dimension_labels_json='["\u957f","\u5bbd","\u9ad8"]',dimension_notes='',analysis_json=NULL,
                   analysis_status='draft',confirmed_at=NULL,index_status='pending',
                   updated_at=? WHERE id=?""",
                (
                    dimensions.length,
                    dimensions.width,
                    dimensions.height,
                    dimensions.unit,
                    now(),
                    product_id,
                ),
            ).rowcount
        if changed != 1:
            raise ValueError("product not found")

    def set_dimension_selection(
        self, product_id: str, selection: DimensionSelection
    ) -> None:
        dimensions = selection.dimensions
        with self.db.transaction() as connection:
            changed = connection.execute(
                """UPDATE products SET dimension_length=?,dimension_width=?,
                   dimension_height=?,dimension_unit=?,dimension_profile=?,
                   dimension_labels_json=?,dimension_notes=?,analysis_json=NULL,
                   analysis_status='draft',confirmed_at=NULL,index_status='pending',
                   updated_at=? WHERE id=?""",
                (
                    dimensions.length,
                    dimensions.width,
                    dimensions.height,
                    dimensions.unit,
                    selection.profile,
                    json.dumps(selection.labels, ensure_ascii=False),
                    selection.notes,
                    now(),
                    product_id,
                ),
            ).rowcount
        if changed != 1:
            raise ValueError("product not found")

    def has_dimensions(self, product_id: str) -> bool:
        product = self.get(product_id)
        return all(
            product[key] is not None
            for key in (
                "dimension_length",
                "dimension_width",
                "dimension_height",
                "dimension_unit",
            )
        )

    def image_paths(self, product_id: str) -> list[Path]:
        if self.data_dir is None:
            raise RuntimeError("data_dir is required for image paths")
        root = self.data_dir.resolve()
        with self.db.connect() as connection:
            rows = connection.execute(
                """SELECT relative_path FROM product_images WHERE product_id=?
                   ORDER BY sort_order,id""",
                (product_id,),
            ).fetchall()
        paths = [(root / str(row["relative_path"])).resolve() for row in rows]
        if any(path != root and root not in path.parents for path in paths):
            raise ValueError("product image path escapes data directory")
        return paths

    def save_analysis(self, product_id: str, analysis: ProductAnalysis) -> None:
        with self.db.transaction() as connection:
            changed = connection.execute(
                """UPDATE products SET analysis_json=?,analysis_status='analyzed',updated_at=?
                   WHERE id=?""",
                (analysis.model_dump_json(), now(), product_id),
            ).rowcount
        if changed != 1:
            raise ValueError("product not found")

    def confirm(self, product_id: str, analysis: ProductAnalysis | None = None) -> None:
        product = self.get(product_id)
        if not self.has_dimensions(product_id):
            raise ValueError("请先填写产品长、宽、高和单位")
        dimensions = ProductDimensions(
            length=product["dimension_length"],
            width=product["dimension_width"],
            height=product["dimension_height"],
            unit=product["dimension_unit"],
        )
        candidate = analysis
        if candidate is None and product["analysis_json"]:
            candidate = ProductAnalysis.model_validate_json(str(product["analysis_json"]))
        if candidate is not None and candidate.dimensions != dimensions:
            raise ValueError("产品分析尺寸与用户填写不一致")
        if analysis is not None:
            self.save_analysis(product_id, analysis)
        with self.db.transaction() as connection:
            row = connection.execute(
                "SELECT analysis_json FROM products WHERE id=?", (product_id,)
            ).fetchone()
            if row is None or not row["analysis_json"]:
                raise ValueError("product has no analysis")
            connection.execute(
                """UPDATE products SET analysis_status='confirmed',confirmed_at=?,
                   index_status='pending',updated_at=?
                   WHERE id=?""",
                (now(), now(), product_id),
            )

    def review_and_confirm(self, product_id: str, review: ProductReview) -> None:
        selection = review.dimension_selection
        dimensions = selection.dimensions
        if review.analysis.dimensions != dimensions:
            raise ValueError("产品分析尺寸与用户填写不一致")
        timestamp = now()
        with self.db.transaction() as connection:
            changed = connection.execute(
                """UPDATE products SET name=?,dimension_length=?,dimension_width=?,
                   dimension_height=?,dimension_unit=?,dimension_profile=?,
                   dimension_labels_json=?,dimension_notes=?,analysis_json=?,
                   analysis_status='confirmed',confirmed_at=?,index_status='pending',updated_at=?
                   WHERE id=?""",
                (
                    review.product_name,
                    dimensions.length,
                    dimensions.width,
                    dimensions.height,
                    dimensions.unit,
                    selection.profile,
                    json.dumps(selection.labels, ensure_ascii=False),
                    selection.notes,
                    review.analysis.model_dump_json(),
                    timestamp,
                    timestamp,
                    product_id,
                ),
            ).rowcount
            if changed != 1:
                raise ValueError("产品不存在")

    def snapshot(self, product_id: str) -> dict[str, object]:
        with self.db.connect() as connection:
            return self.snapshot_in_transaction(connection, product_id)

    def snapshot_in_transaction(
        self,
        connection: sqlite3.Connection,
        product_id: str,
    ) -> dict[str, object]:
        product = connection.execute("SELECT * FROM products WHERE id=?", (product_id,)).fetchone()
        if product is None:
            raise ValueError("product not found")
        if product["analysis_status"] != "confirmed":
            raise ValueError("product is not confirmed")
        if not all(
            product[key] is not None
            for key in ("dimension_length", "dimension_width", "dimension_height", "dimension_unit")
        ):
            raise ValueError("请先填写产品长、宽、高和单位")
        family = connection.execute(
            "SELECT * FROM product_families WHERE id=?", (product["family_id"],)
        ).fetchone()
        if family is None:
            raise ValueError("product family not found")
        dimensions = ProductDimensions(
            length=product["dimension_length"],
            width=product["dimension_width"],
            height=product["dimension_height"],
            unit=product["dimension_unit"],
        )
        try:
            stored_labels = tuple(json.loads(str(product["dimension_labels_json"])))
        except (TypeError, ValueError, json.JSONDecodeError):
            stored_labels = ("长", "宽", "高")
        selection = selection_from_stored(
            dimensions,
            str(product["dimension_profile"]),
            stored_labels,  # type: ignore[arg-type]
            str(product["dimension_notes"]),
        )
        return {
            "id": product["id"],
            "family_id": product["family_id"],
            "name": product["name"],
            "sku": product["sku"],
            "model_number": product["model_number"],
            "color": product["color"],
            "variant_attributes": json.loads(str(product["variant_attributes_json"])),
            "family": {
                "name": family["name"],
                "brand": family["brand"],
                "shared_selling_points": json.loads(str(family["shared_selling_points_json"])),
                "shared_forbidden_claims": json.loads(str(family["shared_forbidden_claims_json"])),
            },
            "user_notes": product["user_notes"],
            "analysis": json.loads(str(product["analysis_json"])),
            "dimensions": {
                "length": dimensions.length,
                "width": dimensions.width,
                "height": dimensions.height,
                "unit": dimensions.unit,
            },
            "dimension_profile": selection.profile,
            "dimension_labels": list(selection.labels),
            "dimension_notes": selection.notes,
            "dimension_summary": selection.summary,
            "confirmed_at": product["confirmed_at"],
        }


class RunRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def create(
        self,
        product_id: str,
        snapshot: dict[str, object],
        creative_request: str,
        *,
        character_prompt: str = "",
        fixed_scene_prompt: str = "",
    ) -> str:
        with self.db.transaction() as connection:
            return self.create_in_transaction(
                connection,
                product_id,
                snapshot,
                creative_request,
                character_prompt=character_prompt,
                fixed_scene_prompt=fixed_scene_prompt,
            )

    def create_in_transaction(
        self,
        connection: sqlite3.Connection,
        product_id: str,
        snapshot: dict[str, object],
        creative_request: str,
        *,
        character_prompt: str = "",
        fixed_scene_prompt: str = "",
        initial_status: str = "queued",
    ) -> str:
        run_id = str(uuid.uuid4())
        connection.execute(
            """INSERT INTO runs(
               id,product_id,product_snapshot_json,creative_request,character_prompt,
               fixed_scene_prompt,status,current_stage,created_at) VALUES(?,?,?,?,?,?,?,?,?)""",
            (
                run_id,
                product_id,
                json.dumps(snapshot, ensure_ascii=False),
                creative_request.strip(),
                character_prompt.strip(),
                fixed_scene_prompt.strip(),
                initial_status,
                STAGES[0],
                now(),
            ),
        )
        for index, stage in enumerate(STAGES):
            connection.execute(
                "INSERT INTO stages(id,run_id,stage_name,status) VALUES(?,?,?,?)",
                (
                    str(uuid.uuid4()),
                    run_id,
                    stage,
                    "pending" if index == 0 else "waiting",
                ),
            )
        return run_id

    def get(self, run_id: str) -> dict[str, object]:
        with self.db.connect() as connection:
            row = connection.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        if row is None:
            raise ValueError("run not found")
        return dict(row)

    def list_recent(self) -> list[dict[str, object]]:
        with self.db.connect() as connection:
            rows = connection.execute("SELECT * FROM runs ORDER BY created_at DESC").fetchall()
        return [dict(row) for row in rows]

    def mark_edit_later(self, run_id: str) -> None:
        with self.db.transaction() as connection:
            run = connection.execute(
                "SELECT status FROM runs WHERE id=?", (run_id,)
            ).fetchone()
            if run is None:
                raise ValueError("run not found")
            if run["status"] not in {"completed", "completed_with_warnings"}:
                raise ValueError("run has no completed video")
            connection.execute(
                "UPDATE runs SET edit_later_at=COALESCE(edit_later_at, ?) WHERE id=?",
                (now(), run_id),
            )

    def clear_edit_later(self, run_id: str) -> None:
        with self.db.transaction() as connection:
            changed = connection.execute(
                "UPDATE runs SET edit_later_at=NULL WHERE id=?", (run_id,)
            ).rowcount
        if changed != 1:
            raise ValueError("run not found")

    def list_stages(self, run_id: str) -> list[dict[str, object]]:
        with self.db.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM stages WHERE run_id=? ORDER BY rowid",
                (run_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def claim_next(self, owner: str, lease_seconds: int):
        claimed_at = datetime.now(UTC)
        with self.db.transaction() as connection:
            row = connection.execute(
                """SELECT s.* FROM stages s JOIN runs r ON r.id=s.run_id
                   WHERE r.status IN ('queued','running')
                     AND s.status='pending'
                     AND (s.not_before_at IS NULL OR s.not_before_at<=?)
                   ORDER BY
                     CASE WHEN s.stage_name='poll_seedance' THEN 1 ELSE 0 END,
                     r.created_at,
                     r.rowid,
                     s.rowid
                   LIMIT 1""",
                (claimed_at.isoformat(),),
            ).fetchone()
            if row is None:
                return None
            lease = (claimed_at + timedelta(seconds=lease_seconds)).isoformat()
            changed = connection.execute(
                """UPDATE stages SET status='running',lease_owner=?,lease_expires_at=?,
                   attempt_count=attempt_count+1,not_before_at=NULL
                   WHERE id=? AND status='pending'""",
                (owner, lease, row["id"]),
            ).rowcount
            if changed != 1:
                return None
            connection.execute(
                "UPDATE runs SET status='running',current_stage=? WHERE id=?",
                (row["stage_name"], row["run_id"]),
            )
            return connection.execute("SELECT * FROM stages WHERE id=?", (row["id"],)).fetchone()

    def complete_stage(self, run_id: str, stage: str) -> None:
        with self.db.transaction() as connection:
            run = connection.execute("SELECT status FROM runs WHERE id=?", (run_id,)).fetchone()
            if run is None:
                raise ValueError("run not found")
            if run["status"] == "cancelled":
                return
            connection.execute(
                """UPDATE stages SET status='succeeded',lease_owner=NULL,lease_expires_at=NULL
                   WHERE run_id=? AND stage_name=?""",
                (run_id, stage),
            )
            if run["status"] in {"completed", "completed_with_warnings"}:
                return
            if stage == STAGES[-1]:
                connection.execute(
                    "UPDATE runs SET status='completed',completed_at=? WHERE id=?",
                    (now(), run_id),
                )
                return
            next_stage = STAGES[STAGES.index(stage) + 1]
            connection.execute(
                "UPDATE stages SET status='pending' WHERE run_id=? AND stage_name=?",
                (run_id, next_stage),
            )
            connection.execute("UPDATE runs SET current_stage=? WHERE id=?", (next_stage, run_id))

    def cancel(self, run_id: str) -> None:
        timestamp = now()
        with self.db.transaction() as connection:
            run = connection.execute(
                "SELECT status FROM runs WHERE id=?", (run_id,)
            ).fetchone()
            if run is None:
                raise ValueError("run not found")
            if run["status"] not in {"queued", "waiting", "running"}:
                raise ValueError("run cannot be cancelled")
            connection.execute(
                """UPDATE runs SET status='cancelled',error_code=NULL,error_message=NULL,
                   completed_at=? WHERE id=?""",
                (timestamp, run_id),
            )
            connection.execute(
                """UPDATE stages SET status='cancelled',not_before_at=NULL,
                   lease_owner=NULL,lease_expires_at=NULL,error_code=NULL,error_message=NULL
                   WHERE run_id=? AND status IN ('pending','waiting','running')""",
                (run_id,),
            )

    def pending_stage_names(self, run_id: str) -> list[str]:
        with self.db.connect() as connection:
            rows = connection.execute(
                """SELECT stage_name FROM stages WHERE run_id=? AND status='pending'
                   ORDER BY rowid""",
                (run_id,),
            ).fetchall()
        return [str(row["stage_name"]) for row in rows]

    def defer_stage(self, stage_id: str, delay_seconds: int) -> None:
        due = (datetime.now(UTC) + timedelta(seconds=delay_seconds)).isoformat()
        with self.db.transaction() as connection:
            connection.execute(
                """UPDATE stages SET status='pending',not_before_at=?,lease_owner=NULL,
                   lease_expires_at=NULL WHERE id=?""",
                (due, stage_id),
            )

    def fail_or_retry(self, claimed, message: str, delay_seconds: int | None) -> None:
        with self.db.transaction() as connection:
            if delay_seconds is not None:
                due = (datetime.now(UTC) + timedelta(seconds=delay_seconds)).isoformat()
                connection.execute(
                    """UPDATE stages SET status='pending',not_before_at=?,error_message=?,
                       lease_owner=NULL,lease_expires_at=NULL WHERE id=?""",
                    (due, message, claimed["id"]),
                )
                return
            connection.execute(
                """UPDATE stages SET status='failed',error_code='retry_exhausted',
                   error_message=?,lease_owner=NULL,lease_expires_at=NULL WHERE id=?""",
                (message, claimed["id"]),
            )
            connection.execute(
                """UPDATE runs SET status='failed',error_code='retry_exhausted',
                   error_message=? WHERE id=?""",
                (message, claimed["run_id"]),
            )

    def fail_stage(self, claimed, code: str, message: str) -> None:
        with self.db.transaction() as connection:
            connection.execute(
                """UPDATE stages SET status='failed',error_code=?,error_message=?,
                   lease_owner=NULL,lease_expires_at=NULL WHERE id=?""",
                (code, message, claimed["id"]),
            )
            connection.execute(
                "UPDATE runs SET status='failed',error_code=?,error_message=? WHERE id=?",
                (code, message, claimed["run_id"]),
            )

    def mark_submission_unknown(self, run_id: str) -> None:
        with self.db.transaction() as connection:
            connection.execute(
                """UPDATE stages SET status='failed',error_code='submission_unknown',
                   lease_owner=NULL,lease_expires_at=NULL
                   WHERE run_id=? AND status IN ('pending','running')""",
                (run_id,),
            )
            connection.execute(
                """UPDATE runs SET status='submission_unknown',current_stage='submit_seedance',
                   error_code='submission_unknown' WHERE id=?""",
                (run_id,),
            )

    def recover_expired(self) -> int:
        recovered = 0
        timestamp = now()
        with self.db.transaction() as connection:
            rows = connection.execute(
                "SELECT * FROM stages WHERE status='running' AND lease_expires_at<?",
                (timestamp,),
            ).fetchall()
            for row in rows:
                if row["stage_name"] != "submit_seedance":
                    connection.execute(
                        """UPDATE stages SET status='pending',lease_owner=NULL,
                           lease_expires_at=NULL WHERE id=?""",
                        (row["id"],),
                    )
                else:
                    attempt = connection.execute(
                        """SELECT external_task_id FROM api_attempts WHERE run_id=?
                           AND external_task_id IS NOT NULL ORDER BY created_at DESC LIMIT 1""",
                        (row["run_id"],),
                    ).fetchone()
                    if attempt:
                        connection.execute(
                            "UPDATE stages SET status='succeeded' WHERE id=?", (row["id"],)
                        )
                        connection.execute(
                            """UPDATE stages SET status='pending' WHERE run_id=?
                               AND stage_name='poll_seedance'""",
                            (row["run_id"],),
                        )
                        connection.execute(
                            """UPDATE runs SET current_stage='poll_seedance',external_task_id=?
                               WHERE id=?""",
                            (attempt["external_task_id"], row["run_id"]),
                        )
                    else:
                        connection.execute(
                            """UPDATE stages SET status='failed',error_code='submission_unknown'
                               WHERE id=?""",
                            (row["id"],),
                        )
                        connection.execute(
                            """UPDATE runs SET status='submission_unknown',
                               error_code='submission_unknown' WHERE id=?""",
                            (row["run_id"],),
                        )
                recovered += 1
        return recovered

    def manual_retry(self, run_id: str) -> None:
        with self.db.transaction() as connection:
            run = connection.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
            if run is None or run["status"] != "failed":
                raise ValueError("run is not safely retryable")
            changed = connection.execute(
                """UPDATE stages SET status='pending',error_code=NULL,error_message=NULL,
                   not_before_at=NULL WHERE run_id=? AND stage_name=? AND status='failed'""",
                (run_id, run["current_stage"]),
            ).rowcount
            if changed != 1:
                raise ValueError("failed stage not found")
            connection.execute(
                """UPDATE runs SET status='running',error_code=NULL,error_message=NULL
                   WHERE id=?""",
                (run_id,),
            )

    def set_external_task(self, run_id: str, task_id: str) -> None:
        with self.db.transaction() as connection:
            connection.execute("UPDATE runs SET external_task_id=? WHERE id=?", (task_id, run_id))

    def set_video_url(self, run_id: str, video_url: str) -> None:
        with self.db.transaction() as connection:
            connection.execute("UPDATE runs SET video_url=? WHERE id=?", (video_url, run_id))

    def set_terminal(self, run_id: str, warnings: list[str]) -> None:
        status = "completed_with_warnings" if warnings else "completed"
        with self.db.transaction() as connection:
            run = connection.execute(
                "SELECT status,character_prompt,fixed_scene_prompt FROM runs WHERE id=?",
                (run_id,),
            ).fetchone()
            if run is None:
                raise ValueError("run not found")
            if run["status"] in {"completed", "completed_with_warnings"}:
                return
            connection.execute(
                "UPDATE runs SET status=?,completed_at=? WHERE id=?",
                (status, now(), run_id),
            )
            self._remember_prompt_in_transaction(
                connection, "character", str(run["character_prompt"] or "")
            )
            self._remember_prompt_in_transaction(
                connection, "scene", str(run["fixed_scene_prompt"] or "")
            )

    @staticmethod
    def _remember_prompt_in_transaction(
        connection: sqlite3.Connection, kind: str, value: str
    ) -> None:
        normalized = value.strip()
        if not normalized:
            return
        digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
        timestamp = now()
        existing = connection.execute(
            """SELECT id FROM prompt_presets
               WHERE kind=? AND value_sha256=? AND deleted_at IS NULL""",
            (kind, digest),
        ).fetchone()
        if existing is not None:
            connection.execute(
                "UPDATE prompt_presets SET last_used_at=? WHERE id=?",
                (timestamp, existing["id"]),
            )
            return
        connection.execute(
            """INSERT INTO prompt_presets(
               id,kind,label,value,value_sha256,created_at,last_used_at
               ) VALUES(?,?,?,?,?,?,?)""",
            (
                str(uuid.uuid4()), kind, normalized[:40], normalized, digest,
                timestamp, timestamp,
            ),
        )


class ArtifactRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def add(
        self,
        run_id: str,
        stage: str,
        artifact_type: str,
        stored: StoredFile,
        mime_type: str,
    ) -> str:
        artifact_id = str(uuid.uuid4())
        with self.db.transaction() as connection:
            connection.execute(
                """INSERT INTO artifacts(
                   id,run_id,stage_name,artifact_type,relative_path,mime_type,
                   size_bytes,sha256,created_at) VALUES(?,?,?,?,?,?,?,?,?)""",
                (
                    artifact_id,
                    run_id,
                    stage,
                    artifact_type,
                    str(stored.relative_path),
                    mime_type,
                    stored.size_bytes,
                    stored.sha256,
                    now(),
                ),
            )
        return artifact_id

    def latest(self, run_id: str, artifact_type: str) -> dict[str, object] | None:
        with self.db.connect() as connection:
            row = connection.execute(
                "SELECT * FROM artifacts WHERE run_id=? AND artifact_type=?",
                (run_id, artifact_type),
            ).fetchone()
        return dict(row) if row else None


class ApiAttemptRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def begin(self, run_id: str, fingerprint: str) -> str:
        timestamp = now()
        with self.db.transaction() as connection:
            existing = connection.execute(
                """SELECT id FROM api_attempts WHERE run_id=? AND operation='create_video_task'
                   AND request_fingerprint=?""",
                (run_id, fingerprint),
            ).fetchone()
            if existing:
                return str(existing["id"])
            attempt_id = str(uuid.uuid4())
            connection.execute(
                """INSERT INTO api_attempts(
                   id,run_id,stage_name,provider,operation,request_fingerprint,
                   status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)""",
                (
                    attempt_id,
                    run_id,
                    "submit_seedance",
                    "volcengine",
                    "create_video_task",
                    fingerprint,
                    "submitting",
                    timestamp,
                    timestamp,
                ),
            )
        return attempt_id

    def attach_external_task(self, attempt_id: str, task_id: str) -> None:
        with self.db.transaction() as connection:
            connection.execute(
                """UPDATE api_attempts SET external_task_id=?,status='submitted',updated_at=?
                   WHERE id=?""",
                (task_id, now(), attempt_id),
            )

    def mark_error(self, attempt_id: str, status: str, code: str, message: str) -> None:
        with self.db.transaction() as connection:
            connection.execute(
                """UPDATE api_attempts SET status=?,error_code=?,error_message=?,updated_at=?
                   WHERE id=?""",
                (status, code, message, now(), attempt_id),
            )

    def external_task_id(self, run_id: str) -> str | None:
        with self.db.connect() as connection:
            row = connection.execute(
                """SELECT external_task_id FROM api_attempts WHERE run_id=?
                   AND external_task_id IS NOT NULL ORDER BY created_at DESC LIMIT 1""",
                (run_id,),
            ).fetchone()
        return str(row["external_task_id"]) if row else None

    def create_count(self, run_id: str) -> int:
        with self.db.connect() as connection:
            return int(
                connection.execute(
                    """SELECT COUNT(*) FROM api_attempts WHERE run_id=?
                       AND operation='create_video_task'""",
                    (run_id,),
                ).fetchone()[0]
            )
