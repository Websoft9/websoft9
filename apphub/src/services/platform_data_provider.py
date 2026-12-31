from __future__ import annotations

from typing import Any


def _summarize_store_app(item: dict[str, Any]) -> dict[str, Any]:
    distributions = item.get("distribution") or []
    editions = [
        {
            "dist": dist.get("key"),
            "versions": list(dist.get("value") or []),
        }
        for dist in distributions
        if isinstance(dist, dict) and dist.get("key")
    ]
    return {
        "key": item.get("key"),
        "trademark": item.get("trademark") or item.get("key"),
        "summary": item.get("summary") or item.get("overview") or None,
        "origin": item.get("app_origin") or "official",
        "is_web_app": bool(item.get("is_web_app")),
        "default_scheme": item.get("default_scheme") or "http",
        "vm_memory": item.get("vmmemory"),
        "editions": editions,
    }


class PlatformDataProvider:
    """Direct platform data access for AI context and MCP read tools.

    This provider calls AppHub domain services directly and never shells out to
    the product CLI. Product CLI commands may reuse the same underlying service
    helpers where appropriate.
    """

    def get_overview(self, *, locale: str = "en") -> dict[str, Any]:
        from src.services.overview_service import OverviewService

        response = OverviewService().collect_overview(locale=locale.lower())
        return response.model_dump()

    def list_apps(self) -> dict[str, Any]:
        from src.services.app_inventory import serialize_app_item
        from src.services.app_manager import AppManger

        apps = AppManger().get_apps(
            locale="en",
            reconcile_stale=False,
            readonly_install_state=True,
        )
        items = [serialize_app_item(app) for app in (apps or [])]
        items.sort(key=lambda item: str(item.get("app_id") or ""))
        return {"items": items, "total": len(items), "warnings": []}

    def diagnose_app(
        self,
        app_id: str,
        endpoint_id: int | None = None,
        *,
        lines: int = 1,
        locale: str = "en",
    ) -> dict[str, Any]:
        from src.services.app_diagnostics import collect_app_diagnosis

        payload, _truncated = collect_app_diagnosis(
            app_id,
            endpoint_id,
            lines=lines,
            locale=locale.lower(),
        )
        return payload

    def list_services(self) -> dict[str, Any]:
        from src.services.core_services import CoreServicesService

        services = CoreServicesService().collect_services()
        return {
            "services": [service.model_dump() for service in (services or [])],
            "warnings": [],
        }

    def get_databases(self, app_id: str, endpoint_id: int | None = None) -> dict[str, Any]:
        from src.services.app_database_manager import AppDatabaseManager

        response = AppDatabaseManager().get_databases(app_id, endpoint_id)
        return response.model_dump()

    def get_app_access(self, app_id: str, endpoint_id: int | None = None) -> dict[str, Any]:
        from src.services.app_access_manager import AppAccessManager

        response = AppAccessManager().get_access_overview(app_id, endpoint_id)
        return response.model_dump()

    def list_scheduled_tasks(self, owner_id: str) -> dict[str, Any]:
        from src.services.scheduled_tasks import ScheduledTaskService

        return ScheduledTaskService().collect_tasks_for_owner(owner_id)

    def get_app_volumes(self, app_id: str, endpoint_id: int | None = None) -> dict[str, Any]:
        from src.services.app_manager import AppManger

        app = AppManger().get_app_by_id(
            app_id,
            endpoint_id,
            reconcile_stale=False,
            readonly_install_state=True,
            strict_exists=True,
        )
        return {"app_id": app_id, "items": getattr(app, "volumes", None) or [], "warnings": []}

    def get_settings_summary(self) -> dict[str, Any]:
        from src.services.settings_manager import SettingsManager

        return SettingsManager().read_summary()

    def get_upgrade_status(self) -> dict[str, Any]:
        from src.services.upgrade_manager import UpgradeManager

        return UpgradeManager().status()

    def list_backups(self, app_id: str | None = None) -> dict[str, Any]:
        from src.services.back_manager import BackupManager

        snapshots = BackupManager().list_snapshots(app_id)
        return {
            "app_id": app_id,
            "items": snapshots if isinstance(snapshots, list) else [],
            "warnings": [],
        }

    def get_logs(
        self,
        *,
        source: str = "runtime",
        service_key: str | None = None,
        level: str | None = None,
        keyword: str | None = None,
        time_range: str = "1h",
        limit: int = 50,
    ) -> dict[str, Any]:
        from src.core.exception import CustomException
        from src.schemas.coreServices import ServiceLogsQuery
        from src.schemas.runtimeLogs import RuntimeLogsQuery
        from src.services.core_services import CoreServicesService
        from src.services.runtime_logs import RuntimeLogsService

        normalized_source = str(source or "runtime").strip().lower()
        if normalized_source == "service":
            query = ServiceLogsQuery(
                keyword=keyword,
                level=level,
                time_range=time_range or "all",
                limit=limit,
            )
            response = CoreServicesService().collect_service_logs(str(service_key or ""), query)
            return response.model_dump()

        runtime_query = RuntimeLogsQuery(
            level=level,
            keyword=keyword,
            time_range=time_range or None,
            limit=limit,
        )
        try:
            entries = RuntimeLogsService().collect_runtime_logs(runtime_query)
        except CustomException as exc:
            if getattr(exc, "status_code", None) in {404, 503}:
                return {
                    "source": "runtime",
                    "available": False,
                    "level": level,
                    "keyword": keyword,
                    "time_range": time_range,
                    "limit": limit,
                    "entries": [],
                    "unavailable_reason": "Platform runtime logs are currently unavailable",
                }
            raise
        return {
            "source": "runtime",
            "available": True,
            "level": level,
            "keyword": keyword,
            "time_range": time_range,
            "limit": limit,
            "entries": [entry.model_dump() for entry in entries],
        }

    def search_appstore(
        self,
        *,
        query: str = "",
        locale: str = "en",
        limit: int = 50,
    ) -> dict[str, Any]:
        from src.services.app_manager import AppManger
        from src.services.local_app_store import get_local_app_store_apps

        apps: list[dict[str, Any]] = []
        warnings: list[str] = []

        try:
            for item in AppManger().get_available_apps(locale.lower()) or []:
                if isinstance(item, dict):
                    copied = dict(item)
                    copied.setdefault("app_origin", "official")
                    apps.append(copied)
        except Exception as exc:
            warnings.append(f"official_catalog_unavailable: {exc}")

        try:
            for item in get_local_app_store_apps() or []:
                if isinstance(item, dict):
                    copied = dict(item)
                    copied.setdefault("app_origin", "local")
                    apps.append(copied)
        except Exception as exc:
            warnings.append(f"local_catalog_unavailable: {exc}")

        needle = str(query or "").strip().lower()
        matched: list[dict[str, Any]] = []
        for item in apps:
            haystack = " ".join(
                str(item.get(field) or "") for field in ("key", "trademark", "summary", "overview", "description")
            ).lower()
            if not needle or needle in haystack:
                matched.append(_summarize_store_app(item))
        matched.sort(
            key=lambda entry: (0 if str(entry.get("key") or "").lower() == needle else 1, str(entry.get("key") or ""))
        )
        total = len(matched)
        return {
            "query": query,
            "items": matched[:limit],
            "total": total,
            "limit": limit,
            "warnings": warnings,
        }


__all__ = ["PlatformDataProvider"]
