from __future__ import annotations

import contextlib
import re
from typing import Any, Optional

from src.cli.cli_output import mask_sensitive_text
from src.core.exception import CustomException
from src.core.logger import logger
from src.services.platform_data_provider import PlatformDataProvider

_APP_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_IPV4_PATTERN = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_SAFE_LOCALES = {"en", "zh"}
MAX_TEXT_LENGTH = 400
MAX_LIST_ITEMS = 20
MAX_LOG_ITEMS = 50
MAX_LOG_TEXT_LENGTH = 500
MAX_LOG_TOTAL_BYTES = 16 * 1024
PLATFORM_SERVICE_KEYS = {
    "platform-gateway",
    "apphub-api",
    "gitea",
    "portainer",
    "nginx-proxy-manager",
}
PLATFORM_LOG_SOURCES = {"runtime", "service"}
PLATFORM_LOG_LEVELS = {"info", "warning", "error"}
PLATFORM_LOG_TIME_RANGES = {"15m", "1h", "6h", "24h", "7d"}
_LOG_LEVEL_MAP = {
    "inf": "info",
    "info": "info",
    "wrn": "warning",
    "warning": "warning",
    "err": "error",
    "error": "error",
    "ftl": "fatal",
    "fatal": "fatal",
}


def _ai_context_error(code: str, status_code: int, message: str) -> CustomException:
    return CustomException(status_code=status_code, message=message, details=code, code=code)


def _clean_text(value: Any, *, limit: int = MAX_TEXT_LENGTH) -> str:
    if value is None:
        return ""
    text = mask_sensitive_text(str(value))
    text = _IPV4_PATTERN.sub("[ip]", text)
    text = " ".join(text.split())
    return text[:limit]


def _clean_optional_text(value: Any, *, limit: int = MAX_TEXT_LENGTH) -> Optional[str]:
    text = _clean_text(value, limit=limit)
    return text or None


def _safe_status(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            "code": value.get("code"),
            "name": _clean_optional_text(value.get("name"), limit=80),
        }
    if isinstance(value, str):
        return _clean_text(value, limit=80)
    return value


_RUNTIME_STATUS_CODES = {"active": 1, "inactive": 2, "error": 4}


def _runtime_status(value: Any, fallback: Any) -> Any:
    name = _clean_optional_text(value, limit=20)
    if name in _RUNTIME_STATUS_CODES:
        return {"code": _RUNTIME_STATUS_CODES[name], "name": name}
    return _safe_status(fallback)


def _safe_port_number(value: Any) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if 1 <= value <= 65535 else None


