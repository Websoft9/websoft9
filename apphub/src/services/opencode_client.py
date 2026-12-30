from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Iterator, Optional
from urllib.parse import quote

import requests

from src.services.sqlite_store import resolve_data_root

DEFAULT_OPENCODE_URL = "http://127.0.0.1:4197"
OPENCODE_EVENT_TIMEOUT = (5, 3600)


def _positive_limit(value: Any) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        return None
    return int(value)


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if isinstance(item, str) and str(item).strip()]


def _is_free_model(item: dict[str, Any]) -> bool:
    cost = item.get("cost")
    if not isinstance(cost, list) or not cost:
        return False
    seen_cost = False
    for entry in cost:
        if not isinstance(entry, dict):
            continue
        for key in ("input", "output"):
            value = entry.get(key)
            if isinstance(value, (int, float)):
                seen_cost = True
                if value > 0:
                    return False
        cache = entry.get("cache")
        if isinstance(cache, dict):
            for value in cache.values():
                if isinstance(value, (int, float)):
                    seen_cost = True
                    if value > 0:
                        return False
    return seen_cost


class OpenCodeUnavailable(Exception):
    """The internal OpenCode server cannot be reached or is not configured."""


class OpenCodeError(Exception):
    def __init__(self, status_code: int, message: str = "OpenCode request failed"):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


