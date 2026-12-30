from __future__ import annotations

import json

import pytest

from src.ai_mcp_server import AiMcpStdioServer
from src.core.exception import CustomException
from src.services.ai_mcp import (
    AiMcpService,
    ai_mcp_token_path,
    ensure_ai_mcp_token,
    verify_ai_mcp_token,
)
from src.services.ai_store import AiStore
from src.services.ai_tools import AiToolRegistry
from src.services.opencode_config import OpenCodeConfigManager


class FakeToolContextBuilder:
    def __init__(self):
        self.calls: list[tuple] = []

    def read_platform_overview(self):
        self.calls.append(("platform",))
        return {"scope": "global", "product": {"version": "2.4.7"}}

    def read_platform_services(self):
        self.calls.append(("platform.services",))
        return {"scope": "services", "services": [{"key": "apphub-api"}], "warnings": []}

    def read_platform_logs(
        self,
        *,
        source="runtime",
        service_key=None,
        level=None,
        keyword=None,
        time_range="1h",
        limit=50,
    ):
        self.calls.append(("platform.logs", source, service_key, level, keyword, time_range, limit))
        return {"scope": "logs", "source": source, "entries": [], "warnings": []}

    def read_installed_apps(self):
        self.calls.append(("apps",))
        return {"apps": [{"app_id": "wordpress-1", "endpoint_id": 1}], "total": 1}

    def read_installed_app(self, app_id, endpoint_id=None):
        self.calls.append(("app", app_id, endpoint_id))
        return {"app": {"app_id": app_id, "endpoint_id": endpoint_id or 1}}

    def diagnose_installed_app(self, app_id, endpoint_id=None, locale=None):
        self.calls.append(("diagnose", app_id, endpoint_id, locale))
        return {"app": {"app_id": app_id}, "findings": []}

    def search_appstore(self, *, query="", locale="en", limit=10):
        self.calls.append(("appstore.search", query, locale, limit))
        return {
            "query": query,
            "items": [{"key": "woocommerce", "trademark": "WooCommerce"}],
            "total": 1,
            "warnings": [],
        }

    def read_app_access(self, app_id, endpoint_id=None):
        self.calls.append(("app_access.get", app_id, endpoint_id))
        return {"scope": "app_access", "app_id": app_id, "entries": [], "services": [], "domains": [], "warnings": []}

    def read_app_databases(self, app_id, endpoint_id=None):
        self.calls.append(("databases.list", app_id, endpoint_id))
        return {"scope": "databases", "app_id": app_id, "components": [], "warnings": []}

    def read_backups(self, *, app_id=None, limit=20):
        self.calls.append(("backups.list", app_id, limit))
        return {"scope": "backups", "app_id": app_id, "items": [], "total": 0, "limit": limit, "warnings": []}

    def read_scheduled_tasks(self, *, owner_id):
        self.calls.append(("scheduled_tasks.list", owner_id))
        return {"scope": "scheduled_tasks", "tasks": [], "system_tasks": [], "warnings": []}

    def read_app_volumes(self, app_id, endpoint_id=None):
        self.calls.append(("files.volumes", app_id, endpoint_id))
        return {"scope": "volumes", "app_id": app_id, "items": [], "warnings": []}

    def read_settings_summary(self):
        self.calls.append(("settings.summary",))
        return {"scope": "settings", "groups": [], "warnings": []}

    def read_upgrade_status(self):
        self.calls.append(("upgrade.status",))
        return {"scope": "upgrade", "state": "ready", "warnings": []}


