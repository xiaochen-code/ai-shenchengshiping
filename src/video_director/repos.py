import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from video_director.db import Database
from video_director.models import ProductAnalysis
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


def now() -> str:
    return datetime.now(UTC).isoformat()


class ProductRepository:
    def __init__(self, db: Database, data_dir: Path | None = None) -> None:
        self.db = db
        self.data_dir = data_dir

    def create(self, name: str, user_notes: str) -> str:
        product_id = str(uuid.uuid4())
        timestamp = now()
        with self.db.transaction() as connection:
            connection.execute(
                "INSERT INTO products(id,name,user_notes,created_at,updated_at) VALUES(?,?,?,?,?)",
                (product_id, name.strip(), user_notes.strip(), timestamp, timestamp),
            )
        return product_id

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
        image_id = str(uuid.uuid4())
        with self.db.transaction() as connection:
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

    def list_all(self) -> list[dict[str, object]]:
        with self.db.connect() as connection:
            rows = connection.execute("SELECT * FROM products ORDER BY updated_at DESC").fetchall()
        return [dict(row) for row in rows]

    def list_confirmed(self) -> list[dict[str, object]]:
        with self.db.connect() as connection:
            rows = connection.execute(
                """SELECT * FROM products WHERE analysis_status='confirmed'
                   ORDER BY updated_at DESC"""
            ).fetchall()
        return [dict(row) for row in rows]

    def get(self, product_id: str) -> dict[str, object]:
        with self.db.connect() as connection:
            row = connection.execute("SELECT * FROM products WHERE id=?", (product_id,)).fetchone()
        if row is None:
            raise ValueError("product not found")
        return dict(row)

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
        if analysis is not None:
            self.save_analysis(product_id, analysis)
        with self.db.transaction() as connection:
            row = connection.execute(
                "SELECT analysis_json FROM products WHERE id=?", (product_id,)
            ).fetchone()
            if row is None or not row["analysis_json"]:
                raise ValueError("product has no analysis")
            connection.execute(
                """UPDATE products SET analysis_status='confirmed',confirmed_at=?,updated_at=?
                   WHERE id=?""",
                (now(), now(), product_id),
            )

    def snapshot(self, product_id: str) -> dict[str, object]:
        product = self.get(product_id)
        if product["analysis_status"] != "confirmed":
            raise ValueError("product is not confirmed")
        return {
            "id": product["id"],
            "name": product["name"],
            "user_notes": product["user_notes"],
            "analysis": json.loads(str(product["analysis_json"])),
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
    ) -> str:
        run_id = str(uuid.uuid4())
        timestamp = now()
        with self.db.transaction() as connection:
            connection.execute(
                """INSERT INTO runs(
                   id,product_id,product_snapshot_json,creative_request,status,
                   current_stage,created_at) VALUES(?,?,?,?,?,?,?)""",
                (
                    run_id,
                    product_id,
                    json.dumps(snapshot, ensure_ascii=False),
                    creative_request.strip(),
                    "queued",
                    STAGES[0],
                    timestamp,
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
                   WHERE s.status='pending' AND r.status IN ('queued','running')
                     AND (s.not_before_at IS NULL OR s.not_before_at<=?)
                   ORDER BY r.created_at,s.rowid LIMIT 1""",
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
            connection.execute(
                "UPDATE runs SET status=?,completed_at=? WHERE id=?",
                (status, now(), run_id),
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
