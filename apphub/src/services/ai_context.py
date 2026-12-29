from __future__ import annotations

import json
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Optional

from src.cli.cli_output import mask_sensitive_text
from src.core.exception import CustomException
from src.core.logger import logger

_APP_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_IPV4_PATTERN = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_SAFE_LOCALES = {"en", "zh"}
MAX_TEXT_LENGTH = 400
MAX_LIST_ITEMS = 20

CliRunner = Callable[[list[str], int], subprocess.CompletedProcess[str]]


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


class AiContextBuilder:
    """Builds a small, sanitized read-only context snapshot from existing CLI queries."""

    def __init__(
        self,
        *,
        cli_binary: Optional[str] = None,
        runner: Optional[CliRunner] = None,
        timeout_seconds: int = 30,
    ):
        self.cli_binary = cli_binary or os.getenv("WEBSOFT9_AI_CLI_BINARY") or "websoft9"
        self.runner = runner
        self.timeout_seconds = timeout_seconds

    def _run_cli_json(self, args: list[str]) -> dict[str, Any]:
        command = [self.cli_binary, *args]
        try:
            if self.runner is not None:
                completed = self.runner(command, self.timeout_seconds)
            else:
                completed = subprocess.run(
                    command,
                    capture_output=True,
                    text=True,
                    timeout=self.timeout_seconds,
                    check=False,
                )
        except FileNotFoundError as exc:
            logger.warning("AI context CLI binary is unavailable: %s", self.cli_binary)
            raise _ai_context_error("AI_UNAVAILABLE", 503, "AI Assistant Unavailable") from exc
        except subprocess.TimeoutExpired as exc:
            logger.warning("AI context CLI timed out: %s", " ".join(args[:3]))
            raise _ai_context_error("AI_TIMEOUT", 504, "AI Assistant Timed Out") from exc
        except OSError as exc:
            logger.warning("AI context CLI failed to start: %s", exc)
            raise _ai_context_error("AI_UNAVAILABLE", 503, "AI Assistant Unavailable") from exc

        try:
            payload = json.loads((completed.stdout or "").strip())
        except ValueError as exc:
            logger.warning("AI context CLI returned non-JSON output for %s", " ".join(args[:3]))
            raise _ai_context_error("AI_UNAVAILABLE", 503, "AI Assistant Unavailable") from exc

        if not isinstance(payload, dict) or not payload.get("ok"):
            error = payload.get("error") if isinstance(payload, dict) else None
            error_code = str((error or {}).get("code") or "").upper() if isinstance(error, dict) else ""
            if error_code in {"APP_NOT_FOUND", "APP_TEMPLATE_NOT_FOUND", "NOT_FOUND"}:
                raise _ai_context_error("AI_INVALID_APP", 404, "Application Not Found")
            logger.warning("AI context CLI query failed: %s", error_code or "unknown")
            raise _ai_context_error("AI_UNAVAILABLE", 503, "AI Assistant Unavailable")

        data = payload.get("data")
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
        data = self._run_cli_json(["app", "list", "--json"])
        apps: list[dict[str, Any]] = []
        for item in (data.get("items") or [])[:MAX_LIST_ITEMS]:
            if not isinstance(item, dict):
                continue
            apps.append(
                {
                    "app_id": _clean_optional_text(item.get("app_id"), limit=128),
                    "endpoint_id": item.get("endpoint_id"),
                    "type": _clean_optional_text(item.get("type"), limit=40),
                    "status": _safe_status(item.get("status")),
                    "app_name": _clean_optional_text(item.get("app_name"), limit=120),
                    "app_dist": _clean_optional_text(item.get("app_dist"), limit=40),
                    "version": _clean_optional_text(item.get("version"), limit=80),
                    "proxy_enabled": item.get("proxy_enabled"),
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
        args = [
            "app",
            "diagnose",
            "--lines",
            "1",
            "--locale",
            self._safe_locale(locale),
            "--json",
            "--endpoint-id",
            str(normalized_endpoint_id),
            normalized_app_id,
        ]
        data = self._run_cli_json(args)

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
                    }
                )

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
        data = self._run_cli_json(["overview", "status", "--json"])
        product = data.get("product") if isinstance(data.get("product"), dict) else {}
        apps = data.get("apps") if isinstance(data.get("apps"), dict) else {}
        services = data.get("services") if isinstance(data.get("services"), dict) else {}
        runtime = data.get("runtime") if isinstance(data.get("runtime"), dict) else {}
        host_runtime = data.get("host_runtime") if isinstance(data.get("host_runtime"), dict) else {}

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
            "host_runtime": pick(
                host_runtime, ("available", "health_state", "cpu_percent", "memory_percent", "disk_percent")
            ),
            "alerts": alerts,
        }

    def _build_appstore_catalog_context(self, *, locale: Optional[str]) -> dict[str, Any]:
        data = self._run_cli_json(
            [
                "appstore",
                "search",
                "--locale",
                self._safe_locale(locale),
                "--limit",
                "500",
                "--json",
                "--",
                "",
            ]
        )
        items: list[dict[str, Any]] = []
        for item in data.get("items") or []:
            if not isinstance(item, dict):
                continue
            items.append(
                {
                    "key": _clean_optional_text(item.get("key"), limit=120),
                    "trademark": _clean_optional_text(item.get("trademark"), limit=120),
                    "summary": _clean_optional_text(item.get("summary"), limit=240),
                    "origin": _clean_optional_text(item.get("origin"), limit=40),
                    "is_web_app": item.get("is_web_app"),
                    "vm_memory": _clean_optional_text(item.get("vm_memory"), limit=80),
                }
            )
        return {
            "total": data.get("total", len(items)),
            "items": items,
            "warnings": self._safe_warnings(data.get("warnings")),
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
            try:
                result["endpoint_id"] = int(endpoint_id)
            except (TypeError, ValueError):
                pass
        query = _clean_optional_text(raw.get("query"), limit=200)
        if query:
            result["query"] = query
        app_key = _clean_optional_text(raw.get("app_key"), limit=120)
        if app_key:
            result["app_key"] = app_key
        return result

    @staticmethod
    def _find_mentioned_app(message: str, apps: list[dict[str, Any]]) -> Optional[dict[str, Any]]:
        needle = str(message or "").lower()
        if not needle:
            return None
        matches: list[dict[str, Any]] = []
        for app in apps:
            if not isinstance(app, dict):
                continue
            candidates = [
                str(app.get("app_id") or "").lower(),
                str(app.get("app_name") or "").lower(),
            ]
            if any(candidate and candidate in needle for candidate in candidates):
                matches.append(app)
        return matches[0] if matches else None

    def _find_installed_app(self, app_id: str) -> Optional[dict[str, Any]]:
        try:
            data = self._run_cli_json(["app", "list", "--json"])
        except CustomException:
            return None
        for item in data.get("items") or []:
            if not isinstance(item, dict) or str(item.get("app_id") or "") != app_id:
                continue
            return {
                "app_id": app_id,
                "endpoint_id": item.get("endpoint_id"),
                "app_name": _clean_optional_text(item.get("app_name"), limit=120),
            }
        return None

    def build_chat_context(
        self,
        *,
        page_context: Optional[dict[str, Any]] = None,
        message: str = "",
        query: Optional[str] = None,
        locale: Optional[str] = None,
    ) -> dict[str, Any]:
        """Build a layered read-only context for the global assistant.

        The page the user opened the assistant from is surfaced first, while
        platform, installed-app, and App Store data remain available so users
        can ask cross-domain questions from any page.
        """
        normalized_page = self._normalize_page_context(page_context)
        page = str(normalized_page.get("page") or "global")

        with ThreadPoolExecutor(max_workers=3) as executor:
            platform_future = executor.submit(self._build_global_context)
            installed_future = executor.submit(self._build_myapps_list_context)
            appstore_future = executor.submit(self._build_appstore_catalog_context, locale=locale)

            platform = platform_future.result()
            warnings: list[str] = []
            try:
                installed_apps = installed_future.result()
            except CustomException:
                installed_apps = {"view": "list", "apps": [], "total": 0, "warnings": []}
                warnings.append("Installed application context is temporarily unavailable")
            try:
                appstore_catalog = appstore_future.result()
            except CustomException:
                appstore_catalog = {"total": 0, "items": [], "warnings": []}
                warnings.append("App Store context is temporarily unavailable")

        apps = installed_apps.get("apps") if isinstance(installed_apps.get("apps"), list) else []
        app_detail: Optional[dict[str, Any]] = None
        target_app: Optional[dict[str, Any]] = None
        if page == "myapp_detail":
            app_id = str(normalized_page.get("app_id") or "").strip()
            if app_id:
                target_app = next(
                    (
                        item
                        for item in apps
                        if isinstance(item, dict) and str(item.get("app_id") or "") == app_id
                    ),
                    None,
                )
                if target_app is None:
                    target_app = self._find_installed_app(app_id)
        if target_app is None:
            target_app = self._find_mentioned_app(message, apps)

        if target_app is not None:
            target_app_id = str(target_app.get("app_id") or "").strip()
            raw_endpoint = normalized_page.get("endpoint_id") or target_app.get("endpoint_id")
            if target_app_id and raw_endpoint is not None:
                try:
                    endpoint_id = self._validate_endpoint_id(raw_endpoint)
                except CustomException:
                    endpoint_id = None
                if endpoint_id is not None:
                    try:
                        app_detail = self._build_myapps_context(
                            app_id=target_app_id,
                            endpoint_id=endpoint_id,
                            locale=locale,
                        )
                    except CustomException:
                        warnings.append("Application detail context is temporarily unavailable")

        appstore: dict[str, Any] = {
            "total": appstore_catalog.get("total", 0),
            "catalog": appstore_catalog.get("items", []),
            "warnings": appstore_catalog.get("warnings", []),
        }
        if page == "appstore":
            search_query = (
                str(normalized_page.get("query") or "").strip()
                or str(normalized_page.get("app_key") or "").strip()
            )
            if not search_query and query:
                search_query = str(query).strip()
            if search_query:
                try:
                    appstore["search"] = self._build_appstore_context(
                        message=message,
                        query=search_query,
                        locale=locale,
                    )
                except CustomException:
                    warnings.append("App Store search context is temporarily unavailable")

        result: dict[str, Any] = {
            "current_page": normalized_page,
            "platform": platform,
            "installed_apps": installed_apps,
            "appstore": appstore,
        }
        if app_detail is not None:
            result["app_detail"] = app_detail
        if warnings:
            result["warnings"] = warnings
        return result

    def _build_appstore_context(
        self,
        *,
        message: str,
        query: Optional[str],
        locale: Optional[str],
    ) -> dict[str, Any]:
        raw_query = str(query if query is not None else message or "").strip()
        if not raw_query:
            search_args = ["appstore", "search", "--locale", self._safe_locale(locale), "--limit", "8", "--json"]
        else:
            safe_query = raw_query[:120]
            search_args = [
                "appstore",
                "search",
                "--locale",
                self._safe_locale(locale),
                "--limit",
                "8",
                "--json",
                "--",
                safe_query,
            ]
        data = self._run_cli_json(search_args)
        items: list[dict[str, Any]] = []
        for item in (data.get("items") or [])[:8]:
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