def test_ai_tool_registry_exposes_read_only_tools_and_validates_arguments():
    builder = FakeToolContextBuilder()
    registry = AiToolRegistry(context_builder=builder)
    tools = registry.list_tools()

    assert [tool["name"] for tool in tools] == [
        "platform.overview",
        "platform.services",
        "platform.logs",
        "apps.list",
        "apps.get",
        "apps.diagnose",
        "app_access.get",
        "appstore.search",
        "databases.list",
        "backups.list",
        "scheduled_tasks.list",
        "files.volumes",
        "settings.summary",
        "upgrade.status",
        "apps.start",
        "apps.restart",
        "apps.stop",
        "apps.install",
        "apps.cancel_install",
        "apps.redeploy",
        "apps.uninstall",
        "app_access.domains_update",
        "app_access.root_url_update",
        "app_access.ports_update",
        "app_access.certs_add",
    ]
    assert all(tool["annotations"]["readOnlyHint"] is True for tool in tools[:14])
    assert all(tool["_meta"]["websoft9/riskLevel"] == "R0" for tool in tools[:14])
    assert tools[14]["annotations"]["readOnlyHint"] is False
    assert tools[14]["_meta"]["websoft9/riskLevel"] == "R1"
    assert tools[15]["annotations"]["readOnlyHint"] is False
    assert tools[15]["_meta"]["websoft9/riskLevel"] == "R2"
    assert tools[16]["annotations"]["readOnlyHint"] is False
    assert tools[16]["_meta"]["websoft9/riskLevel"] == "R2"
    assert all(tool["annotations"]["readOnlyHint"] is False for tool in tools[14:])
    assert tools[20]["_meta"]["websoft9/riskLevel"] == "R3"

    assert registry.execute("platform.overview") == {
        "scope": "global",
        "product": {"version": "2.4.7"},
    }
    assert registry.execute("platform.services")["services"][0]["key"] == "apphub-api"
    logs = registry.execute(
        "platform.logs",
        {
            "source": "service",
            "service_key": "gitea",
            "level": "error",
            "keyword": "push",
            "time_range": "24h",
            "limit": 20,
        },
    )
    assert logs["entries"] == []
    assert builder.calls[-1] == ("platform.logs", "service", "gitea", "error", "push", "24h", 20)
    assert registry.execute("apps.list", {})["total"] == 1
    assert registry.execute("apps.get", {"app_id": "wordpress-1"}) == {
        "app": {"app_id": "wordpress-1", "endpoint_id": 1}
    }
    assert registry.execute(
        "apps.diagnose",
        {"app_id": "wordpress-1", "endpoint_id": 2, "locale": "zh"},
    )["findings"] == []
    assert builder.calls[-1] == ("diagnose", "wordpress-1", 2, "zh")

    appstore = registry.execute(
        "appstore.search",
        {"query": "woocommerce", "locale": "zh", "limit": 5},
    )
    assert appstore["items"][0]["key"] == "woocommerce"
    assert builder.calls[-1] == ("appstore.search", "woocommerce", "zh", 5)

    access = registry.execute("app_access.get", {"app_id": "wordpress-1", "endpoint_id": 2})
    assert access["app_id"] == "wordpress-1"
    assert builder.calls[-1] == ("app_access.get", "wordpress-1", 2)
    databases = registry.execute("databases.list", {"app_id": "wordpress-1", "endpoint_id": 2})
    assert databases["app_id"] == "wordpress-1"
    assert builder.calls[-1] == ("databases.list", "wordpress-1", 2)
    backups = registry.execute("backups.list", {"app_id": "wordpress-1", "limit": 5})
    assert backups["items"] == []
    assert builder.calls[-1] == ("backups.list", "wordpress-1", 5)

    with pytest.raises(CustomException) as scheduled_without_owner:
        registry.execute("scheduled_tasks.list", {})
    assert scheduled_without_owner.value.code == "AI_TOOL_CONTEXT_REQUIRED"
    scheduled = registry.execute(
        "scheduled_tasks.list",
        {},
        owner_id="owner-1",
        session_id="ais_1",
    )
    assert scheduled["tasks"] == []
    assert builder.calls[-1] == ("scheduled_tasks.list", "owner-1")

    volumes = registry.execute("files.volumes", {"app_id": "wordpress-1", "endpoint_id": 2})
    assert volumes["items"] == []
    assert builder.calls[-1] == ("files.volumes", "wordpress-1", 2)
    settings = registry.execute("settings.summary")
    assert settings["groups"] == []
    assert builder.calls[-1] == ("settings.summary",)
    upgrade = registry.execute("upgrade.status")
    assert upgrade["state"] == "ready"
    assert builder.calls[-1] == ("upgrade.status",)

    with pytest.raises(CustomException) as unknown:
        registry.execute("apps.delete", {})
    assert unknown.value.code == "AI_TOOL_NOT_FOUND"

    with pytest.raises(CustomException) as invalid:
        registry.execute("apps.get", {"app_id": "wordpress-1", "unexpected": True})
    assert invalid.value.code == "AI_TOOL_INVALID_ARGUMENT"

    with pytest.raises(CustomException) as missing:
        registry.execute("apps.get", {})
    assert missing.value.code == "AI_TOOL_INVALID_ARGUMENT"

    with pytest.raises(CustomException) as bad_locale:
        registry.execute("apps.diagnose", {"app_id": "wordpress-1", "locale": "fr"})
    assert bad_locale.value.code == "AI_TOOL_INVALID_ARGUMENT"

    with pytest.raises(CustomException) as bad_search_locale:
        registry.execute("appstore.search", {"locale": "fr"})
    assert bad_search_locale.value.code == "AI_TOOL_INVALID_ARGUMENT"

    with pytest.raises(CustomException) as bad_search_limit:
        registry.execute("appstore.search", {"limit": 0})
    assert bad_search_limit.value.code == "AI_TOOL_INVALID_ARGUMENT"

    invalid_log_arguments = [
        {"source": "service"},
        {"source": "runtime", "service_key": "gitea"},
        {"source": "service", "service_key": "unknown"},
        {"source": "invalid"},
        {"level": "fatal"},
        {"time_range": "all"},
        {"limit": 101},
    ]
    for arguments in invalid_log_arguments:
        with pytest.raises(CustomException) as bad_logs:
            registry.execute("platform.logs", arguments)
        assert bad_logs.value.code == "AI_TOOL_INVALID_ARGUMENT"

    for tool_name, arguments in (
        ("app_access.get", {}),
        ("app_access.get", {"app_id": "wordpress-1", "endpoint_id": 0}),
        ("databases.list", {}),
        ("databases.list", {"app_id": "wordpress-1", "endpoint_id": 0}),
        ("files.volumes", {}),
        ("files.volumes", {"app_id": "wordpress-1", "endpoint_id": 0}),
        ("backups.list", {"app_id": "   "}),
        ("backups.list", {"limit": 0}),
        ("backups.list", {"limit": 51}),
    ):
        with pytest.raises(CustomException) as bad_tool:
            registry.execute(tool_name, arguments)
        assert bad_tool.value.code == "AI_TOOL_INVALID_ARGUMENT"


