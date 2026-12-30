from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from src.services.sqlite_store import SqliteStore, resolve_data_root

AI_SCOPE_GLOBAL = "global"
AI_SCOPE_APPSTORE = "appstore"
AI_SCOPE_MYAPPS = "myapps"
VALID_AI_SCOPES = {AI_SCOPE_GLOBAL, AI_SCOPE_APPSTORE, AI_SCOPE_MYAPPS}
DEFAULT_AI_SESSION_TITLE = "New chat"

_AI_SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_sessions (
    id TEXT PRIMARY KEY,
    opencode_session_id TEXT NOT NULL UNIQUE,
    owner_id TEXT NOT NULL,
    agent_id TEXT NOT NULL DEFAULT 'websoft9',
    scope TEXT NOT NULL,
    endpoint_id INTEGER,
    app_id TEXT,
    title TEXT NOT NULL,
    pinned INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ai_sessions_owner_updated
    ON ai_sessions(owner_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_ai_sessions_owner_scope
    ON ai_sessions(owner_id, scope, updated_at DESC);

CREATE TABLE IF NOT EXISTS ai_model_preferences (
    model_key TEXT PRIMARY KEY,
    enabled INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS ai_model_agent_preferences (
    agent_id TEXT NOT NULL,
    model_key TEXT NOT NULL,
    enabled INTEGER NOT NULL,
    PRIMARY KEY (agent_id, model_key)
);

CREATE TABLE IF NOT EXISTS ai_audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id TEXT NOT NULL,
    session_id TEXT,
    opencode_session_id TEXT,
    event_type TEXT NOT NULL,
    tool_name TEXT,
    risk_level TEXT,
    decision TEXT,
    status TEXT NOT NULL,
    summary TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ai_audit_log_owner_created
    ON ai_audit_log(owner_id, created_at DESC);
"""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _public_session(row: dict[str, Any] | Any) -> dict[str, Any]:
    data = dict(row)
    return {
        "id": data.get("id"),
        "agent_id": data.get("agent_id") or "websoft9",
        "scope": data.get("scope"),
        "endpoint_id": data.get("endpoint_id"),
        "app_id": data.get("app_id"),
        "title": data.get("title") or DEFAULT_AI_SESSION_TITLE,
        "pinned": bool(data.get("pinned")),
        "created_at": data.get("created_at"),
        "updated_at": data.get("updated_at"),
    }


class AiStore(SqliteStore):
    """Stores only settings and Websoft9 ownership metadata for AI sessions.

    Conversation messages remain in OpenCode's own SQLite database.
    """

    def __init__(self, database_file: Optional[str | Path] = None):
        path = Path(database_file) if database_file else resolve_data_root() / "config" / "apphub" / "ai-assistant.sqlite"
        super().__init__(
            path,
            schema_version=9,
            schema=_AI_SCHEMA,
            migrations={
                2: "ALTER TABLE ai_sessions ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0;",
                3: "DROP TABLE IF EXISTS ai_settings;",
                4: (
                    "CREATE TABLE IF NOT EXISTS ai_model_preferences ("
                    "model_key TEXT PRIMARY KEY, enabled INTEGER NOT NULL);"
                ),
                5: (
                    "ALTER TABLE ai_sessions ADD COLUMN agent_id TEXT NOT NULL DEFAULT 'websoft9';"
                    "CREATE INDEX IF NOT EXISTS idx_ai_sessions_owner_agent_updated "
                    "ON ai_sessions(owner_id, agent_id, updated_at DESC);"
                    "CREATE TABLE IF NOT EXISTS ai_model_agent_preferences ("
                    "agent_id TEXT NOT NULL, model_key TEXT NOT NULL, enabled INTEGER NOT NULL, "
                    "PRIMARY KEY (agent_id, model_key));"
                    "INSERT OR IGNORE INTO ai_model_agent_preferences (agent_id, model_key, enabled) "
                    "SELECT 'websoft9', model_key, enabled FROM ai_model_preferences;"
                ),
                8: (
                    "DROP TABLE IF EXISTS ai_pending_actions;"
                    "DROP TABLE IF EXISTS ai_action_audit;"
                ),
                9: (
                    "CREATE TABLE IF NOT EXISTS ai_audit_log ("
                    "id INTEGER PRIMARY KEY AUTOINCREMENT,"
                    "owner_id TEXT NOT NULL,"
                    "session_id TEXT,"
                    "opencode_session_id TEXT,"
                    "event_type TEXT NOT NULL,"
                    "tool_name TEXT,"
                    "risk_level TEXT,"
                    "decision TEXT,"
                    "status TEXT NOT NULL,"
                    "summary TEXT,"
                    "created_at TEXT NOT NULL);"
                    "CREATE INDEX IF NOT EXISTS idx_ai_audit_log_owner_created "
                    "ON ai_audit_log(owner_id, created_at DESC);"
                ),
            },
        )
        self.initialize()
        self.execute(
            "CREATE INDEX IF NOT EXISTS idx_ai_sessions_owner_agent_updated "
            "ON ai_sessions(owner_id, agent_id, updated_at DESC)"
        )

    @staticmethod
    def model_key(provider_id: str, model_id: str) -> str:
        return f"{provider_id}/{model_id}"

    def get_model_visibility(self, agent_id: str = "websoft9") -> dict[str, bool]:
        rows = self.query_all(
            "SELECT model_key, enabled FROM ai_model_agent_preferences WHERE agent_id = ?",
            (agent_id,),
        )
        return {str(row["model_key"]): bool(row["enabled"]) for row in rows}

    def set_model_enabled(self, agent_id: str, provider_id: str, model_id: str, enabled: bool) -> None:
        self.execute(
            """
            INSERT INTO ai_model_agent_preferences (agent_id, model_key, enabled) VALUES (?, ?, ?)
            ON CONFLICT(agent_id, model_key) DO UPDATE SET enabled = excluded.enabled
            """,
            (agent_id, self.model_key(provider_id, model_id), 1 if enabled else 0),
        )

    def set_models_enabled(self, agent_id: str, provider_id: str, model_ids: list[str], enabled: bool) -> None:
        if not model_ids:
            return
        with self.transaction() as connection:
            for model_id in model_ids:
                connection.execute(
                    """
                    INSERT INTO ai_model_agent_preferences (agent_id, model_key, enabled) VALUES (?, ?, ?)
                    ON CONFLICT(agent_id, model_key) DO UPDATE SET enabled = excluded.enabled
                    """,
                    (agent_id, self.model_key(provider_id, model_id), 1 if enabled else 0),
                )

    def clear_model_visibility(self, provider_id: str, model_ids: Optional[list[str]] = None) -> None:
        if model_ids is None:
            self.execute(
                "DELETE FROM ai_model_agent_preferences WHERE model_key LIKE ?",
                (f"{provider_id}/%",),
            )
            return
        if not model_ids:
            return
        with self.transaction() as connection:
            for model_id in model_ids:
                connection.execute(
                    "DELETE FROM ai_model_agent_preferences WHERE model_key = ?",
                    (self.model_key(provider_id, model_id),),
                )

    def create_session(
        self,
        *,
        opencode_session_id: str,
        owner_id: str,
        agent_id: str = "websoft9",
        scope: str,
        endpoint_id: Optional[int],
        app_id: Optional[str],
        title: str,
    ) -> dict[str, Any]:
        session_id = f"ais_{uuid.uuid4().hex}"
        now = _utc_now()
        self.execute(
            """
            INSERT INTO ai_sessions
                (id, opencode_session_id, owner_id, agent_id, scope, endpoint_id, app_id, title, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                opencode_session_id,
                owner_id,
                agent_id or "websoft9",
                scope,
                endpoint_id,
                app_id,
                title or DEFAULT_AI_SESSION_TITLE,
                now,
                now,
            ),
        )
        row = self.get_session(session_id, owner_id=owner_id)
        if row is None:
            raise RuntimeError("AI session was not persisted")
        return row

    def get_session(self, session_id: str, *, owner_id: Optional[str] = None) -> Optional[dict[str, Any]]:
        params: list[Any] = [session_id]
        sql = "SELECT * FROM ai_sessions WHERE id = ?"
        if owner_id is not None:
            sql += " AND owner_id = ?"
            params.append(owner_id)
        row = self.query_one(sql, params)
        return dict(row) if row is not None else None

    def get_session_by_opencode_id(self, opencode_session_id: str) -> Optional[dict[str, Any]]:
        row = self.query_one(
            "SELECT * FROM ai_sessions WHERE opencode_session_id = ?",
            (str(opencode_session_id or "").strip(),),
        )
        return dict(row) if row is not None else None

    def list_sessions(
        self,
        owner_id: str,
        *,
        agent_id: Optional[str] = None,
        scope: Optional[str] = None,
        app_id: Optional[str] = None,
        endpoint_id: Optional[int] = None,
        limit: int = 30,
    ) -> list[dict[str, Any]]:
        clauses = ["owner_id = ?"]
        params: list[Any] = [owner_id]
        if agent_id:
            clauses.append("agent_id = ?")
            params.append(agent_id)
        if scope:
            clauses.append("scope = ?")
            params.append(scope)
        if app_id:
            clauses.append("app_id = ?")
            params.append(app_id)
        if endpoint_id is not None:
            clauses.append("endpoint_id = ?")
            params.append(endpoint_id)
        if scope == AI_SCOPE_MYAPPS and not app_id and endpoint_id is None:
            clauses.append("app_id IS NULL")
            clauses.append("endpoint_id IS NULL")
        safe_limit = max(1, min(int(limit or 30), 100))
        params.append(safe_limit)
        rows = self.query_all(
            f"SELECT * FROM ai_sessions WHERE {' AND '.join(clauses)} ORDER BY pinned DESC, updated_at DESC LIMIT ?",
            params,
        )
        return [dict(row) for row in rows]

    def update_session(
        self,
        session_id: str,
        owner_id: str,
        *,
        title: Optional[str] = None,
        pinned: Optional[bool] = None,
    ) -> Optional[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if title is not None:
            clauses.append("title = ?")
            params.append(title)
        if pinned is not None:
            clauses.append("pinned = ?")
            params.append(1 if pinned else 0)
        if clauses:
            params.extend([session_id, owner_id])
            self.execute(
                f"UPDATE ai_sessions SET {', '.join(clauses)} WHERE id = ? AND owner_id = ?",
                params,
            )
        return self.get_session(session_id, owner_id=owner_id)

    def touch_session(self, session_id: str, owner_id: str, *, title: Optional[str] = None) -> None:
        now = _utc_now()
        if title:
            self.execute(
                "UPDATE ai_sessions SET updated_at = ?, title = ? WHERE id = ? AND owner_id = ?",
                (now, title, session_id, owner_id),
            )
            return
        self.execute(
            "UPDATE ai_sessions SET updated_at = ? WHERE id = ? AND owner_id = ?",
            (now, session_id, owner_id),
        )

    def delete_session(self, session_id: str, owner_id: str) -> bool:
        return self.execute(
            "DELETE FROM ai_sessions WHERE id = ? AND owner_id = ?",
            (session_id, owner_id),
        ) > 0

    def record_audit(
        self,
        *,
        owner_id: str,
        event_type: str,
        status: str,
        session_id: Optional[str] = None,
        opencode_session_id: Optional[str] = None,
        tool_name: Optional[str] = None,
        risk_level: Optional[str] = None,
        decision: Optional[str] = None,
        summary: Optional[str] = None,
    ) -> None:
        self.execute(
            """
            INSERT INTO ai_audit_log
                (owner_id, session_id, opencode_session_id, event_type, tool_name, risk_level,
                 decision, status, summary, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(owner_id or ""),
                session_id,
                opencode_session_id,
                str(event_type or "unknown"),
                tool_name,
                risk_level,
                decision,
                str(status or "unknown"),
                summary,
                _utc_now(),
            ),
        )

    def list_audit_entries(self, owner_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit or 50), 200))
        rows = self.query_all(
            "SELECT * FROM ai_audit_log WHERE owner_id = ? ORDER BY id DESC LIMIT ?",
            (owner_id, safe_limit),
        )
        return [dict(row) for row in rows]

__all__ = [
    "AI_SCOPE_APPSTORE",
    "AI_SCOPE_GLOBAL",
    "AI_SCOPE_MYAPPS",
    "VALID_AI_SCOPES",
    "DEFAULT_AI_SESSION_TITLE",
    "AiStore",
    "_public_session",
]
