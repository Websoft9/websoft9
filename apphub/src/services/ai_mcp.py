from __future__ import annotations

import contextlib
import hmac
import os
import pwd
import secrets
import threading
from pathlib import Path
from typing import Any, Optional

from src.core.exception import CustomException
from src.services.ai_store import AiStore
from src.services.ai_tools import AiToolRegistry
from src.services.sqlite_store import resolve_data_root

AI_MCP_TOKEN_HEADER = "x-websoft9-ai-mcp-token"
AI_MCP_TOKEN_FILENAME = "ai-mcp-token"
_TOKEN_LOCK = threading.Lock()


def _mcp_error(code: str, status_code: int, message: str) -> CustomException:
    return CustomException(status_code=status_code, message=message, details=code, code=code)


def ai_mcp_token_path() -> Path:
    configured = str(os.getenv("WEBSOFT9_AI_MCP_TOKEN_FILE") or "").strip()
    if configured:
        return Path(configured)
    return resolve_data_root() / "config" / "apphub" / AI_MCP_TOKEN_FILENAME


def _chown_to_opencode_group(path: Path) -> None:
    try:
        account = pwd.getpwnam("opencode")
    except KeyError:
        return
    with contextlib.suppress(OSError):
        os.chown(path, 0, account.pw_gid)


def ensure_ai_mcp_token() -> str:
    path = ai_mcp_token_path()
    with _TOKEN_LOCK:
        try:
            existing = path.read_text(encoding="utf-8").strip()
        except OSError:
            existing = ""
        if existing:
            return existing
        path.parent.mkdir(parents=True, exist_ok=True)
        token = secrets.token_hex(32)
        temporary = path.with_name(f".{path.name}.tmp")
        temporary.write_text(token + "\n", encoding="utf-8")
        os.chmod(temporary, 0o640)
        _chown_to_opencode_group(temporary)
        os.replace(temporary, path)
        os.chmod(path, 0o640)
        _chown_to_opencode_group(path)
        return token


def verify_ai_mcp_token(candidate: Optional[str]) -> bool:
    expected = ensure_ai_mcp_token()
    if not candidate:
        return False
    return hmac.compare_digest(str(candidate), expected)


class AiMcpService:
    """Resolves the owner from an OpenCode session and executes platform tools."""

    def __init__(
        self,
        *,
        store: Optional[AiStore] = None,
        registry: Optional[AiToolRegistry] = None,
    ):
        self.store = store or AiStore()
        self.registry = registry or AiToolRegistry()

    def list_tools(self) -> list[dict[str, Any]]:
        return self.registry.list_tools()

    def resolve_session(self, opencode_session_id: str) -> dict[str, Any]:
        normalized = str(opencode_session_id or "").strip()
        if not normalized:
            raise _mcp_error("AI_SESSION_REQUIRED", 400, "AI Session Context Is Required")
        row = self.store.get_session_by_opencode_id(normalized)
        if row is None:
            raise _mcp_error("AI_SESSION_NOT_FOUND", 404, "AI Session Not Found")
        if not str(row.get("owner_id") or "").strip():
            raise _mcp_error("AI_SESSION_INVALID", 403, "AI Session Is Invalid")
        return row

    def _record_audit(
        self,
        session: dict[str, Any],
        *,
        event_type: str,
        tool_name: str,
        risk_level: str,
        status: str,
        summary: Optional[str] = None,
        decision: Optional[str] = None,
    ) -> None:
        with contextlib.suppress(Exception):
            self.store.record_audit(
                owner_id=str(session.get("owner_id") or ""),
                session_id=str(session.get("id") or "") or None,
                opencode_session_id=str(session.get("opencode_session_id") or "") or None,
                event_type=event_type,
                tool_name=tool_name,
                risk_level=risk_level,
                decision=decision,
                status=status,
                summary=summary,
            )

    def call_tool(
        self,
        *,
        opencode_session_id: str,
        tool_name: str,
        arguments: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        session = self.resolve_session(opencode_session_id)
        normalized_tool = str(tool_name or "").strip()
        if not normalized_tool:
            raise _mcp_error("AI_TOOL_NOT_FOUND", 404, "Tool Not Found")
        tool = self.registry.get_tool(normalized_tool)
        risk_level = tool.risk_level if tool is not None else "R0"
        try:
            result = self.registry.execute(
                normalized_tool,
                arguments,
                owner_id=str(session.get("owner_id") or ""),
                session_id=str(session.get("id") or ""),
            )
        except Exception as exc:
            self._record_audit(
                session,
                event_type="tool_call",
                tool_name=normalized_tool,
                risk_level=risk_level,
                status="failed",
                summary=str(getattr(exc, "code", None) or type(exc).__name__)[:120],
            )
            raise
        self._record_audit(
            session,
            event_type="tool_call",
            tool_name=normalized_tool,
            risk_level=risk_level,
            status="succeeded",
            summary="ok",
        )
        return {
            "ok": True,
            "tool": normalized_tool,
            "risk_level": risk_level,
            "result": result,
            "session_id": session.get("id"),
        }


__all__ = [
    "AI_MCP_TOKEN_HEADER",
    "AI_MCP_TOKEN_FILENAME",
    "AiMcpService",
    "ai_mcp_token_path",
    "ensure_ai_mcp_token",
    "verify_ai_mcp_token",
]