def test_ai_tool_registry_write_tools_execute_directly_with_session_context():
    state = {"status": {"code": 1, "name": "active"}}

    class ExecutionContextBuilder(FakeToolContextBuilder):
        def read_installed_app(self, app_id, endpoint_id=None):
            self.calls.append(("app", app_id, endpoint_id))
            return {
                "app": {
                    "app_id": app_id,
                    "endpoint_id": endpoint_id or 1,
                    "app_name": "wordpress",
                    "status": dict(state["status"]),
                }
            }

    started: list[tuple[str, int]] = []
    restarted: list[tuple[str, int]] = []
    stopped: list[tuple[str, int]] = []

    def start_executor(app_id, endpoint_id):
        started.append((app_id, endpoint_id))
        state["status"] = {"code": 1, "name": "active"}

    def restart_executor(app_id, endpoint_id):
        restarted.append((app_id, endpoint_id))
        state["status"] = {"code": 1, "name": "active"}

    def stop_executor(app_id, endpoint_id):
        stopped.append((app_id, endpoint_id))
        state["status"] = {"code": 0, "name": "inactive"}

    registry = AiToolRegistry(
        context_builder=ExecutionContextBuilder(),
        start_app_executor=start_executor,
        restart_app_executor=restart_executor,
        stop_app_executor=stop_executor,
    )

    with pytest.raises(CustomException) as no_context:
        registry.execute("apps.start", {"app_id": "wordpress-1"})
    assert no_context.value.code == "AI_TOOL_CONTEXT_REQUIRED"

    result = registry.execute(
        "apps.start",
        {"app_id": "wordpress-1"},
        owner_id="owner-1",
        session_id="ais_1",
    )
    assert result == {
        "app_id": "wordpress-1",
        "endpoint_id": 1,
        "status": "started",
        "app_name": "wordpress",
        "app_status": {"code": 1, "name": "active"},
    }
    assert started == [("wordpress-1", 1)]

    restart_result = registry.execute(
        "apps.restart",
        {"app_id": "wordpress-1"},
        owner_id="owner-1",
        session_id="ais_1",
    )
    assert restart_result["status"] == "restarted"
    assert restarted == [("wordpress-1", 1)]

    stop_result = registry.execute(
        "apps.stop",
        {"app_id": "wordpress-1"},
        owner_id="owner-1",
        session_id="ais_1",
    )
    assert stop_result == {
        "app_id": "wordpress-1",
        "endpoint_id": 1,
        "status": "stopped",
        "app_name": "wordpress",
        "app_status": {"code": 0, "name": "inactive"},
    }
    assert stopped == [("wordpress-1", 1)]


