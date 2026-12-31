from __future__ import annotations

import re
from typing import Any, Optional

from src.services.ai_tools import AI_TOOL_SERVER_NAME, list_ai_tool_metadata

AI_PERMISSION_MODE_ASK = "ask"
AI_PERMISSION_MODE_AUTO = "auto"
VALID_AI_PERMISSION_MODES = {AI_PERMISSION_MODE_ASK, AI_PERMISSION_MODE_AUTO}
AI_PERMISSION_MODE_METADATA_KEY = "permission_mode"
_TOOL_ACTION_PATTERN = re.compile(r"[^A-Za-z0-9_-]")


def normalize_permission_mode(value: Any) -> str:
    normalized = str(value or AI_PERMISSION_MODE_ASK).strip().lower()
    return normalized if normalized in VALID_AI_PERMISSION_MODES else AI_PERMISSION_MODE_ASK


def is_valid_permission_mode(value: Any) -> bool:
    return str(value or "").strip().lower() in VALID_AI_PERMISSION_MODES


def tool_permission_action(tool_name: str) -> str:
    normalized = str(tool_name or "").strip()
    sanitized = _TOOL_ACTION_PATTERN.sub("_", normalized)
    return f"{AI_TOOL_SERVER_NAME}_{sanitized}"


def _tool_catalog() -> dict[str, dict[str, Any]]:
    return {tool_permission_action(str(tool.get("name") or "")): tool for tool in list_ai_tool_metadata()}


def build_session_permission_rules(mode: Any) -> list[dict[str, str]]:
    """Translate a conversation mode into an OpenCode session permission ruleset.

    Ask mode keeps every write tool behind an OpenCode approval request. Auto mode
    allows only low/medium-risk write tools for the current conversation; high-risk
    tools (R3) always require explicit approval.
    """
    normalized = normalize_permission_mode(mode)
    effect = "allow" if normalized == AI_PERMISSION_MODE_AUTO else "ask"
    return [
        {
            "action": tool_permission_action(str(tool.get("name") or "")),
            "resource": "*",
            "effect": effect,
        }
        for tool in list_ai_tool_metadata()
        if not tool.get("read_only") and str(tool.get("risk_level") or "") in {"R1", "R2"}
    ]


def with_permission_mode_metadata(metadata: Any, mode: Any) -> dict[str, Any]:
    current = dict(metadata) if isinstance(metadata, dict) else {}
    websoft9 = current.get("websoft9")
    websoft9_meta = dict(websoft9) if isinstance(websoft9, dict) else {}
    websoft9_meta[AI_PERMISSION_MODE_METADATA_KEY] = normalize_permission_mode(mode)
    current["websoft9"] = websoft9_meta
    return current


def permission_mode_from_session(session: Optional[dict[str, Any]]) -> str:
    metadata = session.get("metadata") if isinstance(session, dict) else None
    websoft9 = metadata.get("websoft9") if isinstance(metadata, dict) else None
    if isinstance(websoft9, dict):
        raw_mode = websoft9.get(AI_PERMISSION_MODE_METADATA_KEY)
        if is_valid_permission_mode(raw_mode):
            return normalize_permission_mode(raw_mode)
    return AI_PERMISSION_MODE_ASK


def normalize_permission_rules(value: Any) -> list[dict[str, str]]:
    rules: list[dict[str, str]] = []
    if not isinstance(value, list):
        return rules
    for item in value:
        if not isinstance(item, dict):
            continue
        action = str(item.get("action") or "").strip()
        resource = str(item.get("resource") or "").strip()
        effect = str(item.get("effect") or "").strip().lower()
        if not action or not resource or effect not in {"allow", "deny", "ask"}:
            continue
        rules.append({"action": action, "resource": resource, "effect": effect})
    return rules


def append_session_allow_rule(rules: Any, action: str) -> list[dict[str, str]]:
    normalized_action = str(action or "").strip()
    current = normalize_permission_rules(rules)
    if not normalized_action:
        return current
    current = [rule for rule in current if not (rule["action"] == normalized_action and rule["resource"] == "*")]
    current.append({"action": normalized_action, "resource": "*", "effect": "allow"})
    return current


def public_permission_request(request: dict[str, Any], *, session_id: str) -> dict[str, Any]:
    action = str(request.get("action") or "").strip()
    tool = _tool_catalog().get(action)
    metadata = request.get("metadata")
    metadata_dict = metadata if isinstance(metadata, dict) else {}
    raw_input = metadata_dict.get("input")
    input_data = raw_input if isinstance(raw_input, dict) else {}
    resources = request.get("resources")
    source = request.get("source")
    if tool:
        tool_name = str(tool.get("name") or action)
        risk_level = str(tool.get("risk_level") or "") or None
    else:
        tool_name = action
        risk_level = None
    return {
        "id": str(request.get("id") or ""),
        "session_id": session_id,
        "action": action,
        "tool_name": tool_name,
        "risk_level": risk_level,
        "resources": [str(item) for item in resources] if isinstance(resources, list) else [],
        "input": input_data,
        "source": source if isinstance(source, dict) else None,
        "message": str(request.get("message") or "").strip() or None,
    }


__all__ = [
    "AI_PERMISSION_MODE_ASK",
    "AI_PERMISSION_MODE_AUTO",
    "AI_PERMISSION_MODE_METADATA_KEY",
    "VALID_AI_PERMISSION_MODES",
    "append_session_allow_rule",
    "build_session_permission_rules",
    "is_valid_permission_mode",
    "normalize_permission_mode",
    "normalize_permission_rules",
    "permission_mode_from_session",
    "public_permission_request",
    "tool_permission_action",
    "with_permission_mode_metadata",
]
