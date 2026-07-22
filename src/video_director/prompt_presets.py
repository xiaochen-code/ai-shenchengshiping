import hashlib
import uuid
from typing import Literal

from video_director.db import Database
from video_director.repos import now

PresetKind = Literal["character", "scene"]


class PromptPresetRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def list_active(self, kind: PresetKind) -> list[dict[str, object]]:
        with self.db.connect() as connection:
            rows = connection.execute(
                """SELECT id,kind,label,value,created_at,last_used_at,deleted_at
                   FROM prompt_presets
                   WHERE kind=? AND deleted_at IS NULL
                   ORDER BY last_used_at DESC, rowid DESC""",
                (kind,),
            ).fetchall()
        return [dict(row) for row in rows]

    def remember(self, kind: PresetKind, label: str, value: str) -> str:
        normalized_value = value.strip()
        if not normalized_value:
            raise ValueError("prompt preset value cannot be blank")
        value_sha256 = hashlib.sha256(normalized_value.encode("utf-8")).hexdigest()
        timestamp = now()
        with self.db.transaction() as connection:
            existing = connection.execute(
                """SELECT id FROM prompt_presets
                   WHERE kind=? AND value_sha256=? AND deleted_at IS NULL""",
                (kind, value_sha256),
            ).fetchone()
            if existing is not None:
                preset_id = str(existing["id"])
                connection.execute(
                    "UPDATE prompt_presets SET last_used_at=? WHERE id=?",
                    (timestamp, preset_id),
                )
                return preset_id
            preset_id = str(uuid.uuid4())
            connection.execute(
                """INSERT INTO prompt_presets(
                   id,kind,label,value,value_sha256,created_at,last_used_at
                   ) VALUES(?,?,?,?,?,?,?)""",
                (
                    preset_id,
                    kind,
                    label.strip(),
                    normalized_value,
                    value_sha256,
                    timestamp,
                    timestamp,
                ),
            )
        return preset_id

    def delete(self, preset_id: str) -> None:
        with self.db.transaction() as connection:
            connection.execute(
                """UPDATE prompt_presets SET deleted_at=?
                   WHERE id=? AND deleted_at IS NULL""",
                (now(), preset_id),
            )