def test_ai_tool_registry_install_and_management_write_tools(monkeypatch):
    from types import SimpleNamespace

    import src.services.app_access_manager as access_manager_module
    import src.services.app_install_service as install_service_module
    import src.services.app_manager as app_manager_module
    import src.services.app_status as app_status_module

    class ExecutionContextBuilder(FakeToolContextBuilder):
        def read_installed_app(self, app_id, endpoint_id=None):
            self.calls.append(("app", app_id, endpoint_id))
            return {
                "app": {
                    "app_id": app_id,
                    "endpoint_id": endpoint_id or 3,
                    "app_name": "wordpress",
                    "status": {"name": "active"},
                }
            }

    captured: dict = {}

    def fake_accept_install(payload, endpoint_id):
        captured["install"] = (payload, endpoint_id)
        return SimpleNamespace(
            message="Success",
            details="The app is installing",
            app_id="wpnew",
            tracking_id="track-1",
        )

    monkeypatch.setattr(install_service_module, "accept_store_install", fake_accept_install)
    monkeypatch.setattr(
        app_status_module,
        "request_install_cancel",
        lambda app_id: "track-1" if app_id == "wpnew" else None,
    )

    events: list[tuple] = []

    class FakeAppManager:
        async def redeploy_app(self, app_id, pull_image, endpoint_id):
            events.append(("redeploy", app_id, pull_image, endpoint_id))

        def uninstall_app(self, app_id, purge_data, endpoint_id):
            events.append(("uninstall", app_id, purge_data, endpoint_id))

    monkeypatch.setattr(app_manager_module, "AppManger", FakeAppManager)

    class FakeAccessManager:
        def save_domain_binding(
            self,
            app_id,
            domain_names,
            certificate_id,
            ssl_forced=False,
            proxy_id=None,
            endpoint_id=None,
            *,
            service=None,
            container_port=None,
        ):
            events.append(
                ("domains", app_id, domain_names, certificate_id, ssl_forced, proxy_id, endpoint_id, service, container_port)
            )
            return {"ok": True}

        def update_root_url(self, app_id, domain_name, endpoint_id=None, *, service=None, container_port=None):
            events.append(("root_url", app_id, domain_name, endpoint_id, service, container_port))
            return {"root_url": domain_name, "updated": True}

        def update_group_ports(self, app_id, changes, endpoint_id=None, *, client_host=""):
            events.append(("ports", app_id, changes, endpoint_id))
            return {"status": "redeployed", "updated": changes, "redeployed": True}

        def issue_letsencrypt_certificate(self, app_id, email, domain_names, proxy_id, endpoint_id=None):
            events.append(("cert", app_id, email, domain_names, proxy_id, endpoint_id))
            return {"id": 42, "fallback": False}

    monkeypatch.setattr(access_manager_module, "AppAccessManager", FakeAccessManager)
    registry = AiToolRegistry(context_builder=ExecutionContextBuilder())
    context = {"owner_id": "owner-1", "session_id": "ais_1"}

    installed = registry.execute(
        "apps.install",
        {
            "app_name": "wordpress",
            "dist": "community",
            "version": "6.8",
            "app_id": "wpnew",
            "endpoint_id": 2,
            "proxy_enabled": True,
            "domain_names": ["wp.example.com"],
        },
        **context,
    )
    assert installed == {
        "app_id": "wpnew",
        "tracking_id": "track-1",
        "status": "installing",
        "message": "Success",
        "details": "The app is installing",
    }
    payload, endpoint_id = captured["install"]
    assert payload.app_name == "wordpress"
    assert payload.edition.dist == "community"
    assert payload.edition.version == "6.8"
    assert payload.domain_names == ["wp.example.com"]
    assert endpoint_id == 2

    with pytest.raises(CustomException) as invalid_install:
        registry.execute(
            "apps.install",
            {
                "app_name": "wordpress",
                "dist": "community",
                "version": "6.8",
                "app_id": "wpnew",
                "proxy_enabled": True,
            },
            **context,
        )
    assert invalid_install.value.code == "AI_TOOL_INVALID_ARGUMENT"

    cancelled = registry.execute("apps.cancel_install", {"app_id": "wpnew"}, **context)
    assert cancelled == {"app_id": "wpnew", "status": "cancel_requested", "tracking_id": "track-1"}
    with pytest.raises(CustomException) as not_cancellable:
        registry.execute("apps.cancel_install", {"app_id": "other-app"}, **context)
    assert not_cancellable.value.code == "AI_INVALID_REQUEST"
    assert not_cancellable.value.status_code == 409

    redeployed = registry.execute(
        "apps.redeploy",
        {"app_id": "wpnew", "pull_image": True},
        **context,
    )
    assert redeployed["status"] == "redeployed"
    assert redeployed["pull_image"] is True
    assert redeployed["endpoint_id"] == 3
    assert ("redeploy", "wpnew", True, 3) in events

    uninstalled = registry.execute(
        "apps.uninstall",
        {"app_id": "wpnew"},
        **context,
    )
    assert uninstalled["status"] == "uninstalled"
    assert uninstalled["purge_data"] is False
    assert uninstalled["resulting_state"] == "inactive"
    assert ("uninstall", "wpnew", False, 3) in events

    domains = registry.execute(
        "app_access.domains_update",
        {
            "app_id": "wpnew",
            "domain_names": ["wp.example.com", "www.example.com"],
            "ssl_forced": True,
            "service": "wordpress",
            "container_port": 80,
        },
        **context,
    )
    assert domains["status"] == "updated"
    assert domains["domain_names"] == ["wp.example.com", "www.example.com"]
    assert domains["ssl_forced"] is True
    assert (
        "domains",
        "wpnew",
        ["wp.example.com", "www.example.com"],
        None,
        True,
        None,
        3,
        "wordpress",
        80,
    ) in events

    root_url = registry.execute(
        "app_access.root_url_update",
        {"app_id": "wpnew", "domain_name": "wp.example.com", "service": "wordpress", "container_port": 80},
        **context,
    )
    assert root_url["root_url"] == "wp.example.com"
    assert root_url["updated"] is True
    assert ("root_url", "wpnew", "wp.example.com", 3, "wordpress", 80) in events

    ports = registry.execute(
        "app_access.ports_update",
        {
            "app_id": "wpnew",
            "groups": [
                {"service": "wordpress", "container_port": 80, "mapped_port": 8080},
                {"service": "wordpress", "container_port": 443, "protocol": "tcp", "mapped_port": None},
            ],
        },
        **context,
    )
    assert ports["status"] == "redeployed"
    assert ports["redeployed"] is True
    assert [entry["mapped_port"] for entry in ports["updated"]] == [8080, None]

    certificate = registry.execute(
        "app_access.certs_add",
        {"app_id": "wpnew", "email": "ops@example.com", "domain_names": ["wp.example.com"]},
        **context,
    )
    assert certificate == {
        "app_id": "wpnew",
        "domain_names": ["wp.example.com"],
        "certificate_id": 42,
        "provider": "letsencrypt",
        "status": "issued",
        "fallback": False,
    }
    assert ("cert", "wpnew", "ops@example.com", ["wp.example.com"], None, 3) in events

    with pytest.raises(CustomException) as bad_ports:
        registry.execute(
            "app_access.ports_update",
            {"app_id": "wpnew", "groups": [{"service": "wordpress", "container_port": 80, "mapped_port": 8080, "extra": 1}]},
            **context,
        )
    assert bad_ports.value.code == "AI_TOOL_INVALID_ARGUMENT"

    with pytest.raises(CustomException) as no_context:
        registry.execute("apps.install", {"app_name": "wordpress", "dist": "community", "version": "6.8", "app_id": "wpnew"})
    assert no_context.value.code == "AI_TOOL_CONTEXT_REQUIRED"