class OpenCodeClient:
    def __init__(
        self,
        *,
        base_url: Optional[str] = None,
        password_file: Optional[str | Path] = None,
        session: Optional[requests.Session] = None,
    ):
        self.base_url = (base_url or os.getenv("WEBSOFT9_OPENCODE_URL") or DEFAULT_OPENCODE_URL).rstrip("/")
        default_password_file = resolve_data_root() / "opencode" / "password"
        self.password_file = Path(
            password_file or os.getenv("WEBSOFT9_OPENCODE_PASSWORD_FILE") or default_password_file
        )
        self._session = session

    def _auth_password(self) -> str:
        try:
            password = self.password_file.read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise OpenCodeUnavailable("OpenCode service password is unavailable") from exc
        if not password:
            raise OpenCodeUnavailable("OpenCode service password is unavailable")
        return password

    def _request(self, method: str, path: str, *, timeout: float = 15, **kwargs: Any) -> requests.Response:
        auth = ("opencode", self._auth_password())
        url = f"{self.base_url}{path}"
        client = self._session or requests
        try:
            response = client.request(method, url, auth=auth, timeout=timeout, **kwargs)
        except requests.RequestException as exc:
            raise OpenCodeUnavailable(str(exc)) from exc
        if response.status_code >= 400:
            raise OpenCodeError(response.status_code, f"OpenCode returned HTTP {response.status_code}")
        return response

    def _json(self, method: str, path: str, *, timeout: float = 15, **kwargs: Any) -> dict[str, Any]:
        response = self._request(method, path, timeout=timeout, **kwargs)
        try:
            payload = response.json()
        except ValueError as exc:
            raise OpenCodeError(502, "OpenCode returned invalid JSON") from exc
        return payload if isinstance(payload, dict) else {}

    def _json_optional(self, method: str, path: str, *, timeout: float = 15, **kwargs: Any) -> dict[str, Any]:
        response = self._request(method, path, timeout=timeout, **kwargs)
        if not response.content:
            return {}
        try:
            payload = response.json()
        except ValueError:
            return {}
        return payload if isinstance(payload, dict) else {}

    def is_available(self) -> bool:
        try:
            self._request("GET", "/api/info", timeout=2)
        except (OpenCodeUnavailable, OpenCodeError):
            return False
        return True

    def list_models(self) -> list[dict[str, Any]]:
        payload = self._json("GET", "/api/model", timeout=20)
        models = payload.get("data") or []
        result: list[dict[str, Any]] = []
        for item in models:
            if not isinstance(item, dict):
                continue
            provider_id = str(item.get("providerID") or "").strip()
            model_id = str(item.get("id") or "").strip()
            if not provider_id or not model_id:
                continue
            if item.get("type") not in (None, "chat"):
                continue
            variants: list[str] = []
            raw_variants = item.get("variants")
            if isinstance(raw_variants, list):
                for raw_variant in raw_variants:
                    if not isinstance(raw_variant, dict):
                        continue
                    variant_id = str(raw_variant.get("id") or "").strip()
                    if variant_id and variant_id not in variants:
                        variants.append(variant_id)
            experimental = item.get("experimental")
            default_variant = (
                str(experimental.get("defaultVariant") or "").strip()
                if isinstance(experimental, dict)
                else ""
            )
            raw_limit = item.get("limit")
            limit = raw_limit if isinstance(raw_limit, dict) else {}
            raw_capabilities = item.get("capabilities")
            capabilities = raw_capabilities if isinstance(raw_capabilities, dict) else {}
            raw_time = item.get("time")
            time_info = raw_time if isinstance(raw_time, dict) else {}
            released_at = _positive_limit(time_info.get("released"))
            result.append(
                {
                    "provider_id": provider_id,
                    "id": model_id,
                    "name": str(item.get("name") or model_id),
                    "enabled": item.get("enabled") is not False,
                    "free": _is_free_model(item),
                    "variants": variants,
                    "default_variant": default_variant or None,
                    "limit": {
                        "context": _positive_limit(limit.get("context")),
                        "output": _positive_limit(limit.get("output")),
                    },
                    "capabilities": {
                        "tools": bool(capabilities.get("tools")),
                        "input": _string_list(capabilities.get("input")),
                        "output": _string_list(capabilities.get("output")),
                        "temperature": bool(capabilities.get("temperature")),
                    },
                    "released_at": released_at,
                }
            )
        result.sort(key=lambda item: (item["provider_id"], item["id"]))
        return result

    def get_default_model(self) -> Optional[dict[str, str]]:
        try:
            payload = self._json("GET", "/api/model/default", timeout=10)
        except OpenCodeError as exc:
            if exc.status_code == 404:
                return None
            raise
        data = payload.get("data")
        if not isinstance(data, dict):
            return None
        provider_id = str(data.get("providerID") or "").strip()
        model_id = str(data.get("id") or "").strip()
        if not provider_id or not model_id:
            return None
        return {"providerID": provider_id, "id": model_id}

    def list_providers(self) -> list[dict[str, Any]]:
        payload = self._json("GET", "/api/provider", timeout=10)
        data = payload.get("data")
        return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []

    def list_agents(self) -> list[dict[str, Any]]:
        payload = self._json("GET", "/api/agent", timeout=10)
        data = payload.get("data")
        return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []

    def list_skills(self) -> list[dict[str, Any]]:
        payload = self._json("GET", "/api/skill", timeout=10)
        data = payload.get("data")
        return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []

    def list_integrations(self) -> list[dict[str, Any]]:
        payload = self._json("GET", "/api/integration", timeout=20)
        data = payload.get("data")
        return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []

    def get_integration(self, integration_id: str) -> Optional[dict[str, Any]]:
        try:
            payload = self._json("GET", f"/api/integration/{quote(integration_id, safe='')}", timeout=10)
        except OpenCodeError as exc:
            if exc.status_code == 404:
                return None
            raise
        data = payload.get("data")
        return data if isinstance(data, dict) else None

    def list_credentials(self) -> list[dict[str, Any]]:
        payload = self._json("GET", "/api/credential", timeout=10)
        data = payload.get("data")
        return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []

    def delete_credential(self, credential_id: str) -> None:
        try:
            self._request("DELETE", f"/api/credential/{quote(credential_id, safe='')}", timeout=10)
        except OpenCodeError as exc:
            if exc.status_code != 404:
                raise

    def activate_credential(self, credential_id: str) -> None:
        self._request(
            "POST",
            f"/api/credential/{quote(credential_id, safe='')}/activate",
            timeout=10,
        )

    def connect_integration_key(
        self,
        integration_id: str,
        *,
        key: str,
        answer: Optional[dict[str, Any]] = None,
        label: Optional[str] = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"key": key}
        if answer:
            body["answer"] = answer
        if label:
            body["label"] = label
        payload = self._json_optional(
            "POST",
            f"/api/integration/{quote(integration_id, safe='')}/connect/key",
            timeout=20,
            json=body,
        )
        data = payload.get("data")
        return data if isinstance(data, dict) else {}

    def connect_integration_oauth(
        self,
        integration_id: str,
        *,
        method_id: str,
        answer: Optional[dict[str, Any]] = None,
        label: Optional[str] = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"methodID": method_id}
        if answer:
            body["answer"] = answer
        if label:
            body["label"] = label
        payload = self._json(
            "POST",
            f"/api/integration/{quote(integration_id, safe='')}/connect/oauth",
            timeout=20,
            json=body,
        )
        data = payload.get("data")
        return data if isinstance(data, dict) else {}

    def get_integration_oauth_attempt(self, integration_id: str, attempt_id: str) -> dict[str, Any]:
        payload = self._json(
            "GET",
            f"/api/integration/{quote(integration_id, safe='')}/connect/oauth/{quote(attempt_id, safe='')}",
            timeout=10,
        )
        data = payload.get("data")
        return data if isinstance(data, dict) else {}

    def complete_integration_oauth(self, integration_id: str, attempt_id: str, *, code: Optional[str] = None) -> None:
        body: dict[str, Any] = {}
        if code:
            body["code"] = code
        self._request(
            "POST",
            f"/api/integration/{quote(integration_id, safe='')}/connect/oauth/{quote(attempt_id, safe='')}/complete",
            timeout=30,
            json=body,
        )

    def cancel_integration_oauth(self, integration_id: str, attempt_id: str) -> None:
        try:
            self._request(
                "DELETE",
                f"/api/integration/{quote(integration_id, safe='')}/connect/oauth/{quote(attempt_id, safe='')}",
                timeout=10,
            )
        except OpenCodeError as exc:
            if exc.status_code != 404:
                raise

    def connect_integration_external(
        self,
        integration_id: str,
        *,
        method_id: str,
        answer: Optional[dict[str, Any]] = None,
        label: Optional[str] = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"methodID": method_id}
        if answer:
            body["answer"] = answer
        if label:
            body["label"] = label
        payload = self._json_optional(
            "POST",
            f"/api/integration/{quote(integration_id, safe='')}/connect/external",
            timeout=30,
            json=body,
        )
        data = payload.get("data")
        return data if isinstance(data, dict) else {}

    def connect_integration_command(
        self,
        integration_id: str,
        *,
        method_id: str,
        label: Optional[str] = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"methodID": method_id}
        if label:
            body["label"] = label
        payload = self._json(
            "POST",
            f"/api/integration/{quote(integration_id, safe='')}/connect/command",
            timeout=20,
            json=body,
        )
        data = payload.get("data")
        return data if isinstance(data, dict) else {}

    def get_integration_command_attempt(self, integration_id: str, attempt_id: str) -> dict[str, Any]:
        payload = self._json(
            "GET",
            f"/api/integration/{quote(integration_id, safe='')}/connect/command/{quote(attempt_id, safe='')}",
            timeout=10,
        )
        data = payload.get("data")
        return data if isinstance(data, dict) else {}

    def cancel_integration_command(self, integration_id: str, attempt_id: str) -> None:
        try:
            self._request(
                "DELETE",
                f"/api/integration/{quote(integration_id, safe='')}/connect/command/{quote(attempt_id, safe='')}",
                timeout=10,
            )
        except OpenCodeError as exc:
            if exc.status_code != 404:
                raise

    def create_session(
        self,
        *,
        title: str,
        agent: str,
        model: dict[str, str],
        metadata: dict[str, Any],
    ) -> dict[str, Any]:
        payload = self._json(
            "POST",
            "/api/session",
            json={
                "title": title,
                "agent": agent,
                "model": model,
                "metadata": metadata,
            },
        )
        data = payload.get("data")
        if not isinstance(data, dict) or not data.get("id"):
            raise OpenCodeError(502, "OpenCode did not return a session")
        return data

    def get_session(self, session_id: str) -> Optional[dict[str, Any]]:
        try:
            payload = self._json("GET", f"/api/session/{session_id}")
        except OpenCodeError as exc:
            if exc.status_code == 404:
                return None
            raise
        data = payload.get("data")
        return data if isinstance(data, dict) else None

    def delete_session(self, session_id: str) -> None:
        try:
            self._request("DELETE", f"/api/session/{session_id}", timeout=10)
        except OpenCodeError as exc:
            if exc.status_code != 404:
                raise

    def list_messages(self, session_id: str) -> list[dict[str, Any]]:
        payload = self._json("GET", f"/api/session/{session_id}/message", timeout=15)
        data = payload.get("data")
        return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []

    def send_synthetic(self, session_id: str, text: str, *, description: str) -> None:
        self._request(
            "POST",
            f"/api/session/{session_id}/synthetic",
            timeout=15,
            json={
                "text": text,
                "description": description,
                "resume": False,
            },
        )

    def send_prompt(
        self,
        session_id: str,
        text: str,
        *,
        files: Optional[list[dict[str, Any]]] = None,
    ) -> None:
        payload: dict[str, Any] = {"text": text}
        if files:
            payload["files"] = files
        self._request(
            "POST",
            f"/api/session/{session_id}/prompt",
            timeout=15,
            json=payload,
        )

    def switch_model(self, session_id: str, model: dict[str, str]) -> None:
        self._request(
            "POST",
            f"/api/session/{session_id}/model",
            timeout=10,
            json={"model": model},
        )

    def update_session_config(
        self,
        session_id: str,
        *,
        permissions: Optional[list[dict[str, str]]] = None,
        metadata: Optional[dict[str, Any]] = None,
    ) -> None:
        body: dict[str, Any] = {}
        if permissions is not None:
            body["permissions"] = permissions
        if metadata is not None:
            body["metadata"] = metadata
        if not body:
            return
        self._request(
            "PATCH",
            f"/api/session/{quote(session_id, safe='')}",
            timeout=10,
            json=body,
        )

    def list_session_permissions(self, session_id: str) -> list[dict[str, Any]]:
        payload = self._json(
            "GET",
            f"/api/session/{quote(session_id, safe='')}/permission",
            timeout=10,
        )
        data = payload.get("data")
        return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []

    def get_session_permission(self, session_id: str, request_id: str) -> Optional[dict[str, Any]]:
        try:
            payload = self._json(
                "GET",
                f"/api/session/{quote(session_id, safe='')}/permission/{quote(request_id, safe='')}",
                timeout=10,
            )
        except OpenCodeError as exc:
            if exc.status_code == 404:
                return None
            raise
        data = payload.get("data")
        return data if isinstance(data, dict) else None

    def reply_session_permission(
        self,
        session_id: str,
        request_id: str,
        decision: str,
        *,
        message: Optional[str] = None,
    ) -> None:
        body: dict[str, Any] = {"decision": decision}
        if message:
            body["message"] = message
        self._request(
            "POST",
            f"/api/session/{quote(session_id, safe='')}/permission/{quote(request_id, safe='')}/reply",
            timeout=15,
            json=body,
        )

    def revert_stage(self, session_id: str, message_id: str) -> None:
        self._request(
            "POST",
            f"/api/session/{session_id}/revert/stage",
            timeout=15,
            json={"messageID": message_id, "files": False},
        )

    def revert_clear(self, session_id: str) -> None:
        self._request("DELETE", f"/api/session/{session_id}/revert", timeout=10)

    def interrupt(self, session_id: str) -> None:
        self._request("POST", f"/api/session/{session_id}/interrupt", timeout=10)

    def open_event_stream(self) -> requests.Response:
        auth = ("opencode", self._auth_password())
        try:
            response = (self._session or requests).get(
                f"{self.base_url}/api/event",
                auth=auth,
                stream=True,
                timeout=OPENCODE_EVENT_TIMEOUT,
            )
        except requests.RequestException as exc:
            raise OpenCodeUnavailable(str(exc)) from exc
        if response.status_code >= 400:
            response.close()
            raise OpenCodeError(response.status_code, f"OpenCode event stream returned HTTP {response.status_code}")
        return response

    def reload_config(self) -> None:
        self._request("POST", "/api/location/reload", timeout=15)


