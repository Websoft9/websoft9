from __future__ import annotations

from types import SimpleNamespace

import pytest

from src.core.exception import CustomException
from src.services.ai_context import AiContextBuilder
from src.services.platform_data_provider import PlatformDataProvider


def test_provider_uses_direct_overview_and_app_services(monkeypatch):
    calls: dict[str, object] = {}

    class FakeOverviewService:
        def collect_overview(self, *, locale="en"):
            calls["overview_locale"] = locale
            return SimpleNamespace(model_dump=lambda: {"generated_at": "now", "product": {"version": "2.4.7"}})

    class FakeAppManger:
        def get_apps(self, **kwargs):
            calls["apps_kwargs"] = kwargs
            return [
                SimpleNamespace(
                    app_id="wp-1",
                    endpointId=1,
                    app_official=True,
                    status=1,
                    containers=[{"State": {"Status": "running"}}],
                    app_name="wordpress",
                    app_version="7.1",
                )
            ]

    monkeypatch.setattr("src.services.overview_service.OverviewService", FakeOverviewService)
    monkeypatch.setattr("src.services.app_manager.AppManger", FakeAppManger)

    provider = PlatformDataProvider()
    overview = provider.get_overview(locale="zh")
    apps = provider.list_apps()

    assert overview["product"]["version"] == "2.4.7"
    assert calls["overview_locale"] == "zh"
    assert calls["apps_kwargs"] == {
        "locale": "en",
        "reconcile_stale": False,
        "readonly_install_state": True,
    }
    assert apps["total"] == 1
    assert apps["items"][0]["app_id"] == "wp-1"
    assert apps["items"][0]["runtime_status"] == "active"


def test_provider_diagnose_delegates_to_service_without_cli(monkeypatch):
    captured: dict[str, object] = {}

    def fake_collect(app_id, endpoint_id=None, *, lines=80, locale="en"):
        captured.update(app_id=app_id, endpoint_id=endpoint_id, lines=lines, locale=locale)
        return {"app": {"app_id": app_id, "endpoint_id": endpoint_id}, "findings": []}, False

    monkeypatch.setattr("src.services.app_diagnostics.collect_app_diagnosis", fake_collect)

    result = PlatformDataProvider().diagnose_app("wp-1", 2, lines=1, locale="zh")

    assert result == {"app": {"app_id": "wp-1", "endpoint_id": 2}, "findings": []}
    assert captured == {"app_id": "wp-1", "endpoint_id": 2, "lines": 1, "locale": "zh"}


def test_provider_search_appstore_merges_catalogs_and_normalizes_items(monkeypatch):
    class FakeAppManger:
        def get_available_apps(self, locale):
            assert locale == "zh"
            return [
                {
                    "key": "wordpress",
                    "trademark": "WordPress",
                    "summary": "Blog platform",
                    "distribution": [{"key": "community", "value": ["6.8", "7.1"]}],
                    "vmmemory": "512M",
                    "is_web_app": True,
                }
            ]

    monkeypatch.setattr("src.services.app_manager.AppManger", FakeAppManger)
    monkeypatch.setattr(
        "src.services.local_app_store.get_local_app_store_apps",
        lambda: [{"key": "wordpress-local", "trademark": "Local WP", "summary": "Custom blog"}],
    )

    result = PlatformDataProvider().search_appstore(query="word", locale="zh", limit=10)

    assert result["total"] == 2
    assert [item["key"] for item in result["items"]] == ["wordpress", "wordpress-local"]
    assert result["items"][0]["origin"] == "official"
    assert result["items"][0]["editions"] == [{"dist": "community", "versions": ["6.8", "7.1"]}]
    assert result["items"][0]["vm_memory"] == "512M"
    assert result["items"][1]["origin"] == "local"
    assert result["warnings"] == []