def test_ai_mcp_service_resolves_owner_from_opencode_session(tmp_path):
    store = AiStore(tmp_path / "ai.sqlite")
    session = store.create_session(
        opencode_session_id="ses_test",
        owner_id="owner-1",
        scope="global",
        endpoint_id=None,
        app_id=None,
        title="Test",
    )
    registry = AiToolRegistry(context_builder=FakeToolContextBuilder())
    service = AiMcpService(store=store, registry=registry)

    result = service.call_tool(
        opencode_session_id="ses_test",
        tool_name="platform.overview",
        arguments={},
    )
    assert result["ok"] is True
    assert result["tool"] == "platform.overview"
    assert result["risk_level"] == "R0"
    assert result["session_id"] == session["id"]
    assert result["result"]["product"]["version"] == "2.4.7"
    audit = store.list_audit_entries("owner-1")
    assert audit[0]["event_type"] == "tool_call"
    assert audit[0]["tool_name"] == "platform.overview"
    assert audit[0]["status"] == "succeeded"

    with pytest.raises(CustomException) as missing:
        service.call_tool(opencode_session_id="ses_missing", tool_name="platform.overview")
    assert missing.value.code == "AI_SESSION_NOT_FOUND"

    with pytest.raises(CustomException) as no_session:
        service.call_tool(opencode_session_id="", tool_name="platform.overview")
    assert no_session.value.code == "AI_SESSION_REQUIRED"


def test_ai_store_finds_session_by_opencode_id(tmp_path):
    store = AiStore(tmp_path / "ai.sqlite")
    created = store.create_session(
        opencode_session_id="ses_lookup",
        owner_id="owner-2",
        scope="global",
        endpoint_id=None,
        app_id=None,
        title="Lookup",
    )
    found = store.get_session_by_opencode_id("ses_lookup")
    assert found is not None
    assert found["id"] == created["id"]
    assert found["owner_id"] == "owner-2"
    assert store.get_session_by_opencode_id("missing") is None