def iter_sse_json(response: requests.Response) -> Iterator[dict[str, Any]]:
    """Yield JSON payloads from an SSE response, independent of chunk boundaries."""
    buffer = b""
    try:
        for chunk in response.iter_content(chunk_size=None):
            if not chunk:
                continue
            buffer += chunk
            while True:
                newline_index = buffer.find(b"\n")
                if newline_index < 0:
                    break
                raw_line = buffer[:newline_index]
                buffer = buffer[newline_index + 1 :]
                line = raw_line.rstrip(b"\r")
                if not line or line.startswith(b":"):
                    continue
                if not line.startswith(b"data:"):
                    continue
                payload = line[5:].strip()
                if not payload:
                    continue
                try:
                    decoded = json.loads(payload.decode("utf-8", errors="replace"))
                except ValueError:
                    continue
                if isinstance(decoded, dict):
                    yield decoded
    finally:
        response.close()


def map_opencode_error(error: Any) -> str:
    if isinstance(error, dict):
        error_type = str(error.get("type") or "").lower()
        status = error.get("status")
        if status == 429 or "free-limit" in error_type or "rate" in error_type:
            return "AI_PROVIDER_LIMIT"
        if status in (401, 403) or "auth" in error_type or "credential" in error_type:
            return "AI_PROVIDER_AUTH"
        if status == 504 or "timeout" in error_type:
            return "AI_TIMEOUT"
    return "AI_ERROR"


__all__ = [
    "OpenCodeClient",
    "OpenCodeError",
    "OpenCodeUnavailable",
    "iter_sse_json",
    "map_opencode_error",
]