def test_provider_search_appstore_reports_catalog_warning(monkeypatch):
    class FakeAppManger:
        def get_available_apps(self, locale):
            raise RuntimeError("catalog boom")

    monkeypatch.setattr("src.services.app_manager.AppManger", FakeAppManger)
    monkeypatch.setattr(
        "src.services.local_app_store.get_local_app_store_apps",
        lambda: [{"key": "local-app", "trademark": "Local App"}],
    )

    result = PlatformDataProvider().search_appstore(query="", locale="en", limit=10)

    assert result["total"] == 1
    assert result["items"][0]["key"] == "local-app"
    assert result["warnings"] == ["official_catalog_unavailable: catalog boom"]


def test_provider_lists_services_and_queries_runtime_and_service_logs(monkeypatch):
    calls: dict[str, object] = {}

    class FakeCoreServicesService:
        def collect_services(self):
            calls["list_services"] = True
            return [
                SimpleNamespace(
                    model_dump=lambda: {
                        "key": "apphub-api",
                        "label": "AppHub",
                        "runtime_state": "running",
                        "health_state": "healthy",
                    }
                )
            ]

        def collect_service_logs(self, service_key, query):
            calls["service_logs"] = (service_key, query.model_dump())
            return SimpleNamespace(
                model_dump=lambda: {
                    "service": service_key,
                    "available": True,
                    "entries": [{"message": "service line"}],
                    "unavailable_reason": None,
                }
            )

    class FakeRuntimeLogsService:
        def collect_runtime_logs(self, query):
            calls["runtime_logs"] = query.model_dump()
            return [SimpleNamespace(model_dump=lambda: {"message": "runtime line"})]

    monkeypatch.setattr("src.services.core_services.CoreServicesService", FakeCoreServicesService)
    monkeypatch.setattr("src.services.runtime_logs.RuntimeLogsService", FakeRuntimeLogsService)

    provider = PlatformDataProvider()
    services = provider.list_services()
    assert services["services"][0]["key"] == "apphub-api"
    assert calls["list_services"] is True

    runtime = provider.get_logs(
        source="runtime",
        level="error",
        keyword="failure",
        time_range="24h",
        limit=10,
    )
    assert runtime["source"] == "runtime"
    assert runtime["entries"][0]["message"] == "runtime line"
    assert calls["runtime_logs"] == {
        "level": "error",
        "keyword": "failure",
        "time_range": "24h",
        "limit": 10,
    }

    service = provider.get_logs(
        source="service",
        service_key="gitea",
        level="warning",
        keyword="push",
        time_range="6h",
        limit=5,
    )
    assert service["service"] == "gitea"
    assert service["entries"][0]["message"] == "service line"
    assert calls["service_logs"] == (
        "gitea",
        {"keyword": "push", "level": "warning", "time_range": "6h", "limit": 5},
    )


def test_provider_runtime_logs_unavailable_returns_structured_reason(monkeypatch):
    class FakeRuntimeLogsService:
        def collect_runtime_logs(self, query):
            del query
            raise CustomException(status_code=503, message="Runtime Logs Unavailable", details="unavailable")

    monkeypatch.setattr("src.services.runtime_logs.RuntimeLogsService", FakeRuntimeLogsService)

    result = PlatformDataProvider().get_logs(source="runtime", time_range="15m", limit=5)

    assert result["available"] is False
    assert result["entries"] == []
    assert result["unavailable_reason"] == "Platform runtime logs are currently unavailable"


def test_provider_gets_databases_and_backups_directly(monkeypatch):
    calls: dict[str, object] = {}

    class FakeAppDatabaseManager:
        def get_databases(self, app_id, endpoint_id=None):
            calls["databases"] = (app_id, endpoint_id)
            return SimpleNamespace(
                model_dump=lambda: {
                    "app_id": app_id,
                    "declaration": "v2",
                    "external_active": False,
                    "components": [{"id": "mysql", "driver": "mysql"}],
                }
            )

    class FakeBackupManager:
        def list_snapshots(self, app_id=None):
            calls["backups"] = app_id
            return [
                {
                    "short_id": "abc12345",
                    "time": "2026-12-30T00:00:00Z",
                    "tags": ["wordpress-1"],
                    "summary": {"total_bytes_processed": 1024},
                }
            ]

    monkeypatch.setattr("src.services.app_database_manager.AppDatabaseManager", FakeAppDatabaseManager)
    monkeypatch.setattr("src.services.back_manager.BackupManager", FakeBackupManager)

    provider = PlatformDataProvider()
    databases = provider.get_databases("wordpress-1", 2)
    backups = provider.list_backups("wordpress-1")

    assert calls == {"databases": ("wordpress-1", 2), "backups": "wordpress-1"}
    assert databases["components"][0]["id"] == "mysql"
    assert backups["items"][0]["short_id"] == "abc12345"