def test_ai_mcp_token_is_generated_and_verified(tmp_path, monkeypatch):
    token_file = tmp_path / "config" / "apphub" / "ai-mcp-token"
    monkeypatch.setenv("WEBSOFT9_AI_MCP_TOKEN_FILE", str(token_file))
    assert ai_mcp_token_path() == token_file

    token = ensure_ai_mcp_token()
    assert len(token) == 64
    assert token_file.read_text(encoding="utf-8").strip() == token
    assert (token_file.stat().st_mode & 0o777) == 0o640
    assert verify_ai_mcp_token(token) is True
    assert verify_ai_mcp_token("wrong") is False
    assert verify_ai_mcp_token(None) is False
    assert ensure_ai_mcp_token() == token


def _write_token(tmp_path) -> str:
    token_file = tmp_path / "token"
    token_file.write_text("mcp-secret\n", encoding="utf-8")
    return str(token_file)


def test_ai_mcp_stdio_server_initializes_lists_and_forwards_calls(tmp_path):
    calls: list[tuple] = []

    def fake_post(url, payload, token, timeout):
        calls.append((url, payload, token, timeout))
        if payload["tool_name"] == "apps.get":
            return 404, {"message": "Application Not Found", "code": "AI_INVALID_APP"}
        return 200, {
            "ok": True,
            "tool": payload["tool_name"],
            "risk_level": "R0",
            "result": {
                "apps": [
                    {
                        "app_id": "wordpress-1",
                        "app_name": "WordPress",
                        "version": "7.1",
                        "status": {"name": "active"},
                        "proxy_enabled": True,
                    }
                ],
                "warnings": [],
            },
        }

    server = AiMcpStdioServer(
        apphub_url="http://127.0.0.1:8080/api/ai/internal/mcp/call",
        token_path=_write_token(tmp_path),
        http_post=fake_post,
    )

    initialized = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 0,
            "method": "initialize",
            "params": {"protocolVersion": "2025-11-25", "capabilities": {}},
        }
    )
    assert initialized is not None
    assert initialized["result"]["protocolVersion"] == "2025-11-25"
    assert initialized["result"]["capabilities"]["tools"]["listChanged"] is False

    assert server.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert server.handle_message({"jsonrpc": "2.0", "id": 2, "method": "ping"})["result"] == {}

    listed = server.handle_message({"jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": {}})
    assert listed is not None
    assert [tool["name"] for tool in listed["result"]["tools"]] == [
        "platform.overview",
        "platform.services",
        "platform.logs",
        "apps.list",
        "apps.get",
        "apps.diagnose",
        "app_access.get",
        "appstore.search",
        "databases.list",
        "backups.list",
        "scheduled_tasks.list",
        "files.volumes",
        "settings.summary",
        "upgrade.status",
        "apps.start",
        "apps.restart",
        "apps.stop",
        "apps.install",
        "apps.cancel_install",
        "apps.redeploy",
        "apps.uninstall",
        "app_access.domains_update",
        "app_access.root_url_update",
        "app_access.ports_update",
        "app_access.certs_add",
    ]

    called = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "apps.list",
                "arguments": {},
                "_meta": {"ai.opencode/sessionID": "ses_test"},
            },
        }
    )
    assert called is not None
    result = called["result"]
    assert result["isError"] is False
    assert result["structuredContent"] == {
        "apps": [
            {
                "app_id": "wordpress-1",
                "app_name": "WordPress",
                "version": "7.1",
                "status": {"name": "active"},
                "proxy_enabled": True,
            }
        ],
        "warnings": [],
    }
    text = result["content"][0]["text"]
    assert "Installed applications (1)" in text
    assert "WordPress 7.1" in text
    assert "running" in text
    assert "proxy_enabled" not in text
    assert "warnings" not in text
    assert calls[0][1] == {
        "session_id": "ses_test",
        "tool_name": "apps.list",
        "arguments": {},
    }
    assert calls[0][2] == "mcp-secret"

    failed = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {
                "name": "apps.get",
                "arguments": {"app_id": "missing"},
                "_meta": {"ai.opencode/sessionID": "ses_test"},
            },
        }
    )
    assert failed is not None
    assert failed["result"]["isError"] is True
    assert json.loads(failed["result"]["content"][0]["text"])["error"]["code"] == "AI_INVALID_APP"

    no_session = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {"name": "apps.list", "arguments": {}},
        }
    )
    assert no_session is not None
    assert no_session["result"]["isError"] is True
    assert json.loads(no_session["result"]["content"][0]["text"])["error"]["code"] == "AI_SESSION_REQUIRED"


