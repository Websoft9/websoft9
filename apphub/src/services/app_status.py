from __future__ import annotations

import json
import os
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, cast

from src.core.logger import logger, set_tracking_context
from src.services.port_claims import expand_port_claim

MAX_SUB_LOGS = 30

# Increment this when adding a new migration to _run_migrations().
CURRENT_SCHEMA_VERSION = 2


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


class InstallStateStore:
    def __init__(self, data_dir: str | None = None, *, initialize: bool = True):
        self._lock = threading.RLock()
        self._storage_initialized = False
        self.reconfigure(data_dir, initialize=initialize)

    def reconfigure(self, data_dir: str | None = None, *, initialize: bool = True) -> None:
        data_root = os.getenv("WEBSOFT9_DATA_ROOT", "/opt/websoft9/data")
        base_dir = data_dir or os.getenv("WEBSOFT9_INSTALL_TRACKING_DIR") or f"{data_root}/config/apphub"
        self.data_dir = Path(base_dir)
        self.database_file = self.data_dir / "install-tracking.sqlite"
        self._storage_initialized = False
        if initialize:
            self._ensure_storage()

    @contextmanager
    def _raw_connect(self) -> Iterator[sqlite3.Connection]:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.database_file, timeout=30)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("PRAGMA foreign_keys=ON")
            with connection:
                yield connection
        finally:
            connection.close()

    @contextmanager
    def _db_connect(self) -> Iterator[sqlite3.Connection]:
        if not self._storage_initialized:
            self._ensure_storage()
        with self._raw_connect() as connection:
            yield connection

    @contextmanager
    def _readonly_connect(self) -> Iterator[sqlite3.Connection]:
        if not self.database_file.is_file():
            raise FileNotFoundError(f"Install tracking database does not exist: {self.database_file}")
        uri = f"{self.database_file.resolve().as_uri()}?mode=ro"
        connection = sqlite3.connect(uri, uri=True, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
        finally:
            connection.close()

    def _ensure_storage(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        with self._raw_connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS install_tasks (
                    tracking_id TEXT PRIMARY KEY,
                    app_id TEXT NOT NULL,
                    app_name TEXT,
                    app_official INTEGER NOT NULL DEFAULT 1,
                    status INTEGER NOT NULL,
                    error TEXT,
                    reserved_ports TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS install_stages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tracking_id TEXT NOT NULL,
                    stage_name TEXT NOT NULL,
                    stage_order INTEGER NOT NULL,
                    started_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(tracking_id, stage_name),
                    FOREIGN KEY (tracking_id) REFERENCES install_tasks(tracking_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS install_stage_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    stage_id INTEGER NOT NULL,
                    entry_order INTEGER NOT NULL,
                    level TEXT NOT NULL DEFAULT 'info',
                    message TEXT NOT NULL,
                    raw_payload TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (stage_id) REFERENCES install_stages(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_install_tasks_status ON install_tasks(status);
                CREATE INDEX IF NOT EXISTS idx_install_stages_tracking_id ON install_stages(tracking_id, stage_order);
                CREATE INDEX IF NOT EXISTS idx_install_stage_logs_stage_id ON install_stage_logs(stage_id, entry_order);

                CREATE TABLE IF NOT EXISTS app_custom_fields (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    app_id TEXT NOT NULL,
                    field_name TEXT NOT NULL,
                    field_value TEXT NOT NULL DEFAULT '',
                    field_type TEXT NOT NULL DEFAULT 'text',
                    sort_order INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_app_custom_fields_app_id ON app_custom_fields(app_id);

                CREATE TABLE IF NOT EXISTS schema_version (
                    version INTEGER NOT NULL
                );
                """
            )
            self._run_migrations(connection)
            connection.commit()
            self._storage_initialized = True

    # ── Schema migrations (versioned, data-safe) ──────────────────────

    def _run_migrations(self, connection: sqlite3.Connection) -> None:
        row = connection.execute("SELECT version FROM schema_version").fetchone()
        current = row["version"] if row else 0

        if current < 1:
            self._migrate_to_v1(connection)
            connection.execute("DELETE FROM schema_version")
            connection.execute("INSERT INTO schema_version (version) VALUES (1)")

        if current < 2:
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(install_tasks)").fetchall()}
            if "phase" not in columns:
                connection.execute("ALTER TABLE install_tasks ADD COLUMN phase TEXT")
            if "cancel_requested" not in columns:
                connection.execute("ALTER TABLE install_tasks ADD COLUMN cancel_requested INTEGER NOT NULL DEFAULT 0")
            connection.execute("UPDATE schema_version SET version = 2")

        # Future migrations — always preserve data using rename→create→copy→drop:
        # if current < 2:
        #     self._migrate_to_v2(connection)
        #     connection.execute("UPDATE schema_version SET version = 2")

    def _migrate_to_v1(self, connection: sqlite3.Connection) -> None:
        """V1 baseline: ensure app_custom_fields has no UNIQUE(app_id, field_name).

        If a legacy table with the UNIQUE constraint already exists,
        recreate it safely by copying existing rows so no data is lost.
        """
        table_row = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='app_custom_fields'"
        ).fetchone()
        if not table_row:
            return  # Table does not exist yet — CREATE IF NOT EXISTS already handled it.

        table_sql = str(table_row["sql"] or "")
        if "UNIQUE(APP_ID,FIELD_NAME)" not in table_sql.upper().replace(" ", ""):
            return  # Already the expected schema.

        connection.executescript(
            """
            DROP INDEX IF EXISTS idx_app_custom_fields_app_id;
            ALTER TABLE app_custom_fields RENAME TO app_custom_fields_old;
            CREATE TABLE app_custom_fields (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                app_id TEXT NOT NULL,
                field_name TEXT NOT NULL,
                field_value TEXT NOT NULL DEFAULT '',
                field_type TEXT NOT NULL DEFAULT 'text',
                sort_order INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            INSERT INTO app_custom_fields (id, app_id, field_name, field_value, field_type, sort_order, created_at, updated_at)
            SELECT id, app_id, field_name, field_value, field_type, sort_order, created_at, updated_at
            FROM app_custom_fields_old;
            DROP TABLE app_custom_fields_old;
            CREATE INDEX idx_app_custom_fields_app_id ON app_custom_fields(app_id);
            """
        )

    def _normalize_ports(self, reserved_ports: Any) -> list[int | str]:
        legacy: set[int] = set()
        qualified: set[str] = set()
        for value in reserved_ports or []:
            for port, protocol in expand_port_claim(value):
                if "/" in str(value):
                    qualified.add(f"{port}/{protocol}")
                else:
                    legacy.add(port)
        return [*sorted(legacy), *sorted(qualified)]

    def _serialize_log_payload(self, log: Any) -> tuple[str, str | None, str]:
        level = "info"
        if log is None:
            return "", None, level
        if isinstance(log, dict):
            raw_payload = _json_dumps(log)
            message_parts = []
            for key in ("status", "message", "details", "id"):
                value = log.get(key)
                if value not in (None, ""):
                    prefix = "#" if key == "id" else ""
                    message_parts.append(f"{prefix}{value}")
            if isinstance(log.get("level"), str) and log.get("level"):
                level = str(log["level"]).lower()
            message = " ".join(message_parts) if message_parts else raw_payload
            return message, raw_payload, level
        if isinstance(log, (list, tuple)):
            raw_payload = _json_dumps(list(log))
            return raw_payload, raw_payload, level
        if isinstance(log, (str, int, float, bool)):
            return str(log), _json_dumps(log), level
        raw_payload = _json_dumps(str(log))
        return str(log), raw_payload, level

    def _decode_raw_payload(self, row: sqlite3.Row) -> Any:
        raw_payload = row["raw_payload"]
        level = row["level"]
        created_at = row["created_at"]
        message = row["message"]

        if raw_payload:
            try:
                payload = json.loads(raw_payload)
            except json.JSONDecodeError:
                payload = raw_payload
        else:
            payload = message

        if isinstance(payload, dict):
            payload.setdefault("message", message)
            payload.setdefault("level", level)
            payload.setdefault("timestamp", created_at)
            return payload

        if payload == "":
            return {
                "message": "",
                "level": level,
                "timestamp": created_at,
            }

        return {
            "message": str(payload),
            "level": level,
            "timestamp": created_at,
        }

    def _get_stage_row(self, connection: sqlite3.Connection, tracking_id: str, stage_name: str) -> sqlite3.Row | None:
        row = connection.execute(
            "SELECT id, tracking_id, stage_name, stage_order FROM install_stages WHERE tracking_id = ? AND stage_name = ?",
            (tracking_id, stage_name),
        ).fetchone()
        return cast(sqlite3.Row | None, row)

    def _ensure_stage(self, connection: sqlite3.Connection, tracking_id: str, stage_name: str) -> sqlite3.Row:
        now = _utc_now()
        stage_row = self._get_stage_row(connection, tracking_id, stage_name)
        if stage_row is not None:
            connection.execute(
                "UPDATE install_stages SET updated_at = ? WHERE id = ?",
                (now, stage_row["id"]),
            )
            return cast(sqlite3.Row, self._get_stage_row(connection, tracking_id, stage_name))

        next_order = connection.execute(
            "SELECT COALESCE(MAX(stage_order), 0) + 1 AS next_order FROM install_stages WHERE tracking_id = ?",
            (tracking_id,),
        ).fetchone()["next_order"]
        connection.execute(
            "INSERT INTO install_stages (tracking_id, stage_name, stage_order, started_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            (tracking_id, stage_name, next_order, now, now),
        )
        return cast(sqlite3.Row, self._get_stage_row(connection, tracking_id, stage_name))

    def create_task(
        self,
        app_id: str,
        app_name: str | None,
        tracking_id: str | None = None,
        reserved_ports: Any = None,
        status: int = 3,
        app_official: bool = True,
        error: str | None = None,
        logs: list[dict[str, Any]] | None = None,
        updated_at: str | None = None,
    ) -> str:
        tracking_id = tracking_id or str(uuid.uuid4())
        now = _utc_now()
        effective_updated_at = str(updated_at).strip() if isinstance(updated_at, str) and updated_at.strip() else now
        with self._lock, self._db_connect() as connection:
            connection.execute(
                """
                INSERT OR REPLACE INTO install_tasks (tracking_id, app_id, app_name, app_official, status, error, reserved_ports, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, COALESCE((SELECT created_at FROM install_tasks WHERE tracking_id = ?), ?), ?)
                """,
                (
                    tracking_id,
                    app_id,
                    app_name,
                    1 if app_official else 0,
                    status,
                    error,
                    _json_dumps(self._normalize_ports(reserved_ports)),
                    tracking_id,
                    now,
                    effective_updated_at,
                ),
            )
            connection.execute(
                "DELETE FROM install_stages WHERE tracking_id = ?",
                (tracking_id,),
            )
            if logs:
                for stage in logs:
                    stage_name = str(stage.get("title") or "")
                    stage_row = self._ensure_stage(connection, tracking_id, stage_name)
                    sub_logs = stage.get("sub_logs") or []
                    for entry_order, log_entry in enumerate(sub_logs, start=1):
                        message, raw_payload, level = self._serialize_log_payload(log_entry)
                        connection.execute(
                            "INSERT INTO install_stage_logs (stage_id, entry_order, level, message, raw_payload, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                            (stage_row["id"], entry_order, level, message, raw_payload, _utc_now()),
                        )
            connection.commit()
        return tracking_id

    def append_log(self, tracking_id: str, stage_name: str, log: Any) -> None:
        with self._lock, self._db_connect() as connection:
            stage_row = self._ensure_stage(connection, tracking_id, stage_name)
            message, raw_payload, level = self._serialize_log_payload(log)
            now = _utc_now()

            if message != "" or raw_payload not in (None, '""'):
                previous = None
                progress_statuses = (
                    "Downloading",
                    "Extracting",
                    "Pulling fs layer",
                    "Download complete",
                    "Pull complete",
                    "Already exists",
                    "Waiting",
                    "Verifying Checksum",
                )
                if isinstance(log, dict) and log.get("image") and log.get("id") and log.get("status") in progress_statuses:
                    previous = connection.execute(
                        """SELECT id FROM install_stage_logs WHERE stage_id = ?
                        AND json_extract(raw_payload, '$.image') = ? AND json_extract(raw_payload, '$.id') = ?
                        AND json_extract(raw_payload, '$.status') IN (?, ?, ?, ?, ?, ?, ?, ?)
                        ORDER BY id DESC LIMIT 1""",
                        (stage_row["id"], log["image"], log["id"], *progress_statuses),
                    ).fetchone()
                if previous:
                    connection.execute(
                        "UPDATE install_stage_logs SET level = ?, message = ?, raw_payload = ? WHERE id = ?",
                        (level, message, raw_payload, previous["id"]),
                    )
                else:
                    next_order = connection.execute(
                        "SELECT COALESCE(MAX(entry_order), 0) + 1 AS next_order FROM install_stage_logs WHERE stage_id = ?",
                        (stage_row["id"],),
                    ).fetchone()["next_order"]
                    connection.execute(
                        "INSERT INTO install_stage_logs (stage_id, entry_order, level, message, raw_payload, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                        (stage_row["id"], next_order, level, message, raw_payload, now),
                    )

                overflow_rows = connection.execute(
                    "SELECT id FROM install_stage_logs WHERE stage_id = ? ORDER BY entry_order DESC, id DESC LIMIT -1 OFFSET ?",
                    (stage_row["id"], MAX_SUB_LOGS),
                ).fetchall()
                if overflow_rows:
                    connection.executemany(
                        "DELETE FROM install_stage_logs WHERE id = ?",
                        [(row["id"],) for row in overflow_rows],
                    )

            connection.execute(
                "UPDATE install_tasks SET updated_at = ? WHERE tracking_id = ?",
                (now, tracking_id),
            )
            connection.commit()

        set_tracking_context(tracking_id=tracking_id, stage=stage_name)
        logger.install(message or f"Stage entered: {stage_name}")
        set_tracking_context()

    def update_task_status(self, tracking_id: str, status: int, error: str | None = None) -> None:
        with self._lock, self._db_connect() as connection:
            connection.execute(
                "UPDATE install_tasks SET status = ?, error = ?, updated_at = ? WHERE tracking_id = ?",
                (status, error, _utc_now(), tracking_id),
            )
            connection.commit()

    def set_phase(self, tracking_id: str, phase: str) -> None:
        with self._lock, self._db_connect() as connection:
            connection.execute(
                "UPDATE install_tasks SET phase = ?, updated_at = ? WHERE tracking_id = ? AND status = 3",
                (phase, _utc_now(), tracking_id),
            )
            connection.commit()

    def request_cancel(self, app_id: str) -> str | None:
        with self._lock, self._db_connect() as connection:
            row = connection.execute(
                "SELECT tracking_id FROM install_tasks WHERE app_id = ? AND status = 3 AND phase = 'pulling' ORDER BY created_at DESC LIMIT 1",
                (app_id,),
            ).fetchone()
            if row is None:
                return None
            changed = connection.execute(
                "UPDATE install_tasks SET cancel_requested = 1, updated_at = ? WHERE tracking_id = ? AND status = 3 AND phase = 'pulling'",
                (_utc_now(), row["tracking_id"]),
            )
            connection.commit()
            return str(row["tracking_id"]) if changed.rowcount == 1 else None

    def is_cancel_requested(self, tracking_id: str) -> bool:
        with self._lock, self._db_connect() as connection:
            row = connection.execute(
                "SELECT cancel_requested FROM install_tasks WHERE tracking_id = ?", (tracking_id,)
            ).fetchone()
            return bool(row and row["cancel_requested"])

    def begin_deploy(self, tracking_id: str) -> bool:
        with self._lock, self._db_connect() as connection:
            changed = connection.execute(
                "UPDATE install_tasks SET phase = 'deploying', updated_at = ? WHERE tracking_id = ? AND status = 3 AND phase = 'pulling' AND cancel_requested = 0",
                (_utc_now(), tracking_id),
            )
            connection.commit()
            return changed.rowcount == 1

    def mark_cancelled(self, tracking_id: str) -> None:
        with self._lock, self._db_connect() as connection:
            connection.execute(
                "UPDATE install_tasks SET status = 6, phase = 'cancelled', error = NULL, updated_at = ? WHERE tracking_id = ?",
                (_utc_now(), tracking_id),
            )
            connection.commit()

    def delete_task(self, tracking_id: str) -> None:
        with self._lock, self._db_connect() as connection:
            connection.execute("DELETE FROM install_tasks WHERE tracking_id = ?", (tracking_id,))
            connection.commit()

    def delete_tasks_by_app_id(self, app_id: str, statuses: tuple[int, ...] | None = None) -> None:
        with self._lock, self._db_connect() as connection:
            if statuses:
                placeholders = ", ".join("?" for _ in statuses)
                connection.execute(
                    f"DELETE FROM install_tasks WHERE app_id = ? AND status IN ({placeholders})",
                    (app_id, *statuses),
                )
            else:
                connection.execute("DELETE FROM install_tasks WHERE app_id = ?", (app_id,))
            connection.commit()

    def has_task(self, tracking_id: str, statuses: tuple[int, ...] | None = None) -> bool:
        return self.get_task(tracking_id, statuses=statuses) is not None

    def get_task(self, tracking_id: str, statuses: tuple[int, ...] | None = None) -> dict[str, Any] | None:
        with self._lock, self._db_connect() as connection:
            query = "SELECT * FROM install_tasks WHERE tracking_id = ?"
            params: list[Any] = [tracking_id]
            if statuses:
                placeholders = ", ".join("?" for _ in statuses)
                query += f" AND status IN ({placeholders})"
                params.extend(statuses)
            row = connection.execute(query, params).fetchone()
            if row is None:
                return None
            return self._task_row_to_dict(connection, row)

    def list_tasks(self, statuses: tuple[int, ...]) -> list[tuple[str, dict[str, Any]]]:
        with self._lock, self._db_connect() as connection:
            placeholders = ", ".join("?" for _ in statuses)
            rows = connection.execute(
                f"SELECT * FROM install_tasks WHERE status IN ({placeholders}) ORDER BY created_at ASC",
                statuses,
            ).fetchall()
            return [(row["tracking_id"], self._task_row_to_dict(connection, row)) for row in rows]

    def list_tasks_readonly(self, statuses: tuple[int, ...], *, strict: bool = True) -> list[tuple[str, dict[str, Any]]]:
        if not self.database_file.is_file():
            if strict:
                raise FileNotFoundError(f"Install tracking database not found: {self.database_file}")
            return []
        try:
            with self._lock, self._readonly_connect() as connection:
                placeholders = ", ".join("?" for _ in statuses)
                rows = connection.execute(
                    f"SELECT * FROM install_tasks WHERE status IN ({placeholders}) ORDER BY created_at ASC",
                    statuses,
                ).fetchall()
                return [(row["tracking_id"], self._task_row_to_dict(connection, row)) for row in rows]
        except sqlite3.Error as exc:
            if strict:
                from src.core.exception import CustomException

                raise CustomException(
                    503, "Install State Unavailable", f"Install tracking database is unavailable or incompatible: {exc}"
                ) from exc
            return []

    def upsert_task_from_payload(self, tracking_id: str, payload: dict[str, Any]) -> None:
        self.create_task(
            app_id=payload.get("app_id", ""),
            app_name=payload.get("app_name"),
            tracking_id=tracking_id,
            reserved_ports=payload.get("reserved_ports") or [],
            status=int(payload.get("status", 3)),
            app_official=bool(payload.get("app_official", True)),
            error=payload.get("error"),
            logs=payload.get("logs") or [],
            updated_at=payload.get("updated_at"),
        )

    def _task_row_to_dict(self, connection: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
        stages = connection.execute(
            "SELECT id, stage_name, stage_order FROM install_stages WHERE tracking_id = ? ORDER BY stage_order ASC, id ASC",
            (row["tracking_id"],),
        ).fetchall()
        grouped_logs: list[dict[str, Any]] = []
        for stage_row in stages:
            log_rows = connection.execute(
                "SELECT message, raw_payload, level, created_at FROM install_stage_logs WHERE stage_id = ? ORDER BY entry_order ASC, id ASC",
                (stage_row["id"],),
            ).fetchall()
            grouped_logs.append(
                {
                    "title": stage_row["stage_name"],
                    "sub_logs": [self._decode_raw_payload(log_row) for log_row in log_rows],
                }
            )

        try:
            reserved_ports = set(json.loads(row["reserved_ports"] or "[]"))
        except json.JSONDecodeError:
            reserved_ports = set()

        return {
            "app_id": row["app_id"],
            "app_name": row["app_name"],
            "app_official": bool(row["app_official"]),
            "status": row["status"],
            "tracking_id": row["tracking_id"],
            "logs": grouped_logs,
            "reserved_ports": reserved_ports,
            "error": row["error"],
            # sqlite3.Row 的 `in` 测试的是值，不是列名，所以这里必须用 keys()。
            "phase": row["phase"] if "phase" in row.keys() else None,  # noqa: SIM118
            "cancel_requested": bool(row["cancel_requested"])
            if "cancel_requested" in row.keys()  # noqa: SIM118
            else False,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    # ── Custom Fields CRUD ──────────────────────────────────────────

    def get_custom_fields(self, app_id: str, *, readonly: bool = False) -> list[dict[str, Any]]:
        try:
            with self._lock, self._readonly_connect() if readonly else self._db_connect() as connection:
                rows = connection.execute(
                    "SELECT id, app_id, field_name, field_value, field_type, sort_order FROM app_custom_fields WHERE app_id = ? ORDER BY sort_order, id",
                    (app_id,),
                ).fetchall()
                return [dict(row) for row in rows]
        except sqlite3.Error as exc:
            from src.core.exception import CustomException

            raise CustomException(
                503, "Install State Unavailable", f"Custom field storage is unavailable or incompatible: {exc}"
            ) from exc

    def save_custom_fields(self, app_id: str, fields: list[dict[str, Any]]) -> list[dict[str, Any]]:
        with self._lock, self._db_connect() as connection:
            now = _utc_now()
            connection.execute("DELETE FROM app_custom_fields WHERE app_id = ?", (app_id,))
            for idx, field in enumerate(fields):
                connection.execute(
                    "INSERT INTO app_custom_fields (app_id, field_name, field_value, field_type, sort_order, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        app_id,
                        str(field.get("field_name", "")).strip(),
                        str(field.get("field_value", "")),
                        str(field.get("field_type", "text")),
                        idx,
                        now,
                        now,
                    ),
                )
            connection.commit()
        return self.get_custom_fields(app_id)


class InstallStateCollection:
    def __init__(self, store: InstallStateStore, statuses: tuple[int, ...]):
        self.store = store
        self.statuses = statuses

    def items(self) -> list[tuple[str, dict[str, Any]]]:
        return self.store.list_tasks(self.statuses)

    def values(self) -> list[dict[str, Any]]:
        return [item for _, item in self.items()]

    def get(self, tracking_id: str, default: Any = None) -> Any:
        item = self.store.get_task(tracking_id, statuses=self.statuses)
        return default if item is None else item

    def pop(self, tracking_id: str, default: Any = None) -> Any:
        item = self.get(tracking_id)
        if item is None:
            return default
        self.store.delete_task(tracking_id)
        return item

    def __contains__(self, tracking_id: str) -> bool:
        return self.store.has_task(tracking_id, statuses=self.statuses)

    def __getitem__(self, tracking_id: str) -> dict[str, Any]:
        item = self.get(tracking_id)
        if item is None:
            raise KeyError(tracking_id)
        return dict(item)

    def __setitem__(self, tracking_id: str, payload: dict[str, Any]) -> None:
        self.store.upsert_task_from_payload(tracking_id, payload)

    def __iter__(self):
        for key, _ in self.items():
            yield key

    def __len__(self) -> int:
        return len(self.items())


_install_state_store = InstallStateStore(initialize=False)
appInstalling = InstallStateCollection(_install_state_store, (3,))
appInstallingError = InstallStateCollection(_install_state_store, (4,))
appInstallingCancelled = InstallStateCollection(_install_state_store, (6,))


def configure_install_state_store(data_dir: str | None = None, *, initialize: bool = True) -> None:
    _install_state_store.reconfigure(data_dir, initialize=initialize)


def list_install_tasks_readonly(statuses: tuple[int, ...], *, strict: bool = True) -> list[tuple[str, dict[str, Any]]]:
    return _install_state_store.list_tasks_readonly(statuses, strict=strict)


def start_app_installation(app_id, app_name, app_uuid=None, reserved_ports=None):
    return _install_state_store.create_task(app_id, app_name, tracking_id=app_uuid, reserved_ports=reserved_ports, status=3)


def add_installing_logs(app_uuid, stage, log):
    _install_state_store.append_log(app_uuid, stage, log)


def remove_installation_logs(app_uuid):
    return None


def modify_app_information(app_uuid, error):
    _install_state_store.update_task_status(app_uuid, status=4, error=error)
    set_tracking_context(tracking_id=app_uuid, stage="error")
    logger.error(error)
    set_tracking_context()


def remove_app_installation(app_uuid):
    _install_state_store.delete_task(app_uuid)


def remove_app_from_errors(app_uuid):
    if app_uuid in appInstallingError:
        _install_state_store.delete_task(app_uuid)


def remove_app_from_errors_by_app_id(app_id):
    _install_state_store.delete_tasks_by_app_id(app_id, statuses=(4, 6))


def set_install_phase(app_uuid: str, phase: str) -> None:
    _install_state_store.set_phase(app_uuid, phase)


def request_install_cancel(app_id: str) -> str | None:
    return _install_state_store.request_cancel(app_id)


def install_cancel_requested(app_uuid: str) -> bool:
    return _install_state_store.is_cancel_requested(app_uuid)


def begin_install_deploy(app_uuid: str) -> bool:
    return _install_state_store.begin_deploy(app_uuid)


def mark_install_cancelled(app_uuid: str) -> None:
    _install_state_store.mark_cancelled(app_uuid)


def get_app_custom_fields(app_id: str, *, readonly: bool = False) -> list[dict[str, Any]]:
    return _install_state_store.get_custom_fields(app_id, readonly=readonly)


def save_app_custom_fields(app_id: str, fields: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return _install_state_store.save_custom_fields(app_id, fields)