def _safe_ports(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    result: list[dict[str, Any]] = []
    seen: set[tuple[Optional[int], Optional[int], str]] = set()
    for item in value[:20]:
        if not isinstance(item, dict):
            continue
        public_port = _safe_port_number(item.get("public_port"))
        private_port = _safe_port_number(item.get("private_port"))
        if public_port is None and private_port is None:
            continue
        protocol = (_clean_optional_text(item.get("protocol"), limit=10) or "tcp").lower()
        key = (public_port, private_port, protocol)
        if key in seen:
            continue
        seen.add(key)
        entry: dict[str, Any] = {"protocol": protocol}
        if private_port is not None:
            entry["private_port"] = private_port
        if public_port is not None:
            entry["public_port"] = public_port
        result.append(entry)
    return result


def _normalize_log_level(value: Any) -> Optional[str]:
    raw = _clean_optional_text(value, limit=20)
    if not raw:
        return None
    return _LOG_LEVEL_MAP.get(raw.lower(), raw[:20])


def _clean_platform_services(data: dict[str, Any]) -> list[dict[str, Any]]:
    services: list[dict[str, Any]] = []
    for item in (data.get("services") or [])[:MAX_LIST_ITEMS]:
        if not isinstance(item, dict):
            continue
        indicators: list[dict[str, Any]] = []
        for indicator in (item.get("indicators") or [])[:10]:
            if not isinstance(indicator, dict):
                continue
            indicators.append(
                {
                    "key": _clean_optional_text(indicator.get("key"), limit=60),
                    "status": _clean_optional_text(indicator.get("status"), limit=40),
                    "value": _clean_optional_text(indicator.get("value"), limit=240),
                    "detail": _clean_optional_text(indicator.get("detail"), limit=240),
                }
            )
        services.append(
            {
                "key": _clean_optional_text(item.get("key"), limit=80),
                "label": _clean_optional_text(item.get("label"), limit=120),
                "description": _clean_optional_text(item.get("description"), limit=200),
                "runtime_state": _clean_optional_text(item.get("runtime_state"), limit=40),
                "runtime_detail": _clean_optional_text(item.get("runtime_detail"), limit=200),
                "health_state": _clean_optional_text(item.get("health_state"), limit=40),
                "updated_at": _clean_optional_text(item.get("updated_at"), limit=40),
                "indicators": indicators,
            }
        )
    return services


def _clean_platform_logs(data: dict[str, Any], *, limit: int) -> tuple[list[dict[str, Any]], bool]:
    entries: list[dict[str, Any]] = []
    truncated = bool(data.get("truncated", False))
    used_bytes = 0
    for item in data.get("entries") or []:
        if not isinstance(item, dict):
            continue
        message = _clean_text(item.get("message"), limit=MAX_LOG_TEXT_LENGTH)
        if not message:
            continue
        entry = {
            "timestamp": _clean_optional_text(item.get("timestamp"), limit=40),
            "level": _normalize_log_level(item.get("level")),
            "source": _clean_optional_text(item.get("source"), limit=80),
            "message": message,
        }
        entry_bytes = len(message.encode("utf-8")) + 96
        if used_bytes + entry_bytes > MAX_LOG_TOTAL_BYTES or len(entries) >= limit:
            truncated = True
            break
        entries.append(entry)
        used_bytes += entry_bytes
    return entries, truncated


def _clean_string_list(value: Any, *, limit: int = 20, item_limit: int = 120) -> list[str]:
    if not isinstance(value, list):
        return []
    result: list[str] = []
    for item in value[:limit]:
        cleaned = _clean_optional_text(item, limit=item_limit)
        if cleaned and cleaned not in result:
            result.append(cleaned)
    return result


def _clean_app_databases(data: dict[str, Any]) -> list[dict[str, Any]]:
    components: list[dict[str, Any]] = []
    for item in (data.get("components") or [])[:MAX_LIST_ITEMS]:
        if not isinstance(item, dict):
            continue
        tools: list[dict[str, Optional[str]]] = []
        for tool in (item.get("tools") or [])[:10]:
            if not isinstance(tool, dict):
                continue
            tools.append(
                {
                    "label": _clean_optional_text(tool.get("label"), limit=80),
                    "app_key": _clean_optional_text(tool.get("app_key"), limit=80),
                }
            )
        port = _safe_port_number(item.get("port"))
        components.append(
            {
                "id": _clean_optional_text(item.get("id"), limit=80),
                "driver": _clean_optional_text(item.get("driver"), limit=40),
                "service": _clean_optional_text(item.get("service"), limit=80),
                "mode": _clean_optional_text(item.get("mode"), limit=20),
                "host": _clean_optional_text(item.get("host"), limit=120),
                "port": port,
                "names": _clean_string_list(item.get("names"), limit=20, item_limit=120),
                "auth": _clean_optional_text(item.get("auth"), limit=20),
                "tools": tools,
                "unknown_fields": _clean_string_list(item.get("unknown_fields"), limit=10, item_limit=80),
            }
        )
    return components


def _clean_app_access(data: dict[str, Any]) -> dict[str, Any]:
    raw_profile = data.get("profile")
    profile_raw: dict[str, Any] = raw_profile if isinstance(raw_profile, dict) else {}
    profile = {
        "enabled": bool(profile_raw.get("enabled", False)),
        "default_scheme": _clean_optional_text(profile_raw.get("default_scheme"), limit=20),
        "forward_scheme": _clean_optional_text(profile_raw.get("forward_scheme"), limit=20),
        "require_https": bool(profile_raw.get("require_https", False)),
    }

    entries: list[dict[str, Any]] = []
    seen_entries: set[tuple[Optional[str], Optional[str], Optional[str]]] = set()
    for item in (data.get("service_entries") or [])[:MAX_LIST_ITEMS]:
        if not isinstance(item, dict):
            continue
        role = _clean_optional_text(item.get("role"), limit=40)
        url = _clean_optional_text(item.get("url"), limit=300)
        direct_url = _clean_optional_text(item.get("direct_url"), limit=300)
        key = (role, url, direct_url)
        if key in seen_entries or not any(key):
            continue
        seen_entries.add(key)
        entry = {"role": role, "url": url}
        if direct_url:
            entry["direct_url"] = direct_url
        entries.append(entry)

    services: list[dict[str, Any]] = []
    for group in (data.get("service_groups") or [])[:MAX_LIST_ITEMS]:
        if not isinstance(group, dict):
            continue
        services.append(
            {
                "service": _clean_optional_text(group.get("service"), limit=80),
                "protocol": _clean_optional_text(group.get("protocol"), limit=10) or "tcp",
                "container_port": _safe_port_number(group.get("container_port")),
                "mapped_port": _safe_port_number(group.get("mapped_port")),
                "roles": _clean_string_list(group.get("roles"), limit=10, item_limit=40),
                "primary_domain": _clean_optional_text(group.get("primary_domain"), limit=255),
                "external_address": _clean_optional_text(group.get("external_address"), limit=300),
                "internal_address": _clean_optional_text(group.get("internal_address"), limit=300),
                "usage": _clean_optional_text(group.get("usage"), limit=80),
            }
        )

    domains: list[dict[str, Any]] = []
    for host in (data.get("proxy_hosts") or [])[:MAX_LIST_ITEMS]:
        if not isinstance(host, dict):
            continue
        domain_names = _clean_string_list(host.get("domain_names"), limit=20, item_limit=255)
        if not domain_names:
            continue
        domains.append(
            {
                "domain_names": domain_names,
                "forward_scheme": _clean_optional_text(host.get("forward_scheme"), limit=20),
                "forward_host": _clean_optional_text(host.get("forward_host"), limit=120),
                "forward_port": _safe_port_number(host.get("forward_port")),
                "ssl_forced": bool(host.get("ssl_forced", False)),
            }
        )

    return {
        "profile": profile,
        "requires_definition": bool(data.get("requires_definition", False)),
        "entries": entries,
        "services": services,
        "domains": domains,
    }


def _clean_app_volumes(data: dict[str, Any]) -> list[dict[str, Any]]:
    volumes: list[dict[str, Any]] = []
    for item in (data.get("items") or [])[:MAX_LIST_ITEMS]:
        if not isinstance(item, dict):
            continue
        name = _clean_optional_text(item.get("Name") or item.get("name"), limit=160)
        if not name:
            continue
        volumes.append(
            {
                "name": name,
                "driver": _clean_optional_text(item.get("Driver") or item.get("driver"), limit=40),
                "scope": _clean_optional_text(item.get("Scope") or item.get("scope"), limit=20),
                "created_at": _clean_optional_text(item.get("CreatedAt") or item.get("created_at"), limit=60),
            }
        )
    return volumes


def _clean_settings_summary(data: dict[str, Any]) -> list[dict[str, Any]]:
    groups: list[dict[str, Any]] = []
    for group in (data.get("groups") or [])[:20]:
        if not isinstance(group, dict):
            continue
        items: list[dict[str, Any]] = []
        for item in (group.get("items") or [])[:50]:
            if not isinstance(item, dict):
                continue
            if item.get("sensitive") is True or item.get("masked") is True:
                continue
            key = _clean_optional_text(item.get("key"), limit=80)
            if not key:
                continue
            items.append(
                {
                    "group": _clean_optional_text(item.get("group"), limit=80),
                    "key": key,
                    "value": _clean_optional_text(item.get("value"), limit=240),
                }
            )
        groups.append(
            {
                "id": _clean_optional_text(group.get("id"), limit=80),
                "items": items,
            }
        )
    return groups


def _clean_upgrade_status(data: dict[str, Any]) -> dict[str, Any]:
    return {
        "state": _clean_optional_text(data.get("state"), limit=40),
        "current_version": _clean_optional_text(data.get("current_version"), limit=40),
        "target_version": _clean_optional_text(data.get("target_version"), limit=40),
        "channel": _clean_optional_text(data.get("channel"), limit=40),
        "phase": _clean_optional_text(data.get("phase"), limit=40),
        "detail": _clean_optional_text(data.get("detail"), limit=300),
        "reason": _clean_optional_text(data.get("reason"), limit=300),
        "last_failure": _clean_optional_text(data.get("last_failure"), limit=300),
        "updated_at": _clean_optional_text(data.get("updated_at"), limit=60),
    }


def _clean_scheduled_task(item: Any) -> Optional[dict[str, Any]]:
    if not isinstance(item, dict):
        return None
    return {
        "task_id": _clean_optional_text(item.get("task_id"), limit=80),
        "name": _clean_optional_text(item.get("name"), limit=160),
        "target": _clean_optional_text(item.get("target"), limit=30),
        "schedule": _clean_optional_text(item.get("schedule"), limit=80),
        "timezone": _clean_optional_text(item.get("timezone"), limit=64),
        "enabled": bool(item.get("enabled", False)),
        "last_run_at": _clean_optional_text(item.get("last_run_at"), limit=60),
        "last_status": _clean_optional_text(item.get("last_status"), limit=40),
        "next_run_at": _clean_optional_text(item.get("next_run_at"), limit=60),
        "origin": _clean_optional_text(item.get("origin"), limit=20),
        "subject_app": _clean_optional_text(item.get("subject_app"), limit=120),
        "subject_version": _clean_optional_text(item.get("subject_version"), limit=80),
    }


def _clean_backups(data: dict[str, Any], *, limit: int) -> tuple[list[dict[str, Any]], int]:
    items: list[dict[str, Any]] = []
    for snapshot in data.get("items") or []:
        if not isinstance(snapshot, dict):
            continue
        raw_summary = snapshot.get("summary")
        summary: dict[str, Any] = raw_summary if isinstance(raw_summary, dict) else {}
        entry: dict[str, Any] = {
            "snapshot_id": _clean_optional_text(snapshot.get("short_id") or snapshot.get("id"), limit=64),
            "time": _clean_optional_text(snapshot.get("time"), limit=60),
            "tags": _clean_string_list(snapshot.get("tags"), limit=10, item_limit=80),
        }
        for key in ("files_new", "files_changed", "total_files_processed", "total_bytes_processed", "data_added"):
            value = summary.get(key)
            if isinstance(value, int) and not isinstance(value, bool):
                entry[key] = value
        items.append(entry)
    items.sort(key=lambda item: str(item.get("time") or ""), reverse=True)
    total = len(items)
    return items[:limit], total


class AiContextBuilder:
    """Builds a small, sanitized read-only context snapshot from platform services."""

    def __init__(self, *, provider: Optional[Any] = None):
        self.provider = provider or PlatformDataProvider()

    def _read_provider(self, method_name: str, *args: Any, **kwargs: Any) -> dict[str, Any]:
        method = getattr(self.provider, method_name)
        try:
            data = method(*args, **kwargs)
        except CustomException as exc:
            detail_text = str(getattr(exc, "details", "")).lower()
            if getattr(exc, "status_code", None) == 404 or "not found" in detail_text or "not_found" in detail_text:
                raise _ai_context_error("AI_INVALID_APP", 404, "Application Not Found") from exc
            logger.warning("AI context provider query failed: %s", getattr(exc, "details", "unknown"))
            raise _ai_context_error("AI_UNAVAILABLE", 503, "AI Assistant Unavailable") from exc
        except Exception as exc:
            logger.warning("AI context provider query failed: %s (%s)", method_name, type(exc).__name__)
            raise _ai_context_error("AI_UNAVAILABLE", 503, "AI Assistant Unavailable") from exc
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _validate_app_id(app_id: Optional[str]) -> str:
        value = str(app_id or "").strip()
        if not _APP_ID_PATTERN.fullmatch(value):
            raise _ai_context_error("AI_INVALID_APP", 400, "Invalid Application")
        return value

    @staticmethod
    def _validate_endpoint_id(endpoint_id: Optional[int]) -> Optional[int]:
        if endpoint_id is None:
            return None
        try:
            value = int(endpoint_id)
        except (TypeError, ValueError) as exc:
            raise _ai_context_error("AI_INVALID_APP", 400, "Invalid Endpoint") from exc
        if value < 1 or value > 2_147_483_647:
            raise _ai_context_error("AI_INVALID_APP", 400, "Invalid Endpoint")
        return value

    @staticmethod
    def _safe_locale(locale: Optional[str]) -> str:
        normalized = str(locale or "en").strip().lower()
        return "zh" if normalized.startswith("zh") else "en"

    @staticmethod
    def _safe_warnings(value: Any) -> list[str]:
        if not isinstance(value, list):
            return []
        result: list[str] = []
        for item in value[:MAX_LIST_ITEMS]:
            text = _clean_text(item, limit=200)
            if text:
                result.append(text)
        return result

    def build(
        self,
        scope: str,
        *,
        app_id: Optional[str] = None,
        endpoint_id: Optional[int] = None,
        message: str = "",
        query: Optional[str] = None,
        locale: Optional[str] = None,
    ) -> dict[str, Any]:
        if scope == "myapps":
            return self._build_myapps_context(app_id=app_id, endpoint_id=endpoint_id, locale=locale)
        if scope == "global":
            return self._build_global_context()
        if scope == "appstore":
            return self._build_appstore_context(message=message, query=query, locale=locale)
        raise _ai_context_error("AI_INVALID_SCOPE", 400, "Invalid AI Scope")

    def _build_myapps_list_context(self) -> dict[str, Any]:
        data = self._read_provider("list_apps")
        apps: list[dict[str, Any]] = []
        for item in (data.get("items") or [])[:MAX_LIST_ITEMS]:
            if not isinstance(item, dict):
                continue
            apps.append(
                {
                    "app_id": _clean_optional_text(item.get("app_id"), limit=128),
                    "endpoint_id": item.get("endpoint_id"),
                    "type": _clean_optional_text(item.get("type"), limit=40),
                    "status": _runtime_status(item.get("runtime_status"), item.get("status")),
                    "app_name": _clean_optional_text(item.get("app_name"), limit=120),
                    "app_dist": _clean_optional_text(item.get("app_dist"), limit=40),
                    "version": _clean_optional_text(item.get("version"), limit=80),
                    "proxy_enabled": item.get("proxy_enabled"),
                    "published_ports": _safe_ports(item.get("published_ports")),
                    "phase": _clean_optional_text(item.get("phase"), limit=80),
                    "error": _clean_optional_text(item.get("error")),
                }
            )
        return {
            "scope": "myapps",
            "view": "list",
            "apps": apps,
            "total": data.get("total", len(apps)),
            "warnings": self._safe_warnings(data.get("warnings")),
        }

    def _build_myapps_context(
        self,
        *,
        app_id: Optional[str],
        endpoint_id: Optional[int],
        locale: Optional[str],
    ) -> dict[str, Any]:
        normalized_endpoint_id = self._validate_endpoint_id(endpoint_id)
        raw_app_id = str(app_id or "").strip()
        if not raw_app_id and normalized_endpoint_id is None:
            return self._build_myapps_list_context()
        if not raw_app_id or normalized_endpoint_id is None:
            raise _ai_context_error("AI_INVALID_APP", 400, "Application Context Required")
        normalized_app_id = self._validate_app_id(raw_app_id)
        data = self._read_provider(
            "diagnose_app",
            normalized_app_id,
            normalized_endpoint_id,
            lines=1,
            locale=self._safe_locale(locale),
        )

        app = data.get("app")
        if not isinstance(app, dict) or app.get("app_id") != normalized_app_id:
            raise _ai_context_error("AI_INVALID_APP", 404, "Application Not Found")
        if normalized_endpoint_id is not None and app.get("endpoint_id") != normalized_endpoint_id:
            raise _ai_context_error("AI_INVALID_APP", 404, "Application Not Found")

        safe_app = {
            "app_id": _clean_text(app.get("app_id"), limit=128),
            "endpoint_id": app.get("endpoint_id"),
            "type": _clean_optional_text(app.get("type"), limit=40),
            "status": _safe_status(app.get("status")),
            "app_name": _clean_optional_text(app.get("app_name"), limit=120),
            "app_dist": _clean_optional_text(app.get("app_dist"), limit=40),
            "version": _clean_optional_text(app.get("version"), limit=80),
            "proxy_enabled": app.get("proxy_enabled"),
            "published_ports": _safe_ports(app.get("published_ports")),
            "phase": _clean_optional_text(app.get("phase"), limit=80),
            "error": _clean_optional_text(app.get("error")),
        }

        containers: list[dict[str, Any]] = []
        for evidence in data.get("evidence") or []:
            if not isinstance(evidence, dict):
                continue
            if evidence.get("source") != "containers" or evidence.get("status") != "collected":
                continue
            for item in (evidence.get("data") or [])[:MAX_LIST_ITEMS]:
                if not isinstance(item, dict):
                    continue
                containers.append(
                    {
                        "name": _clean_optional_text(item.get("name"), limit=120),
                        "image": _clean_optional_text(item.get("image"), limit=160),
                        "state": _clean_optional_text(item.get("state"), limit=40),
                        "status": _clean_optional_text(item.get("status"), limit=120),
                        "health": _clean_optional_text(item.get("health"), limit=40),
                        "exit_code": item.get("exit_code"),
                        "oom_killed": bool(item.get("oom_killed", False)),
                        "restart_count": item.get("restart_count"),
                        "ports": _safe_ports(item.get("ports")),
                    }
                )

        container_states = [
            str(container.get("state") or "").strip().lower()
            for container in containers
            if isinstance(container, dict) and container.get("state")
        ]
        base_status_name = (
            safe_app["status"].get("name") if isinstance(safe_app.get("status"), dict) else safe_app.get("status")
        )
        if container_states and base_status_name in {"active", "inactive"}:
            if any(state in {"running", "healthy"} for state in container_states):
                safe_app["status"] = {"code": 1, "name": "active"}
            elif all(state in {"exited", "stopped", "created"} for state in container_states):
                safe_app["status"] = {"code": 2, "name": "inactive"}

        findings: list[dict[str, Any]] = []
        for item in (data.get("findings") or [])[:MAX_LIST_ITEMS]:
            if not isinstance(item, dict):
                continue
            next_steps: list[str] = []
            for step in (item.get("next_steps") or [])[:5]:
                cleaned = _clean_text(step, limit=240)
                if cleaned:
                    next_steps.append(cleaned)
            findings.append(
                {
                    "code": _clean_optional_text(item.get("code"), limit=80),
                    "severity": _clean_optional_text(item.get("severity"), limit=20),
                    "summary": _clean_optional_text(item.get("summary"), limit=500),
                    "next_steps": next_steps,
                }
            )

        return {
            "scope": "myapps",
            "app": safe_app,
            "containers": containers,
            "findings": findings,
            "warnings": self._safe_warnings(data.get("warnings")),
        }

    def _build_global_context(self) -> dict[str, Any]:
        data = self._read_provider("get_overview", locale="en")
        raw_product = data.get("product")
        product: dict[str, Any] = raw_product if isinstance(raw_product, dict) else {}
        raw_apps = data.get("apps")
        apps: dict[str, Any] = raw_apps if isinstance(raw_apps, dict) else {}
        raw_services = data.get("services")
        services: dict[str, Any] = raw_services if isinstance(raw_services, dict) else {}
        raw_runtime = data.get("runtime")
        runtime: dict[str, Any] = raw_runtime if isinstance(raw_runtime, dict) else {}
        raw_host_runtime = data.get("host_runtime")
        host_runtime: dict[str, Any] = raw_host_runtime if isinstance(raw_host_runtime, dict) else {}

        def pick(source: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
            return {key: source.get(key) for key in keys if key in source}

        alerts: list[str] = []
        for alert in (data.get("alerts") or [])[:10]:
            text = _clean_text(alert, limit=240)
            if text:
                alerts.append(text)

        return {
            "scope": "global",
            "generated_at": data.get("generated_at"),
            "product": pick(
                product,
                ("available", "version", "edition_name", "catalog_app_count", "installed_count", "upgrade_state"),
            ),
            "apps": pick(
                apps,
                ("available", "installed_count", "active_count", "inactive_count", "installing_count", "error_count"),
            ),
            "services": pick(
                services,
                ("available", "total_count", "healthy_count", "degraded_count", "unavailable_count"),
            ),
            "runtime": pick(runtime, ("available", "health_state", "cpu_percent", "memory_percent")),
            "host_runtime": pick(host_runtime, ("available", "health_state", "cpu_percent", "memory_percent", "disk_percent")),
            "alerts": alerts,
        }

    @staticmethod
    def _normalize_page_context(page_context: Optional[dict[str, Any]]) -> dict[str, Any]:
        raw = page_context if isinstance(page_context, dict) else {}
        page = _clean_text(raw.get("page"), limit=64) or "global"
        result: dict[str, Any] = {"page": page}
        app_id = _clean_optional_text(raw.get("app_id"), limit=128)
        if app_id:
            result["app_id"] = app_id
        endpoint_id = raw.get("endpoint_id")
        if endpoint_id is not None:
            with contextlib.suppress(TypeError, ValueError):
                result["endpoint_id"] = int(endpoint_id)
        query = _clean_optional_text(raw.get("query"), limit=200)
        if query:
            result["query"] = query
        app_key = _clean_optional_text(raw.get("app_key"), limit=120)
        if app_key:
            result["app_key"] = app_key
        return result

    def read_platform_overview(self) -> dict[str, Any]:
        return self._build_global_context()

    def read_platform_services(self) -> dict[str, Any]:
        data = self._read_provider("list_services")
        return {
            "scope": "services",
            "services": _clean_platform_services(data),
            "warnings": self._safe_warnings(data.get("warnings")),
        }

    def read_platform_logs(
        self,
        *,
        source: str = "runtime",
        service_key: Optional[str] = None,
        level: Optional[str] = None,
        keyword: Optional[str] = None,
        time_range: str = "1h",
        limit: int = 50,
    ) -> dict[str, Any]:
        normalized_source = str(source or "runtime").strip().lower()
        if normalized_source not in PLATFORM_LOG_SOURCES:
            raise _ai_context_error("AI_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")

        normalized_service_key: Optional[str] = None
        if service_key is not None:
            normalized_service_key = str(service_key).strip().lower()
            if normalized_service_key not in PLATFORM_SERVICE_KEYS:
                raise _ai_context_error("AI_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
        if normalized_source == "service":
            if not normalized_service_key:
                raise _ai_context_error("AI_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
        elif normalized_service_key:
            raise _ai_context_error("AI_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")

        normalized_level: Optional[str] = None
        if level is not None:
            normalized_level = str(level).strip().lower()
            if normalized_level not in PLATFORM_LOG_LEVELS:
                raise _ai_context_error("AI_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")

        normalized_time_range = str(time_range or "1h").strip().lower()
        if normalized_time_range not in PLATFORM_LOG_TIME_RANGES:
            raise _ai_context_error("AI_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")

        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_LOG_ITEMS:
            raise _ai_context_error("AI_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")

        normalized_keyword: Optional[str] = None
        if keyword is not None:
            if not isinstance(keyword, str):
                raise _ai_context_error("AI_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
            normalized_keyword = keyword.strip() or None
            if normalized_keyword and len(normalized_keyword) > 100:
                raise _ai_context_error("AI_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")

        data = self._read_provider(
            "get_logs",
            source=normalized_source,
            service_key=normalized_service_key,
            level=normalized_level,
            keyword=normalized_keyword,
            time_range=normalized_time_range,
            limit=limit,
        )
        entries, truncated = _clean_platform_logs(data, limit=limit)
        available = data.get("available") is not False
        result: dict[str, Any] = {
            "scope": "logs",
            "source": normalized_source,
            "level": normalized_level,
            "keyword": normalized_keyword,
            "time_range": normalized_time_range,
            "limit": limit,
            "available": available,
            "entries": entries,
            "truncated": truncated,
            "warnings": self._safe_warnings(data.get("warnings")),
        }
        if normalized_service_key:
            result["service_key"] = normalized_service_key
        if not available or data.get("unavailable_reason"):
            result["unavailable_reason"] = (
                _clean_optional_text(data.get("unavailable_reason"), limit=240) or "Logs are currently unavailable"
            )
        return result

    def read_installed_apps(self) -> dict[str, Any]:
        return self._build_myapps_list_context()

    def read_app_databases(
        self,
        app_id: str,
        endpoint_id: Optional[int] = None,
    ) -> dict[str, Any]:
        normalized_app_id, normalized_endpoint_id, _ = self._resolve_installed_app(app_id, endpoint_id)
        data = self._read_provider("get_databases", normalized_app_id, normalized_endpoint_id)
        return {
            "scope": "databases",
            "app_id": normalized_app_id,
            "declaration": _clean_optional_text(data.get("declaration"), limit=20),
            "external_active": bool(data.get("external_active", False)),
            "components": _clean_app_databases(data),
            "warnings": self._safe_warnings(data.get("warnings")),
        }

    def read_app_access(
        self,
        app_id: str,
        endpoint_id: Optional[int] = None,
    ) -> dict[str, Any]:
        normalized_app_id, normalized_endpoint_id, _ = self._resolve_installed_app(app_id, endpoint_id)
        data = self._read_provider("get_app_access", normalized_app_id, normalized_endpoint_id)
        cleaned = _clean_app_access(data)
        return {
            "scope": "app_access",
            "app_id": normalized_app_id,
            "profile": cleaned["profile"],
            "requires_definition": cleaned["requires_definition"],
            "entries": cleaned["entries"],
            "services": cleaned["services"],
            "domains": cleaned["domains"],
            "warnings": self._safe_warnings(data.get("warnings")),
        }

    def read_app_volumes(
        self,
        app_id: str,
        endpoint_id: Optional[int] = None,
    ) -> dict[str, Any]:
        normalized_app_id, normalized_endpoint_id, _ = self._resolve_installed_app(app_id, endpoint_id)
        data = self._read_provider("get_app_volumes", normalized_app_id, normalized_endpoint_id)
        return {
            "scope": "volumes",
            "app_id": normalized_app_id,
            "items": _clean_app_volumes(data),
            "warnings": self._safe_warnings(data.get("warnings")),
        }

    def read_settings_summary(self) -> dict[str, Any]:
        data = self._read_provider("get_settings_summary")
        return {
            "scope": "settings",
            "groups": _clean_settings_summary(data),
            "warnings": self._safe_warnings(data.get("warnings")),
        }

    def read_upgrade_status(self) -> dict[str, Any]:
        data = self._read_provider("get_upgrade_status")
        return {
            "scope": "upgrade",
            **_clean_upgrade_status(data),
            "warnings": self._safe_warnings(data.get("warnings")),
        }

    def read_scheduled_tasks(self, *, owner_id: str) -> dict[str, Any]:
        normalized_owner = str(owner_id or "").strip()
        if not normalized_owner:
            raise _ai_context_error("AI_INVALID_REQUEST", 400, "Owner Context Required")
        data = self._read_provider("list_scheduled_tasks", normalized_owner)
        tasks = [
            cleaned
            for cleaned in (_clean_scheduled_task(item) for item in (data.get("tasks") or [])[:MAX_LIST_ITEMS])
            if cleaned is not None
        ]
        system_tasks = [
            cleaned
            for cleaned in (_clean_scheduled_task(item) for item in (data.get("system_tasks") or [])[:MAX_LIST_ITEMS])
            if cleaned is not None
        ]
        return {
            "scope": "scheduled_tasks",
            "tasks": tasks,
            "system_tasks": system_tasks,
            "warnings": self._safe_warnings(data.get("warnings")),
        }

    def read_backups(self, *, app_id: Optional[str] = None, limit: int = 20) -> dict[str, Any]:
        normalized_app_id = self._validate_app_id(app_id) if app_id is not None else None
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
            raise _ai_context_error("AI_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
        data = self._read_provider("list_backups", app_id=normalized_app_id)
        items, total = _clean_backups(data, limit=limit)
        return {
            "scope": "backups",
            "app_id": normalized_app_id,
            "total": total,
            "limit": limit,
            "items": items,
            "warnings": self._safe_warnings(data.get("warnings")),
        }

    def _resolve_installed_app(
        self,
        app_id: str,
        endpoint_id: Optional[int] = None,
    ) -> tuple[str, int, dict[str, Any]]:
        normalized_app_id = self._validate_app_id(app_id)
        normalized_endpoint_id = self._validate_endpoint_id(endpoint_id)
        data = self._build_myapps_list_context()
        raw_apps = data.get("apps")
        apps: list[Any] = raw_apps if isinstance(raw_apps, list) else []
        matches = [item for item in apps if isinstance(item, dict) and str(item.get("app_id") or "") == normalized_app_id]
        if normalized_endpoint_id is not None:
            matches = [item for item in matches if item.get("endpoint_id") == normalized_endpoint_id]
        if not matches:
            raise _ai_context_error("AI_INVALID_APP", 404, "Application Not Found")
        if normalized_endpoint_id is None:
            endpoint_ids: set[int] = set()
            for item in matches:
                item_endpoint_id = item.get("endpoint_id")
                if isinstance(item_endpoint_id, int):
                    endpoint_ids.add(item_endpoint_id)
            if len(endpoint_ids) != 1:
                raise _ai_context_error("AI_INVALID_APP", 400, "Application Context Required")
            normalized_endpoint_id = next(iter(endpoint_ids))
        return normalized_app_id, normalized_endpoint_id, matches[0]

    def read_installed_app(
        self,
        app_id: str,
        endpoint_id: Optional[int] = None,
    ) -> dict[str, Any]:
        _, _, app = self._resolve_installed_app(app_id, endpoint_id)
        return {"app": app}

    def diagnose_installed_app(
        self,
        app_id: str,
        endpoint_id: Optional[int] = None,
        locale: Optional[str] = None,
    ) -> dict[str, Any]:
        normalized_app_id, normalized_endpoint_id, _ = self._resolve_installed_app(app_id, endpoint_id)
        return self._build_myapps_context(
            app_id=normalized_app_id,
            endpoint_id=normalized_endpoint_id,
            locale=self._safe_locale(locale),
        )

    def search_appstore(
        self,
        *,
        query: str = "",
        locale: Optional[str] = None,
        limit: int = 10,
    ) -> dict[str, Any]:
        return self._build_appstore_context(
            message="",
            query=query,
            locale=locale,
            limit=limit,
        )

    def build_chat_context(
        self,
        *,
        page_context: Optional[dict[str, Any]] = None,
        message: str = "",
        query: Optional[str] = None,
        locale: Optional[str] = None,
    ) -> dict[str, Any]:
        """Build the minimal prompt context for the assistant.

        Live platform, installed-application and App Store facts are fetched on
        demand via platform MCP read tools. Only the current page context is
        included in the synthetic context.
        """
        del message, query, locale
        return {"current_page": self._normalize_page_context(page_context)}

    def _build_appstore_context(
        self,
        *,
        message: str,
        query: Optional[str],
        locale: Optional[str],
        limit: int = 8,
    ) -> dict[str, Any]:
        raw_query = str(query if query is not None else message or "").strip()
        effective_limit = limit if isinstance(limit, int) and not isinstance(limit, bool) and 1 <= limit <= 50 else 8
        data = self._read_provider(
            "search_appstore",
            query=raw_query[:120],
            locale=self._safe_locale(locale),
            limit=effective_limit,
        )
        items: list[dict[str, Any]] = []
        for item in (data.get("items") or [])[:effective_limit]:
            if not isinstance(item, dict):
                continue
            editions: list[dict[str, Any]] = []
            for edition in (item.get("editions") or [])[:5]:
                if not isinstance(edition, dict):
                    continue
                editions.append(
                    {
                        "dist": _clean_optional_text(edition.get("dist"), limit=40),
                        "versions": [
                            _clean_text(version, limit=60)
                            for version in (edition.get("versions") or [])[:10]
                            if _clean_text(version, limit=60)
                        ],
                    }
                )
            items.append(
                {
                    "key": _clean_optional_text(item.get("key"), limit=120),
                    "trademark": _clean_optional_text(item.get("trademark"), limit=120),
                    "summary": _clean_optional_text(item.get("summary"), limit=400),
                    "origin": _clean_optional_text(item.get("origin"), limit=40),
                    "is_web_app": item.get("is_web_app"),
                    "default_scheme": _clean_optional_text(item.get("default_scheme"), limit=20),
                    "vm_memory": _clean_optional_text(item.get("vm_memory"), limit=80),
                    "editions": editions,
                }
            )
        return {
            "scope": "appstore",
            "query": raw_query[:120],
            "total": data.get("total", len(items)),
            "items": items,
            "warnings": self._safe_warnings(data.get("warnings")),
        }


__all__ = ["AiContextBuilder"]