def test_ai_mcp_stdio_server_handles_protocol_errors(tmp_path):
    server = AiMcpStdioServer(
        token_path=_write_token(tmp_path),
        http_post=lambda *args: (200, {"ok": True, "result": {}}),
    )
    parsed = server.handle_line("{not-json")
    assert parsed is not None
    assert parsed["error"]["code"] == -32700

    unknown = server.handle_line('{"jsonrpc":"2.0","id":1,"method":"unknown"}')
    assert unknown is not None
    assert unknown["error"]["code"] == -32601


def test_opencode_template_requires_explicit_approval_for_all_write_tools():
    from pathlib import Path

    from src.services.ai_permissions import tool_permission_action
    from src.services.ai_tools import list_ai_tool_metadata

    template_path = Path(__file__).resolve().parents[2] / "docker" / "opencode" / "opencode.json"
    if not template_path.exists():
        pytest.skip("OpenCode platform template is not available")
    template = json.loads(template_path.read_text(encoding="utf-8"))
    write_actions = {
        tool_permission_action(str(tool["name"]))
        for tool in list_ai_tool_metadata()
        if not tool.get("read_only")
    }
    assert write_actions
    expected_skills = {"websoft9", "appstore", "app-install", "myapps", "app-access"}
    for skill_id in expected_skills:
        assert (template_path.parent / "skills" / skill_id / "SKILL.md").is_file()
    for agent_name in ("websoft9", "opencode"):
        rules = template["agents"][agent_name]["permissions"]
        ask_actions = {rule["action"] for rule in rules if rule.get("effect") == "ask"}
        assert write_actions <= ask_actions
        allowed_skills = {
            rule["resource"]
            for rule in rules
            if rule.get("action") == "skill" and rule.get("effect") == "allow"
        }
        assert expected_skills <= allowed_skills


def test_opencode_platform_config_syncs_mcp_prompt_and_permissions(tmp_path):
    template = {
        "$schema": "https://opencode.ai/config.json",
        "skills": ["/websoft9/opencode/skills"],
        "default_agent": "websoft9",
        "permissions": [{"action": "*", "resource": "*", "effect": "deny"}],
        "mcp": {
            "servers": {
                "websoft9": {
                    "type": "local",
                    "command": ["python3", "-m", "src.ai_mcp_server"],
                    "protocol": "legacy",
                    "codemode": False,
                    "disabled": False,
                }
            }
        },
        "agents": {
            "websoft9": {
                "description": "Websoft9 read-only diagnostic assistant",
                "mode": "primary",
                "system": "Use MCP tools.",
                "steps": 6,
                "permissions": [
                    {"action": "websoft9_*", "resource": "*", "effect": "allow"},
                    {"action": "websoft9_apps_start", "resource": "*", "effect": "ask"},
                    {"action": "websoft9_apps_stop", "resource": "*", "effect": "ask"},
                ],
            },
            "opencode": {
                "description": "OpenCode AI agent provided by Websoft9",
                "mode": "primary",
                "system": "Use MCP tools.",
                "steps": 6,
                "permissions": [
                    {"action": "websoft9_*", "resource": "*", "effect": "allow"},
                    {"action": "websoft9_apps_start", "resource": "*", "effect": "ask"},
                    {"action": "websoft9_apps_stop", "resource": "*", "effect": "ask"},
                ],
            },
        },
    }
    template_path = tmp_path / "template.json"
    template_path.write_text(json.dumps(template), encoding="utf-8")
    config_path = tmp_path / "config" / "opencode.json"
    config_path.parent.mkdir(parents=True)
    config_path.write_text(
        json.dumps(
            {
                "agents": {
                    "websoft9": {
                        "system": "old prompt",
                        "permissions": [
                            {"action": "skill", "resource": "websoft9", "effect": "allow"},
                            {"action": "skill", "resource": "myapps", "effect": "deny"},
                        ],
                    },
                    "opencode": {
                        "system": "old prompt",
                        "permissions": [],
                    },
                }
            }
        ),
        encoding="utf-8",
    )
    manager = OpenCodeConfigManager(config_path=config_path, template_path=template_path)

    assert manager.ensure_platform_config() is True
    config = json.loads(config_path.read_text(encoding="utf-8"))
    assert config["mcp"]["servers"]["websoft9"]["command"] == ["python3", "-m", "src.ai_mcp_server"]
    assert config["agents"]["websoft9"]["system"] == "Use MCP tools."
    assert config["agents"]["websoft9"]["steps"] == 6
    websoft9_permissions = config["agents"]["websoft9"]["permissions"]
    assert {"action": "skill", "resource": "myapps", "effect": "deny"} in websoft9_permissions
    assert websoft9_permissions[-3:] == [
        {"action": "websoft9_*", "resource": "*", "effect": "allow"},
        {"action": "websoft9_apps_start", "resource": "*", "effect": "ask"},
        {"action": "websoft9_apps_stop", "resource": "*", "effect": "ask"},
    ]
    assert config["agents"]["opencode"]["permissions"][-1] == {
        "action": "websoft9_apps_stop",
        "resource": "*",
        "effect": "ask",
    }

    assert manager.ensure_platform_config() is False
    reloaded = json.loads(config_path.read_text(encoding="utf-8"))
    assert [
        p for p in reloaded["agents"]["websoft9"]["permissions"] if p["action"].startswith("websoft9_")
    ] == [
        {"action": "websoft9_*", "resource": "*", "effect": "allow"},
        {"action": "websoft9_apps_start", "resource": "*", "effect": "ask"},
        {"action": "websoft9_apps_stop", "resource": "*", "effect": "ask"},
    ]