def test_provider_gets_app_access_directly(monkeypatch):
    calls: dict[str, object] = {}

    class FakeAppAccessManager:
        def get_access_overview(self, app_id, endpoint_id=None):
            calls["access"] = (app_id, endpoint_id)
            return SimpleNamespace(
                model_dump=lambda: {
                    "app_id": app_id,
                    "requires_definition": False,
                    "profile": {"enabled": True, "default_scheme": "https"},
                    "service_entries": [{"role": "web", "url": "https://example.test/"}],
                    "service_groups": [],
                    "proxy_hosts": [],
                }
            )

    monkeypatch.setattr("src.services.app_access_manager.AppAccessManager", FakeAppAccessManager)

    result = PlatformDataProvider().get_app_access("wordpress-1", 2)

    assert calls == {"access": ("wordpress-1", 2)}
    assert result["service_entries"][0]["url"] == "https://example.test/"


def test_provider_lists_scheduled_tasks_for_owner(monkeypatch):
    calls: dict[str, object] = {}

    class FakeScheduledTaskService:
        def collect_tasks_for_owner(self, owner_id):
            calls["owner"] = owner_id
            return {
                "tasks": [{"task_id": "task-1", "name": "Backup"}],
                "system_tasks": [],
            }

    monkeypatch.setattr("src.services.scheduled_tasks.ScheduledTaskService", FakeScheduledTaskService)

    result = PlatformDataProvider().list_scheduled_tasks("owner-1")

    assert calls == {"owner": "owner-1"}
    assert result["tasks"][0]["task_id"] == "task-1"


def test_provider_gets_volumes_settings_and_upgrade_directly(monkeypatch):
    calls: dict[str, object] = {}

    class FakeAppManger:
        def get_app_by_id(self, app_id, endpoint_id=None, **kwargs):
            calls["volumes"] = (app_id, endpoint_id, kwargs)
            return SimpleNamespace(volumes=[{"Name": "wp-data", "Driver": "local"}])

    class FakeSettingsManager:
        def read_summary(self):
            calls["settings"] = True
            return {"groups": [{"id": "network", "items": []}]}

    class FakeUpgradeManager:
        def status(self):
            calls["upgrade"] = True
            return {"state": "ready", "current_version": "2.4.7"}

    monkeypatch.setattr("src.services.app_manager.AppManger", FakeAppManger)
    monkeypatch.setattr("src.services.settings_manager.SettingsManager", FakeSettingsManager)
    monkeypatch.setattr("src.services.upgrade_manager.UpgradeManager", FakeUpgradeManager)

    provider = PlatformDataProvider()
    volumes = provider.get_app_volumes("wordpress-1", 2)
    settings = provider.get_settings_summary()
    upgrade = provider.get_upgrade_status()

    assert calls["volumes"][0:2] == ("wordpress-1", 2)
    assert calls["volumes"][2] == {
        "reconcile_stale": False,
        "readonly_install_state": True,
        "strict_exists": True,
    }
    assert volumes["items"][0]["Name"] == "wp-data"
    assert settings["groups"][0]["id"] == "network"
    assert upgrade["state"] == "ready"
    assert calls["settings"] is True
    assert calls["upgrade"] is True


def test_context_builder_maps_provider_not_found_to_invalid_app():
    class Provider:
        def diagnose_app(self, app_id, endpoint_id=None, *, lines=1, locale="en"):
            raise CustomException(status_code=404, message="missing", details="APP_NOT_FOUND")

    with pytest.raises(CustomException) as exc_info:
        AiContextBuilder(provider=Provider()).build("myapps", app_id="missing", endpoint_id=1)

    assert exc_info.value.code == "AI_INVALID_APP"
    assert exc_info.value.status_code == 404