def test_opencode_platform_config_merges_new_template_skills(tmp_path):
    template = {
        "$schema": "https://opencode.ai/config.json",
        "skills": ["/websoft9/opencode/skills"],
        "default_agent": "websoft9",
        "permissions": [{"action": "*", "resource": "*", "effect": "deny"}],
        "mcp": {
            "servers": {
                "websoft9": {
                    "type": "local",
                    "command": ["python3", "-m", "src.ai_mcp_server"],
                    "protocol": "legacy",
                    "codemode": False,
                    "disabled": False,
                }
            }
        },
        "agents": {
            "websoft9": {
                "system": "Use MCP tools.",
                "steps": 6,
                "permissions": [
                    {"action": "skill", "resource": "websoft9", "effect": "allow"},
                    {"action": "skill", "resource": "appstore", "effect": "allow"},
                    {"action": "skill", "resource": "app-install", "effect": "allow"},
                    {"action": "skill", "resource": "myapps", "effect": "allow"},
                    {"action": "skill", "resource": "app-access", "effect": "allow"},
                    {"action": "websoft9_*", "resource": "*", "effect": "allow"},
                ],
            },
            "opencode": {
                "system": "Use MCP tools.",
                "steps": 6,
                "permissions": [
                    {"action": "skill", "resource": "websoft9", "effect": "allow"},
                    {"action": "skill", "resource": "appstore", "effect": "allow"},
                    {"action": "skill", "resource": "app-install", "effect": "allow"},
                    {"action": "skill", "resource": "myapps", "effect": "allow"},
                    {"action": "skill", "resource": "app-access", "effect": "allow"},
                    {"action": "websoft9_*", "resource": "*", "effect": "allow"},
                ],
            },
        },
    }
    template_path = tmp_path / "template.json"
    template_path.write_text(json.dumps(template), encoding="utf-8")
    config_path = tmp_path / "config" / "opencode.json"
    config_path.parent.mkdir(parents=True)
    config_path.write_text(
        json.dumps(
            {
                "agents": {
                    "websoft9": {
                        "system": "old",
                        "permissions": [
                            {"action": "skill", "resource": "websoft9", "effect": "allow"},
                            {"action": "skill", "resource": "myapps", "effect": "deny"},
                            {"action": "websoft9_*", "resource": "*", "effect": "allow"},
                        ],
                    },
                    "opencode": {"system": "old", "permissions": []},
                }
            }
        ),
        encoding="utf-8",
    )
    manager = OpenCodeConfigManager(config_path=config_path, template_path=template_path)
    assert manager.ensure_platform_config() is True
    config = json.loads(config_path.read_text(encoding="utf-8"))
    websoft9_permissions = config["agents"]["websoft9"]["permissions"]
    assert {"action": "skill", "resource": "myapps", "effect": "deny"} in websoft9_permissions
    for resource in ("appstore", "app-install", "app-access"):
        assert {"action": "skill", "resource": resource, "effect": "allow"} in websoft9_permissions
    assert websoft9_permissions[-1] == {
        "action": "websoft9_*",
        "resource": "*",
        "effect": "allow",
    }
    opencode_permissions = config["agents"]["opencode"]["permissions"]
    for resource in ("websoft9", "appstore", "app-install", "myapps", "app-access"):
        assert {"action": "skill", "resource": resource, "effect": "allow"} in opencode_permissions
    assert manager.ensure_platform_config() is False
