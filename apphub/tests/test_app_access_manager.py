import io
import json
import sys
import tarfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.schemas.appAccess import AppAccessCandidate, AppAccessProfile
from src.services import app_access_manager as app_access_manager_module
from src.services import app_manager as app_manager_module
from src.services.app_access_manager import AppAccessManager


def test_credential_route_accepts_declared_field_ids(monkeypatch):
    from src.api.v1.routers import app as app_router

    monkeypatch.setattr(app_router.ProductAuthService, "_require_authenticated_operator", lambda *_: None)
    monkeypatch.setattr(
        AppAccessManager,
        "_credential_rules",
        lambda *_: (
            {
                "setup-username": {"source": "instance-config", "literal": "admin"},
                "username-2": {"source": "instance-config", "literal": "operator"},
            },
            None,
        ),
    )
    api = FastAPI()
    api.include_router(app_router.router)
    with TestClient(api) as client:
        prefix = "/apps/sample/access/credentials/"
        for field, expected in [("setup-username", "admin"), ("username-2", "operator")]:
            response = client.post(prefix + field)
            assert response.status_code == 200
            assert response.json()["content"] == expected
            assert response.headers["Cache-Control"] == "no-store"
        assert client.post(prefix + "unknown").status_code == 422


def test_delete_domain_route_redeploys_instead_of_returning_rebuild_header(monkeypatch):
    from src.api.v1.routers import app as app_router

    delete = Mock(side_effect=[True, False])
    monkeypatch.setattr(AppAccessManager, "delete_domain_binding", delete)
    api = FastAPI()
    api.include_router(app_router.router)
    with TestClient(api) as client:
        updated = client.delete("/apps/sample/access/domains/12")
        assert updated.status_code == 204
        assert "X-Websoft9-Rebuild-Required" not in updated.headers
        unchanged = client.delete("/apps/sample/access/domains/13")
        assert unchanged.status_code == 204
        assert "X-Websoft9-Rebuild-Required" not in unchanged.headers


@pytest.mark.parametrize("state", ["running", "exited"])
def test_declared_port_group_keeps_tcp_configuration_separate_from_runtime(state):
    group = AppAccessManager._declared_port_group(
        "storage",
        {"port": 3306},
        [{"scheme": "mysql", "roles": ["db"]}],
        {"ports": ["13306:3306"]},
        "mysql-pilot",
        [{"Names": ["/mysql-pilot"], "State": state, "NetworkSettings": {"Networks": {"websoft9": {}}}}],
    )
    assert group is not None
    assert (group.container_port, group.configured_port, group.mapped_port) == (3306, 13306, None)
    assert group.internal_address == "mysql-pilot:3306"
    assert group.service == "storage"
    assert group.roles == ["db"]
    assert group.entries == group.bindings == []


def test_database_like_requires_single_entry_data_service_and_data_purpose():
    postgres = {
        "services": {
            "postgres": {
                "scope": "public",
                "purpose": "relational-database",
                "ports": [{"port": 5432, "endpoints": [{"scheme": "postgresql", "roles": ["db"]}]}],
            },
            "backup": {"scope": "internal", "purpose": "database-backup"},
        }
    }
    assert AppAccessManager._database_like_port_keys(postgres, {}) == {("postgres", 5432, "tcp")}

    gitea = {
        "services": {
            "gitea": {
                "scope": "public",
                "purpose": "git-hosting",
                "ports": [
                    {"port": 3000, "endpoints": [{"scheme": "http", "roles": ["web"], "path": "/"}]},
                    {"port": 22, "endpoints": [{"scheme": "ssh", "roles": ["ssh"]}]},
                ],
            }
        }
    }
    assert AppAccessManager._database_like_port_keys(gitea, {}) == set()

    clickhouse = {
        "services": {
            "clickhouse": {
                "scope": "public",
                "purpose": "analytical-database",
                "ports": [{"port": 8123, "endpoints": [{"scheme": "http", "roles": ["db"], "path": "/"}]}],
            }
        }
    }
    assert AppAccessManager._database_like_port_keys(clickhouse, {}) == {("clickhouse", 8123, "tcp")}


def test_database_like_http_data_service_still_offers_public_and_internal_addresses():
    container = {
        "Names": ["/clickhouse-demo"],
        "State": "running",
        "Ports": [{"PrivatePort": 8123, "PublicPort": 18123, "Type": "tcp"}],
        "NetworkSettings": {"Networks": {"websoft9": {}}},
    }
    group = AppAccessManager._declared_port_group(
        "clickhouse",
        {"port": 8123, "purpose": "analytical-database"},
        [{"scheme": "http", "roles": ["db"], "path": "/"}],
        {},
        "clickhouse-demo",
        [container],
        public_host="192.0.2.10",
        database_like=True,
    )
    assert group.database_like is True
    assert group.external_address == "192.0.2.10:18123"
    assert group.internal_address == "clickhouse-demo:8123"
    assert group.schemes == ["http"]


def test_non_database_service_group_exposes_its_endpoint_scheme():
    group = AppAccessManager._declared_port_group(
        "activemq",
        {"port": 5672},
        [{"scheme": "amqp", "roles": ["mq"]}],
        {},
        "activemq-demo",
        [],
        public_host="192.0.2.10",
    )
    assert group.database_like is False
    assert group.schemes == ["amqp"]
    assert group.roles == ["mq"]


def test_declared_database_group_exposes_public_and_internal_addresses():
    container = {
        "Names": ["/postgresql-demo"],
        "State": "running",
        "Ports": [{"PrivatePort": 5432, "PublicPort": 19003, "Type": "tcp"}],
        "NetworkSettings": {"Networks": {"websoft9": {}}},
    }
    group = AppAccessManager._declared_port_group(
        "postgres",
        {"port": 5432},
        [{"scheme": "postgresql", "roles": ["db"]}],
        {},
        "postgresql-demo",
        [container],
        public_host="192.0.2.10",
    )
    assert group.mapped_port == 19003
    assert group.external_address == "192.0.2.10:19003"
    assert group.internal_address == "postgresql-demo:5432"

    stopped = AppAccessManager._declared_port_group(
        "postgres",
        {"port": 5432},
        [{"scheme": "postgresql", "roles": ["db"]}],
        {"ports": ["19003:5432"]},
        "postgresql-demo",
        [{**container, "State": "exited", "Ports": []}],
        public_host="192.0.2.10",
    )
    assert stopped.external_address == "192.0.2.10:19003"
    assert stopped.internal_address == "postgresql-demo:5432"

    closed = AppAccessManager._declared_port_group(
        "postgres",
        {"port": 5432},
        [{"scheme": "postgresql", "roles": ["db"]}],
        {},
        "postgresql-demo",
        [{**container, "Ports": []}],
        public_host="192.0.2.10",
    )
    assert closed.external_address is None
    assert closed.internal_address == "postgresql-demo:5432"


@pytest.mark.parametrize("published", [True, False])
def test_stopped_web_service_keeps_configured_addresses(published):
    group = AppAccessManager._declared_port_group(
        "kong",
        {"port": 8001},
        [{"scheme": "http", "roles": ["api"]}],
        {"ports": ["9006:8001"]} if published else {},
        "sample-kong",
        [{"Names": ["/sample-kong"], "State": "exited", "NetworkSettings": {"Networks": {"websoft9": {}}}}],
        public_host="192.0.2.10",
    )
    assert group.domain_scheme == "http"
    assert group.mapped_port is None
    assert [entry.url for entry in group.entries] == (["http://192.0.2.10:9006/"] if published else [])
    assert group.internal_address == (None if published else "sample-kong:8001")


@pytest.mark.parametrize(
    "host,port_rules,state,expected",
    [
        ("192.0.2.10", {}, "running", "http://192.0.2.10:19090/api/"),
        ("2001:db8::1", {}, "running", "http://[2001:db8::1]:19090/api/"),
        ("console.example.test", {}, "running", None),
        ("192.0.2.10", {}, "exited", None),
        ("192.0.2.10", {"requireDomain": True}, "running", None),
        ("192.0.2.10", {"requireHttps": True}, "running", None),
    ],
)
def test_bound_web_entry_also_offers_direct_ip(host, port_rules, state, expected):
    proxy = {
        "id": 12,
        "forward_host": "graylog",
        "forward_port": 9000,
        "domain_names": ["logs.example.test"],
        "certificate_id": 4,
    }
    container = {"Names": ["/graylog"], "State": state, "Ports": [{"PrivatePort": 9000, "PublicPort": 19090, "Type": "tcp"}]}
    group = AppAccessManager._declared_port_group(
        "graylog",
        {"port": 9000, **port_rules},
        [{"scheme": "http", "roles": ["api"], "path": "/api/"}],
        {},
        "graylog",
        [container],
        proxy_hosts=[proxy],
        public_host=host,
    )
    assert group.entries[0].url == "https://logs.example.test/api/"
    assert group.entries[0].direct_url == expected


def test_save_declared_domain_uses_selected_web_port(monkeypatch):
    manager = AppAccessManager()
    redeploy = Mock()
    monkeypatch.setattr(manager, "_redeploy_after_domain_change", redeploy)
    proxy = Mock()
    proxy.return_value.create_proxy_by_app.return_value = {"id": 12}
    proxy.to_proxy_host_response.side_effect = lambda result: result
    monkeypatch.setattr(app_access_manager_module, "ProxyManager", proxy)
    monkeypatch.setattr(app_access_manager_module, "AppManger", Mock())
    monkeypatch.setattr(manager, "_resolve_profile", lambda *_: AppAccessProfile(enabled=False))
    port = {
        "port": 8001,
        "endpoints": [{"scheme": "http", "roles": ["api"]}],
        "bindings": [{"name": "KONG_ADMIN_GUI_API_URL", "value": "{url}"}],
    }
    monkeypatch.setattr(manager, "_read_template", lambda *_: {"services": {"kong": {"scope": "public", "ports": [port]}}})
    repository = Mock()
    repository.read_repo_text_file.return_value = {"sha": "original", "content": ""}
    repository.get_file_raw_from_repo.return_value = "proxy_set_header X-Test 1;\n"
    monkeypatch.setattr(app_access_manager_module, "GiteaManager", lambda: repository)
    group = manager._declared_port_group(
        "kong",
        port,
        port["endpoints"],
        {},
        "sample-kong",
        [{"Names": ["/sample-kong"], "State": "running", "NetworkSettings": {"Networks": {"websoft9": {}}}}],
    )
    monkeypatch.setattr(manager, "get_access_overview", lambda *_: SimpleNamespace(service_groups=[group]))
    assert manager.save_domain_binding("sample", ["api.example.test"], 5, service="kong", container_port=8001) == {"id": 12}
    repository.update_env_variables.assert_called_once_with(
        "sample",
        {"KONG_ADMIN_GUI_API_URL": "https://api.example.test"},
        expected_sha="original",
    )
    redeploy.assert_called_once_with(app_access_manager_module.AppManger(), "sample", None)
    assert proxy.return_value.create_proxy_by_app.call_args.kwargs["forward_port"] == 8001
    assert proxy.return_value.create_proxy_by_app.call_args.kwargs["forward_host"] == "sample-kong"
    assert proxy.return_value.create_proxy_by_app.call_args.kwargs["advanced_config"] == "proxy_set_header X-Test 1;\n"
    repository.update_env_variables.reset_mock()
    repository.read_repo_text_file.return_value["content"] = "KONG_ADMIN_GUI_API_URL=https://api.example.test\n"
    manager._write_declared_domain_environment("sample", SimpleNamespace(env={}), group, "api.example.test", 5)
    repository.update_env_variables.assert_not_called()
    group.primary_domain = "api.example.test"
    manager.save_domain_binding("sample", ["alias.example.test"], 5, service="kong", container_port=8001)
    repository.update_env_variables.assert_not_called()
    assert redeploy.call_count == 1
    with pytest.raises(app_access_manager_module.CustomException) as exc:
        manager.save_domain_binding("sample", ["api.example.test"], None, proxy_id=99, service="kong", container_port=8001)
    assert exc.value.status_code == 404


def test_save_domain_binding_forwards_nginx_proxy_config(monkeypatch):
    manager = AppAccessManager()
    proxy = Mock()
    proxy.return_value.create_proxy_by_app.return_value = {"id": 22}
    proxy.to_proxy_host_response.side_effect = lambda result: result
    monkeypatch.setattr(app_access_manager_module, "ProxyManager", proxy)
    app_manager = Mock()
    app_manager.get_app_by_id.return_value = SimpleNamespace()
    monkeypatch.setattr(app_access_manager_module, "AppManger", lambda: app_manager)
    profile = AppAccessProfile(enabled=True, forward_host="demo-web", forward_port=80, forward_scheme="http")
    monkeypatch.setattr(manager, "_resolve_profile", lambda *_: profile)
    monkeypatch.setattr(manager, "_resolve_builtin_profile", lambda *_: None)
    monkeypatch.setattr(manager, "_get_proxy_hosts", lambda *_: [])
    repository = Mock()
    repository.get_file_raw_from_repo.return_value = "proxy_set_header X-Test 1;\n"
    monkeypatch.setattr(app_access_manager_module, "GiteaManager", lambda: repository)

    assert manager.save_domain_binding("demo", ["demo.example.test"], None) == {"id": 22}
    assert proxy.return_value.create_proxy_by_app.call_args.kwargs["advanced_config"] == "proxy_set_header X-Test 1;\n"


def test_declared_root_url_persists_in_npm_meta_without_changing_env(monkeypatch):
    manager = AppAccessManager()
    proxy = Mock()
    monkeypatch.setattr(app_access_manager_module.ProxyManager, "__init__", lambda self: None)
    monkeypatch.setattr(app_access_manager_module.ProxyManager, "set_primary_domain", proxy.set_primary_domain)
    monkeypatch.setattr(app_access_manager_module.ProxyManager, "clear_primary_domain", proxy.clear_primary_domain)
    port = {"port": 8002, "endpoints": [{"scheme": "http", "roles": ["admin"]}]}
    containers = [{"Names": ["/sample-kong"], "State": "running", "NetworkSettings": {"Networks": {"websoft9": {}}}}]
    hosts = [
        {
            "id": proxy_id,
            "domain_names": [domain],
            "forward_host": "sample-kong",
            "forward_port": 8002,
            "forward_scheme": "http",
            "certificate_id": certificate_id,
            "enabled": True,
            **(({"meta": {"websoft9": {"primary_domain": "first.example.test"}}}) if proxy_id == 3 else {}),
        }
        for proxy_id, domain, certificate_id in [(8, "new.example.test", 2), (3, "first.example.test", 0)]
    ]

    group = manager._declared_port_group("kong", port, port["endpoints"], {}, "sample-kong", containers, proxy_hosts=hosts)
    assert group.primary_domain == "first.example.test"
    monkeypatch.setattr(manager, "get_access_overview", lambda *_: SimpleNamespace(service_groups=[group]))
    monkeypatch.setattr(manager, "_write_declared_domain_environment", Mock())
    assert manager.update_root_url("sample", "new.example.test", service="kong", container_port=8002) == {
        "root_url": "new.example.test",
        "updated": True,
    }
    proxy.set_primary_domain.assert_called_once_with(8, "new.example.test")
    proxy.clear_primary_domain.assert_called_once_with(3)
    hosts[0]["meta"] = {"websoft9": {"primary_domain": "new.example.test"}}
    hosts[1].pop("meta", None)
    refreshed = manager._declared_port_group("kong", port, port["endpoints"], {}, "sample-kong", containers, proxy_hosts=hosts)
    assert refreshed.primary_domain == "new.example.test"
    assert refreshed.entries[0].url == "https://new.example.test/"
    manager._write_declared_domain_environment.assert_not_called()
    with pytest.raises(app_access_manager_module.CustomException) as error:
        manager.update_root_url("sample", "new.example.test", service="kong", container_port=8001)
    assert error.value.status_code == 409


@pytest.mark.parametrize("remove_fails", [False, True])
def test_delete_primary_domain_persists_selected_alias_without_env_binding(monkeypatch, remove_fails):
    from src.schemas.appAccess import AppServiceAccessGroup
    from src.schemas.proxyHosts import ProxyHost

    manager = AppAccessManager()
    group = AppServiceAccessGroup(
        service="kong",
        container_port=8002,
        protocol="tcp",
        roles=[],
        entries=[],
        domain_scheme="http",
        can_set_primary_domain=True,
        primary_domain="current.example.test",
        bindings=[
            ProxyHost(proxy_id=proxy_id, domain_names=[domain], enabled=True)
            for proxy_id, domain in [(1, "current.example.test"), (2, "default.example.test"), (3, "chosen.example.test")]
        ],
    )
    repo = Mock()
    proxy = Mock()
    if remove_fails:
        proxy.remove_proxy_host_by_id.side_effect = RuntimeError("could not remove proxy")
    monkeypatch.setattr(app_access_manager_module, "GiteaManager", lambda: repo)
    monkeypatch.setattr(app_access_manager_module, "ProxyManager", lambda: proxy)
    app = SimpleNamespace(has_service_access=True)
    app_manager = Mock()
    app_manager.get_app_by_id.return_value = app
    monkeypatch.setattr(app_access_manager_module, "AppManger", lambda: app_manager)
    monkeypatch.setattr(manager, "_resolve_profile", lambda *_: AppAccessProfile(enabled=False))
    monkeypatch.setattr(manager, "_get_proxy_hosts", lambda *_: [{"id": 1}])
    monkeypatch.setattr(manager, "get_access_overview", lambda *_, **__: SimpleNamespace(service_groups=[group]))
    if remove_fails:
        with pytest.raises(RuntimeError, match="could not remove proxy"):
            manager.delete_domain_binding("sample", 1, "192.0.2.10:9000", replacement_domain="chosen.example.test")
    else:
        assert not manager.delete_domain_binding("sample", 1, "192.0.2.10:9000", replacement_domain="chosen.example.test")
    proxy.set_primary_domain.assert_called_with(3, "chosen.example.test")
    proxy.remove_proxy_host_by_id.assert_called_with(1)
    repo.write_repo_text_file.assert_not_called()
    repo.update_env_variables.assert_not_called()


def test_delete_last_declared_domain_falls_back_to_published_port(monkeypatch):
    from src.schemas.appAccess import AppServiceAccessGroup
    from src.schemas.proxyHosts import ProxyHost

    manager = AppAccessManager()
    group = AppServiceAccessGroup(
        service="wordpress",
        container_port=80,
        protocol="tcp",
        roles=[],
        entries=[],
        domain_scheme="http",
        domain_updates_environment=True,
        can_set_primary_domain=True,
        mapped_port=9004,
        primary_domain="old.example.test",
        bindings=[ProxyHost(proxy_id=5, domain_names=["old.example.test"], enabled=True)],
    )
    app = SimpleNamespace(has_service_access=True, env={})
    repository = Mock()
    env_content = "WP_HOME='https://old.example.test'\nWP_SITEURL='https://old.example.test'\n"
    repository.read_repo_text_file.return_value = {"sha": ".env-before", "content": env_content}
    repository.write_repo_text_file.return_value = {"sha": "after"}
    repository.update_env_variables.return_value = {"sha": "env-after"}
    proxy = Mock()
    monkeypatch.setattr(app_access_manager_module, "GiteaManager", lambda: repository)
    monkeypatch.setattr(app_access_manager_module, "ProxyManager", lambda: proxy)
    monkeypatch.setattr(manager, "_resolve_profile", lambda *_: AppAccessProfile(enabled=False))
    monkeypatch.setattr(
        manager,
        "_get_proxy_hosts",
        lambda *_: [
            {"id": 5, "forward_host": "wordpress-8iuaj", "forward_port": 80, "domain_names": ["old.example.test"]},
        ],
    )
    monkeypatch.setattr(manager, "get_access_overview", lambda *_, **__: SimpleNamespace(service_groups=[group]))
    monkeypatch.setattr(
        manager,
        "_read_template",
        lambda *_: {
            "services": {
                "wordpress": {
                    "scope": "public",
                    "ports": [
                        {
                            "port": 80,
                            "protocol": "tcp",
                            "bindings": [{"name": "WP_HOME", "value": "{url}"}, {"name": "WP_SITEURL", "value": "{url}"}],
                            "endpoints": [{"scheme": "http", "roles": ["web"], "path": "/"}],
                        }
                    ],
                }
            }
        },
    )
    app_manager = Mock()
    app_manager.get_app_by_id.return_value = app
    app_manager.redeploy_app = AsyncMock()
    monkeypatch.setattr(app_access_manager_module, "AppManger", lambda: app_manager)

    manager.delete_domain_binding("wordpress-8iuaj", 5, "47.120.56.232:443")

    repository.update_env_variables.assert_called_once_with(
        "wordpress-8iuaj",
        {"WP_HOME": "http://47.120.56.232:9004", "WP_SITEURL": "http://47.120.56.232:9004"},
        expected_sha=".env-before",
    )
    repository.write_repo_text_file.assert_not_called()
    app_manager.redeploy_app.assert_awaited_once_with("wordpress-8iuaj", False, None)
    proxy.remove_proxy_host_by_id.assert_called_once_with(5)


@pytest.mark.parametrize(
    "remove_id,has_alias,published,fail_proxy,expected",
    [
        (12, True, False, False, "https://next.example.test"),
        (13, True, False, False, None),
        (12, False, True, False, "http://192.0.2.10:19090"),
        (12, False, "configured", False, "http://192.0.2.10:19090"),
        (12, False, "publish", False, "http://192.0.2.10:19090"),
        (12, False, "publish", True, "http://192.0.2.10:19090"),
        (12, False, False, False, None),
        (12, True, False, True, "https://next.example.test"),
    ],
)
def test_delete_declared_domain_preserves_an_application_address(
    monkeypatch, remove_id, has_alias, published, fail_proxy, expected
):
    manager = AppAccessManager()
    app_manager = Mock()
    app_manager.return_value.get_app_by_id.return_value = SimpleNamespace(env={}, has_service_access=True)
    monkeypatch.setattr(app_access_manager_module, "AppManger", app_manager)
    monkeypatch.setattr(manager, "_resolve_profile", lambda *_: AppAccessProfile(enabled=False))
    port = {
        "port": 8001,
        "endpoints": [{"scheme": "http", "roles": ["api"], "path": "/api/"}],
        "bindings": [{"name": "KONG_ADMIN_GUI_API_URL", "value": "{url}"}],
    }
    monkeypatch.setattr(manager, "_read_template", lambda *_: {"services": {"kong": {"scope": "public", "ports": [port]}}})
    hosts = [
        {
            "id": 12,
            "forward_host": "test-kong",
            "forward_port": 8001,
            "domain_names": ["old.example.test"],
            "meta": {"websoft9": {"primary_domain": "old.example.test"}},
        }
    ]
    if has_alias:
        hosts.append(
            {
                "id": 13,
                "forward_host": "test-kong",
                "forward_port": 8001,
                "domain_names": ["next.example.test"],
                "certificate_id": 9,
            }
        )
    monkeypatch.setattr(manager, "_get_proxy_hosts", lambda *_: hosts)
    container = {
        "Names": ["/test-kong"],
        "State": "exited" if published == "configured" else "running",
        "NetworkSettings": {"Networks": {"websoft9": {}}},
        "Ports": [{"PrivatePort": 8001, "PublicPort": 19090, "Type": "tcp"}] if published is True else [],
    }

    def overview(*_, public_host):
        assert public_host == "192.0.2.10"
        service = {"ports": ["19090:8001/tcp"]} if published == "configured" else {}
        group = manager._declared_port_group(
            "kong", port, port["endpoints"], service, "test-kong", [container], proxy_hosts=hosts, public_host=public_host
        )
        return SimpleNamespace(service_groups=[group])

    monkeypatch.setattr(manager, "get_access_overview", overview)
    repository = Mock()
    original = "KONG_ADMIN_GUI_API_URL=http://old.example.test\n"
    repository.read_repo_text_file.return_value = {"sha": "before", "content": original}
    repository.update_env_variables.return_value = {"sha": "after"}
    monkeypatch.setattr(app_access_manager_module, "GiteaManager", lambda: repository)
    operations = Mock()
    operations.attach_mock(repository.update_env_variables, "write_env")
    proxy = Mock()
    operations.attach_mock(proxy.remove_proxy_host_by_id, "remove_proxy")
    redeploy = AsyncMock()
    operations.attach_mock(redeploy, "redeploy")
    app_manager.return_value.redeploy_app = redeploy
    proxy_factory = Mock(return_value=proxy)
    proxy_factory.to_proxy_host_response = app_access_manager_module.ProxyManager.to_proxy_host_response
    monkeypatch.setattr(app_access_manager_module, "ProxyManager", proxy_factory)

    if published == "publish":
        from src.services import port_allocator

        kong = "    image: 'kong:3'\n" if fail_proxy else "    ports:\n      - '9003:8002/tcp'\n"
        compose = f"services:\n  kong:\n{kong}\n  db:\n    image: 'postgres:16' # pinned\n"
        repository.read_repo_text_file.side_effect = lambda _, path: {
            "sha": "before",
            "content": compose if path == "docker-compose.yml" else original,
        }
        repository.write_repo_text_file.return_value = {"sha": "after"}
        monkeypatch.setattr(port_allocator, "suggest_ports", lambda *_: [{"port": 19090}])
        redeploy.side_effect = [RuntimeError("deploy failure"), None] if fail_proxy else None
        if fail_proxy:
            with pytest.raises(RuntimeError, match="deploy failure"):
                manager.delete_domain_binding("sample", remove_id, "192.0.2.10:9000", fallback="publish")
            proxy.remove_proxy_host_by_id.assert_not_called()
            repository.write_repo_text_file.assert_any_call("sample", "docker-compose.yml", compose, sha="after")
        else:
            assert manager.delete_domain_binding("sample", remove_id, "192.0.2.10:9000", fallback="publish") is False
            assert [entry[0] for entry in operations.mock_calls] == ["write_env", "redeploy", "remove_proxy"]
        updated_compose = repository.write_repo_text_file.call_args_list[0].args[2]
        assert "19090:8001/tcp" in updated_compose
        assert ("image: 'kong:3'" if fail_proxy else "'9003:8002/tcp'") in updated_compose
        assert "\n\n  db:\n    image: 'postgres:16' # pinned\n" in updated_compose
        return

    if not has_alias and not published:
        with pytest.raises(app_access_manager_module.CustomException) as exc:
            manager.delete_domain_binding("sample", remove_id, "192.0.2.10:9000")
        assert exc.value.status_code == 409
        assert operations.mock_calls == []
        return
    if fail_proxy:
        proxy.remove_proxy_host_by_id.side_effect = RuntimeError("proxy failure")
        with pytest.raises(RuntimeError, match="proxy failure"):
            manager.delete_domain_binding("sample", remove_id, "192.0.2.10:9000")
        repository.write_repo_text_file.assert_called_once_with("sample", ".env", original, sha="after")
    else:
        assert manager.delete_domain_binding("sample", remove_id, "192.0.2.10:9000") is False
        repository.write_repo_text_file.assert_not_called()
    expected_calls = ["write_env", "redeploy", "remove_proxy"] if expected else ["remove_proxy"]
    if fail_proxy and expected:
        expected_calls.append("redeploy")
    assert [entry[0] for entry in operations.mock_calls] == expected_calls
    if expected:
        repository.update_env_variables.assert_called_once_with(
            "sample",
            {"KONG_ADMIN_GUI_API_URL": expected},
            expected_sha="before",
        )


def test_publish_wordpress_fallback_uses_declared_service_group(monkeypatch):
    from src.schemas.appAccess import AppServiceAccessGroup
    from src.schemas.proxyHosts import ProxyHost

    manager = AppAccessManager()
    app = SimpleNamespace(app_name="wordpress", has_service_access=True, containers=[])
    profile = AppAccessProfile(forward_host="wordpress-test", forward_port=80)
    group = AppServiceAccessGroup(
        service="wordpress",
        forward_host="wordpress-test",
        container_port=80,
        protocol="tcp",
        roles=[],
        entries=[],
        domain_scheme="http",
        bindings=[ProxyHost(proxy_id=12, domain_names=["old.example.test"], enabled=True)],
    )
    monkeypatch.setattr(manager, "get_access_overview", lambda *_, **__: SimpleNamespace(service_groups=[group]))
    monkeypatch.setattr(app_access_manager_module.ProxyManager, "__init__", lambda self: None)
    proxy = Mock()
    monkeypatch.setattr(app_access_manager_module.ProxyManager, "remove_proxy_host_by_id", proxy.remove_proxy_host_by_id)
    from src.services import port_allocator

    monkeypatch.setattr(port_allocator, "suggest_ports", lambda *_: [{"port": 9007}])
    app_manager = Mock()
    manager._publish_wordpress_fallback(
        app_manager,
        "sample",
        app,
        profile,
        None,
        "192.0.2.10:9000",
        {"id": 12, "forward_host": "wordpress-test", "forward_port": 80, "domain_names": ["old.example.test"]},
        [],
    )
    assert app_manager._write_wordpress_service_url.call_args.args == (
        "sample",
        "http://192.0.2.10:9007",
        False,
        None,
    )
    assert app_manager._write_wordpress_service_url.call_args.kwargs["publish_port"] == 9007
    app_manager._write_wordpress_service_url.call_args.kwargs["after_deploy"]()
    proxy.remove_proxy_host_by_id.assert_called_once_with(12)


def test_services_overview_matches_domain_and_direct_address_without_snapshot(monkeypatch):
    manager = AppAccessManager()
    template = {
        "services": {
            "gateway": {
                "scope": "public",
                "ports": [
                    {
                        "port": 8080,
                        "endpoints": [
                            {"scheme": "http", "roles": ["web"], "path": "/gateway"},
                        ],
                    }
                ],
            },
            "admin": {
                "scope": "public",
                "ports": [
                    {
                        "port": 8080,
                        "endpoints": [
                            {"scheme": "http", "roles": ["admin"], "path": "/admin"},
                        ],
                    }
                ],
            },
            "db": {"scope": "internal", "providers": [{"type": "internal", "driver": "postgresql"}]},
            "migrate": {"scope": "internal", "purpose": "database-migration"},
        }
    }
    app = SimpleNamespace(
        app_name="sample",
        app_dist="community",
        has_service_access=False,
        env={},
        containers=[
            {
                "Names": ["/sample_admin"],
                "State": "running",
                "Labels": {"com.docker.compose.service": "admin"},
                "Ports": [{"PrivatePort": 8080, "PublicPort": 19080, "Type": "tcp"}],
            },
        ],
    )
    monkeypatch.setattr(manager, "_read_template", lambda app_id: template)
    monkeypatch.setattr(manager, "_resolve_profile", lambda *args: AppAccessProfile())
    monkeypatch.setattr(app_manager_module.AppManger, "get_app_by_id", lambda *args, **kwargs: app)
    monkeypatch.setattr(
        app_access_manager_module.AppDatabaseManager,
        "_compose_services",
        lambda *args: {
            "gateway": {"container_name": "sample_gateway"},
            "db": {"container_name": "sample_db", "ports": ["19003:5432"]},
            "migrate": {"container_name": "sample_migrate"},
        },
    )
    monkeypatch.setattr(app_access_manager_module.ProxyManager, "__init__", lambda self: None)
    monkeypatch.setattr(app_access_manager_module.ProxyManager, "get_all_certificates", lambda *_: [])
    monkeypatch.setattr(
        app_access_manager_module.ProxyManager,
        "get_proxy_hosts",
        lambda *args: [
            {
                "id": 1,
                "forward_host": "sample_gateway",
                "forward_port": 8080,
                "domain_names": ["gateway.example.test"],
                "certificate_id": 7,
            },
            {"id": 2, "forward_host": "unrelated", "forward_port": 8080, "domain_names": ["other.example.test"]},
        ],
    )

    overview = manager.get_access_overview("sample", public_host="console.example.test")

    assert [binding.proxy_id for binding in overview.proxy_hosts] == [1]
    assert [
        (group.service, group.forward_host, [binding.proxy_id for binding in group.bindings])
        for group in overview.service_groups
    ] == [
        ("gateway", "sample_gateway", [1]),
        ("admin", "sample_admin", []),
        ("db", "sample_db", []),
    ]
    database_group = overview.service_groups[-1]
    assert (database_group.container_port, database_group.configured_port) == (5432, 19003)
    assert database_group.usage == "postgresql"
    assert [(entry.role, entry.url) for entry in overview.service_entries] == [
        ("web", "https://gateway.example.test/gateway"),
        ("admin", "http://console.example.test:19080/admin"),
    ]


@pytest.mark.parametrize("fail_redeploy,certificate_id", [(False, None), (False, 5), (True, 5)])
def test_wordpress_root_url_updates_only_site_variables(monkeypatch, fail_redeploy, certificate_id):
    manager = app_manager_module.AppManger()
    proxies = Mock(
        return_value=[
            {
                "forward_host": "wordpress_test",
                "forward_port": 80,
                "domain_names": ["next.example.test"],
                "certificate_id": certificate_id,
            }
        ]
    )
    monkeypatch.setattr(manager, "get_proxys_by_app", proxies)
    redeploy = AsyncMock(side_effect=RuntimeError("redeploy failed") if fail_redeploy else None)
    monkeypatch.setattr(manager, "redeploy_app", redeploy)
    env = 'WP_HOME="old.example.test"\nWP_SITEURL="old.example.test"\nWORDPRESS_DB_HOST=wordpress_test-mysql\n'
    template = json.dumps(
        {
            "name": "wordpress",
            "services": {
                "wordpress": {
                    "ports": [
                        {
                            "port": 80,
                            "endpoints": [{"scheme": "http", "roles": ["web"], "path": "/"}],
                        }
                    ]
                }
            },
        }
    )
    repo = Mock()
    repo.get_file_raw_from_repo.side_effect = lambda _, path: template if path == "variables.json" else env
    repo.read_repo_text_file.return_value = {"sha": "env-old", "content": env}
    repo.update_env_variables.return_value = {"sha": "env-new"}
    repo.write_repo_text_file.return_value = {"sha": "env-restored"}
    monkeypatch.setattr(app_manager_module, "GiteaManager", lambda: repo)

    if fail_redeploy:
        with pytest.raises(RuntimeError, match="redeploy failed"):
            manager._update_wordpress_service_root_url("wordpress_test", "next.example.test", 1)
        repo.write_repo_text_file.assert_called_once_with("wordpress_test", ".env", env, sha="env-new")
    else:
        assert manager._update_wordpress_service_root_url("wordpress_test", "next.example.test", 1) == {
            "root_url": "next.example.test",
            "updated": True,
        }
        repo.write_repo_text_file.assert_not_called()
    next_url = f"{'https' if certificate_id else 'http'}://next.example.test"
    repo.update_env_variables.assert_called_once_with(
        "wordpress_test",
        {"WP_HOME": next_url, "WP_SITEURL": next_url},
        expected_sha="env-old",
    )
    redeploy.assert_awaited_once_with("wordpress_test", False, 1)


@pytest.mark.parametrize("proxy_failure", [False, True])
def test_publish_wordpress_port_saves_compose_before_domain_delete(monkeypatch, proxy_failure):
    manager = app_manager_module.AppManger()
    redeploy = AsyncMock()
    monkeypatch.setattr(manager, "redeploy_app", redeploy)
    existing_compose = "services:\n  wordpress:\n    image: wordpress:7.1\n\n  db:\n    image: 'mysql:8' # pinned\n"
    existing_env = 'WP_HOME="https://old.example.test"\n'
    template = json.dumps(
        {
            "name": "wordpress",
            "services": {
                "wordpress": {
                    "ports": [
                        {
                            "port": 80,
                            "endpoints": [{"scheme": "http", "roles": ["web"], "path": "/"}],
                        }
                    ]
                }
            },
        }
    )
    repo = Mock()
    repo.get_file_raw_from_repo.side_effect = lambda _, path: template if path == "variables.json" else existing_env
    repo.read_repo_text_file.side_effect = lambda _, path: {
        "sha": f"{path}-old",
        "content": existing_compose if path == "docker-compose.yml" else existing_env,
    }
    repo.update_env_variables.return_value = {"sha": "env-new"}
    repo.write_repo_text_file.side_effect = lambda _, path, *args, **kwargs: {"sha": f"{path}-new"}
    monkeypatch.setattr(app_manager_module, "GiteaManager", lambda: repo)

    def remove_proxy():
        redeploy.assert_awaited_once()
        if proxy_failure:
            raise RuntimeError("proxy failure")

    if proxy_failure:
        with pytest.raises(RuntimeError, match="proxy failure"):
            manager._write_wordpress_service_url(
                "wordpress", "http://192.0.2.10:9007", False, None, publish_port=9007, after_deploy=remove_proxy
            )
        assert [call.args[2] for call in repo.write_repo_text_file.call_args_list[1:]] == [
            existing_compose,
            existing_env,
        ]
        assert redeploy.await_count == 2
    else:
        assert manager._write_wordpress_service_url(
            "wordpress", "http://192.0.2.10:9007", False, None, publish_port=9007, after_deploy=remove_proxy
        )
    updated_compose = repo.write_repo_text_file.call_args_list[0].args[2]
    assert "9007:80/tcp" in updated_compose
    assert "\n\n  db:\n    image: 'mysql:8' # pinned\n" in updated_compose
    assert repo.update_env_variables.call_args.args[1] == {
        "WP_HOME": "http://192.0.2.10:9007",
        "WP_SITEURL": "http://192.0.2.10:9007",
    }


def test_wordpress_root_url_does_not_redeploy_when_full_url_matches(monkeypatch):
    manager = app_manager_module.AppManger()
    domain = "site.example.test"
    url = f"https://{domain}"
    monkeypatch.setattr(
        manager,
        "get_proxys_by_app",
        lambda *_: [
            {"forward_port": 80, "domain_names": [domain], "certificate_id": 5},
        ],
    )
    redeploy = AsyncMock()
    monkeypatch.setattr(manager, "redeploy_app", redeploy)
    template = json.dumps(
        {
            "name": "wordpress",
            "services": {
                "wordpress": {
                    "ports": [
                        {
                            "port": 80,
                            "endpoints": [{"scheme": "http", "roles": ["web"], "path": "/"}],
                        }
                    ]
                }
            },
        }
    )
    env_content = f'WP_HOME="{url}"\nWP_SITEURL="{url}"\n'
    repo = Mock()
    repo.get_file_raw_from_repo.side_effect = lambda _, path: template if path == "variables.json" else env_content
    repo.read_repo_text_file.return_value = {"sha": "env-old", "content": env_content}
    monkeypatch.setattr(app_manager_module, "GiteaManager", lambda: repo)

    assert manager._update_wordpress_service_root_url("wordpress_test", domain, 1) == {
        "root_url": domain,
        "updated": False,
    }
    repo.update_env_variables.assert_not_called()
    repo.write_repo_text_file.assert_not_called()
    redeploy.assert_not_awaited()


def test_wordpress_root_url_rejects_domain_on_other_port(monkeypatch):
    manager = app_manager_module.AppManger()
    monkeypatch.setattr(
        manager,
        "get_proxys_by_app",
        lambda *_: [
            {"forward_host": "wordpress_test", "forward_port": 3306, "domain_names": ["db.example.test"]},
        ],
    )
    template = {
        "name": "wordpress",
        "services": {
            "wordpress": {
                "ports": [
                    {
                        "port": 80,
                        "endpoints": [{"scheme": "http", "roles": ["web"], "path": "/"}],
                    }
                ]
            }
        },
    }
    monkeypatch.setattr(manager, "_read_installed_template", lambda *_: template)
    monkeypatch.setattr(app_manager_module, "read_installed_env", lambda *_: {})
    with pytest.raises(app_manager_module.CustomException, match="Invalid Request"):
        manager._update_wordpress_service_root_url("wordpress_test", "db.example.test", 1)


@pytest.mark.parametrize(
    "proxied,hosts,expected",
    [
        (False, [], "http://192.0.2.10:9005"),
        (True, [{"domain_names": ["new.example.test"], "certificate_id": 4}], "https://new.example.test"),
    ],
)
def test_services_access_uses_declared_paths_and_current_proxy(proxied, hosts, expected):
    metadata = {
        "service_access": {
            "base_url": "http://192.0.2.10:9005",
            "proxied": proxied,
            "endpoints": [
                {"roles": ["web"], "path": "/"},
                {"roles": ["admin"], "path": "/wp-admin"},
            ],
        }
    }
    assert [entry.model_dump(exclude_none=True) for entry in AppAccessManager._service_entries(metadata, hosts)] == [
        {"role": "web", "url": f"{expected}/"},
        {"role": "admin", "url": f"{expected}/wp-admin"},
    ]


def test_declared_services_drive_the_service_table():
    services = {
        "graylog": {"container_name": "graylog-demo"},
        "mongodb": {"container_name": "graylog-demo-mongodb"},
        "undeclared": {"container_name": "graylog-demo-extra"},
    }
    declarations = {
        "graylog": {"scope": "public"},
        "mongodb": {"providers": [{"type": "internal", "driver": "mongodb"}]},
    }
    groups = AppAccessManager._supplementary_service_groups(services, "graylog", [], declarations)
    assert [group.service for group in groups] == ["mongodb"]
    assert groups[0].container_port == 27017


def test_access_descriptions_keep_service_and_transport_boundaries():
    purposes, usages = AppAccessManager._declared_access_descriptions(
        {
            "graylog": {
                "purpose": "log-management",
                "ports": [
                    {"port": "${SYSLOG_PORT}", "usage": "tcp-input"},
                    {"port": 5140, "protocol": "udp", "usage": "udp-input"},
                    {"port": "${UNSET_PORT}", "usage": "unresolved-input"},
                ],
            },
            "datanode": {"purpose": "search"},
            "mongodb": {"scope": "internal"},
        },
        {"SYSLOG_PORT": "5140"},
    )
    assert purposes == {"graylog": "log-management", "datanode": "search"}
    assert usages == {("graylog", 5140, "tcp"): "tcp-input", ("graylog", 5140, "udp"): "udp-input"}


def test_native_graylog_uses_every_declared_endpoint(monkeypatch):
    template = {
        "services": {
            "graylog": {
                "ports": [
                    {
                        "port": 9000,
                        "endpoints": [
                            {"scheme": "http", "roles": ["dashboard"], "path": "/"},
                            {"scheme": "http", "roles": ["api"], "path": "/api/"},
                        ],
                    },
                    {"port": 5044, "protocol": "tcp"},
                ]
            }
        }
    }
    app = SimpleNamespace(
        app_name="graylog",
        app_dist="community",
        has_service_access=True,
        env={},
        containers=[{"Names": ["/graylog-demo"], "State": "running", "NetworkSettings": {"Networks": {"websoft9": {}}}}],
    )
    hosts = [
        {
            "id": 1,
            "forward_host": "graylog-demo",
            "forward_port": 9000,
            "domain_names": ["graylog.example.test"],
            "enabled": True,
            "meta": {"websoft9": {"primary_domain": "graylog.example.test"}},
        }
    ]
    manager = AppAccessManager()
    monkeypatch.setattr(manager, "_read_template", lambda *_: template)
    monkeypatch.setattr(
        manager, "_resolve_profile", lambda *_: AppAccessProfile(enabled=True, forward_host="graylog-demo", forward_port=9000)
    )
    monkeypatch.setattr(manager, "_get_proxy_hosts", lambda *a, **k: hosts)
    monkeypatch.setattr(manager, "_credential_rules", lambda *a, **k: ({}, None))
    monkeypatch.setattr(manager, "_login_help", lambda *a, **k: None)
    monkeypatch.setattr(manager, "_cli_commands", lambda *a, **k: [])
    monkeypatch.setattr(app_access_manager_module.AppManger, "get_app_by_id", lambda *a, **k: app)
    monkeypatch.setattr(app_access_manager_module, "read_installed_env", lambda *_: {})
    monkeypatch.setattr(
        app_access_manager_module.AppDatabaseManager,
        "_compose_services",
        lambda *a: {"graylog": {"container_name": "graylog-demo"}},
    )
    monkeypatch.setattr(app_access_manager_module.ProxyManager, "__init__", lambda self: None)
    monkeypatch.setattr(app_access_manager_module.ProxyManager, "get_all_certificates", lambda *_: [])
    monkeypatch.setattr(app_access_manager_module.ProxyManager, "get_proxy_hosts", lambda *a: hosts)

    overview = manager.get_access_overview("graylog-demo", public_host="192.0.2.10")

    assert [entry.model_dump(exclude_none=True) for entry in overview.service_entries] == [
        {"role": "dashboard", "url": "http://graylog.example.test/"},
        {"role": "api", "url": "http://graylog.example.test/api/"},
    ]


def test_declared_endpoint_roles_are_sanitized():
    metadata = {
        "service_access": {
            "base_url": "http://192.0.2.10:9005",
            "proxied": False,
            "endpoints": [
                {"roles": ["api", "Not A Role", "api"], "path": "/api/"},
            ],
        }
    }
    assert [entry.model_dump(exclude_none=True) for entry in AppAccessManager._service_entries(metadata, [])] == [
        {"role": "api", "url": "http://192.0.2.10:9005/api/"},
    ]


def test_declared_access_group_keeps_only_bindings_for_its_port():
    declaration = {
        "port": 80,
        "endpoints": [
            {"scheme": "http", "roles": ["web"], "path": "/"},
            {"scheme": "http", "roles": ["admin"], "path": "/wp-admin"},
        ],
    }
    containers = [
        {
            "Names": ["/wordpress_example"],
            "State": "running",
            "NetworkSettings": {"Networks": {"websoft9": {}}},
            "Ports": [{"PrivatePort": 80, "PublicPort": 9003, "Type": "tcp"}],
        }
    ]
    hosts = [
        {"id": 1, "forward_host": "wordpress_example", "forward_port": 443, "domain_names": ["other.example.test"]},
        {"id": 2, "forward_host": "wordpress_example", "forward_port": 80, "domain_names": ["alternate.example.test"]},
        {
            "id": 3,
            "forward_host": "wordpress_example",
            "forward_port": 80,
            "domain_names": ["preferred.example.test"],
            "certificate_id": 5,
            "meta": {"websoft9": {"primary_domain": "preferred.example.test"}},
        },
    ]
    group = AppAccessManager._declared_port_group(
        "wordpress",
        declaration,
        declaration["endpoints"],
        {},
        "wordpress_example",
        containers,
        proxy_hosts=hosts,
    )
    assert (group.service, group.container_port, group.protocol, group.mapped_port) == ("wordpress", 80, "tcp", 9003)
    assert group.roles == ["web", "admin"]
    assert [binding.proxy_id for binding in group.bindings] == [2, 3]
    assert group.primary_domain == "preferred.example.test"
    assert [entry.url for entry in group.entries] == [
        "https://preferred.example.test/",
        "https://preferred.example.test/wp-admin",
    ]


@pytest.mark.parametrize(
    "state,network,expected",
    [
        ("running", "websoft9", "wordpress-example:80"),
        ("exited", "websoft9", "wordpress-example:80"),
        ("running", "bridge", None),
    ],
)
def test_declared_access_group_reports_running_container_on_shared_network(state, network, expected):
    declaration = {"port": 80, "endpoints": [{"scheme": "http", "roles": ["web"], "path": "/"}]}
    containers = [{"Names": ["/wordpress-example"], "State": state, "NetworkSettings": {"Networks": {network: {}}}}]
    group = AppAccessManager._declared_port_group(
        "wordpress",
        declaration,
        declaration["endpoints"],
        {},
        "wordpress-example",
        containers,
    )
    assert group.internal_address == expected
    assert group.entries == []


@pytest.mark.parametrize(
    "mapping,expected",
    [
        ("9003:80", 9003),
        ("127.0.0.1:9003:80/tcp", 9003),
        ("9003:80/udp", None),
        ({"target": 80, "published": "9003"}, 9003),
    ],
)
def test_configured_service_port_is_read_without_runtime_containers(mapping, expected):
    assert AppAccessManager._configured_service_port({"ports": [mapping]}, 80) == expected


def test_supplementary_services_use_installed_compose_and_actual_port():
    candidates = [
        AppAccessCandidate(
            container_name="wordpress-demo-mysql",
            forward_host="wordpress-demo-mysql",
            forward_port=3306,
            published_ports=["19033:3306"],
        )
    ]
    wordpress = {"wordpress": {"image": "wordpress"}}
    assert AppAccessManager._supplementary_service_groups(wordpress, "wordpress", candidates) == []
    services = {**wordpress, "mysql": {"container_name": "wordpress-demo-mysql"}, "worker": {"image": "worker"}}
    declarations = {"mysql": {"providers": [{"type": "internal", "driver": "mysql"}]}}
    groups = AppAccessManager._supplementary_service_groups(services, "wordpress", candidates, declarations)
    assert [group.service for group in groups] == ["mysql"]
    mysql = groups[0]
    assert (mysql.service, mysql.container_port, mysql.mapped_port) == ("mysql", 3306, 19033)
    assert mysql.roles == mysql.entries == mysql.bindings == []


def test_supplementary_services_share_one_rule_across_services_packages():
    services = {
        "graylog": {"container_name": "graylog-demo"},
        "mongodb": {"container_name": "graylog-demo-mongodb"},
        "datanode": {"container_name": "graylog-demo-datanode"},
    }
    declarations = {
        "mongodb": {"providers": [{"type": "internal", "driver": "mongodb"}]},
        "datanode": {"scope": "none"},
    }
    candidates = [
        AppAccessCandidate(
            container_name="graylog-demo-mongodb", forward_host="graylog-demo-mongodb", forward_port=27017, published_ports=[]
        )
    ]
    [mongodb] = AppAccessManager._supplementary_service_groups(services, {"graylog"}, candidates, declarations)
    assert (mongodb.container_port, mongodb.protocol) == (27017, "tcp")


def test_runtime_credentials_only_discover_supported_sources_and_login_help(monkeypatch):
    template = {
        "credentials": {"token": {"source": "container-log"}, "password": {"source": "container-env"}},
        "help": {"login": "Use setup token", "db": "Ignore database hint"},
    }
    monkeypatch.setattr(
        app_access_manager_module,
        "GiteaManager",
        lambda: SimpleNamespace(get_file_raw_from_repo=lambda *args: json.dumps(template)),
    )
    rules, help_text = AppAccessManager()._credential_rules("portainer_demo", SimpleNamespace(app_name="portainer"))
    assert list(rules) == ["token"]
    assert help_text == "Use setup token"
    static_only = {
        "credentials": {
            "username": {"source": "inline", "value": "admin"},
            "password": {"source": "container-env", "name": "W9_LOGIN_PASSWORD"},
        }
    }
    monkeypatch.setattr(
        app_access_manager_module,
        "GiteaManager",
        lambda: SimpleNamespace(get_file_raw_from_repo=lambda *args: json.dumps(static_only)),
    )
    assert AppAccessManager()._credential_rules("static_demo", SimpleNamespace(app_name="custom")) == ({}, None)


def test_native_credentials_keep_declaration_kind_note_and_endpoint_roles(monkeypatch):
    template = {
        "services": {
            "graylog": {
                "ports": [
                    {
                        "port": 9000,
                        "endpoints": [
                            {
                                "roles": ["dashboard"],
                                "path": "/",
                                "credentials": [
                                    {
                                        "type": "initial",
                                        "username": {"source": "literal", "value": "admin"},
                                        "password": {"source": "log", "value": "password '([^']+)'"},
                                        "note": "Read the temporary password.",
                                    },
                                    {
                                        "type": "login",
                                        "username": {"source": "literal", "value": "admin"},
                                        "password": {"source": "env", "value": "GRAYLOG_ROOT_PASSWORD"},
                                        "note": "Sign in with the root account.",
                                    },
                                ],
                            },
                            {"roles": ["api"], "path": "/api/"},
                        ],
                    }
                ]
            }
        }
    }
    monkeypatch.setattr(
        app_access_manager_module,
        "GiteaManager",
        lambda: SimpleNamespace(get_file_raw_from_repo=lambda *args: json.dumps(template)),
    )
    app = SimpleNamespace(app_name="graylog", has_service_access=True)
    rules, _ = AppAccessManager()._credential_rules("graylog_demo", app)
    assert rules["setup-password"]["kind"] == "initial"
    assert rules["setup-password"]["roles"] == ["dashboard"]
    assert rules["setup-password"]["note"] == "Read the temporary password."
    assert rules["password"]["kind"] == "login"
    assert rules["password"]["roles"] == ["dashboard"]
    assert rules["username"]["kind"] == "login"


def test_endpoint_credentials_do_not_require_snapshot_and_resolve_service_env(monkeypatch):
    template = {
        "name": "sample",
        "services": {
            name: {
                "ports": [
                    {
                        "endpoints": [
                            {
                                "roles": [role],
                                "credentials": [
                                    {"type": "login", "password": {"source": "env", "value": "APP_PASSWORD"}},
                                ],
                            }
                        ]
                    }
                ]
            }
            for name, role in (("main", "web"), ("console", "admin"))
        },
    }
    manager = AppAccessManager()
    monkeypatch.setattr(manager, "_read_template", lambda app_id: template)
    database = app_access_manager_module.AppDatabaseManager
    monkeypatch.setattr(database, "_project_env", lambda *args: {"APP_PASSWORD": "project-placeholder"})
    monkeypatch.setattr(database, "_compose_services", lambda *args: {})
    monkeypatch.setattr(database, "_compose_env", lambda self, app_id, services, name, env: {"APP_PASSWORD": name})

    rules, _ = manager._credential_rules("sample", SimpleNamespace(app_name="sample", has_service_access=False))

    assert {field: rule["roles"] for field, rule in rules.items()} == {"password": ["web"], "password-2": ["admin"]}
    assert manager.resolve_credential("sample", "password-2").content == "console"


def test_staged_initial_and_login_credentials_discover_initial_runtime_rules(monkeypatch):
    graylog_template = {
        "credentials": {
            "initial": {
                "username": {"source": "inline", "value": "admin"},
                "password": {
                    "source": "container-log",
                    "match": "regex",
                    "pattern": "username 'admin' and password '([^']+)'",
                    "group": 1,
                },
            },
            "login": {
                "username": {"source": "inline", "value": "admin"},
                "password": {"source": "container-env", "name": "W9_LOGIN_PASSWORD"},
            },
        },
        "help": {"login": "First run: read the temporary admin password from the container logs"},
    }
    app = SimpleNamespace(app_name="graylog", endpointId=1, containers=[{"Id": "main", "Names": ["/graylog_demo"]}])
    log_payload = b"Initial configuration is accessible at 0.0.0.0:9000, with username 'admin' and password 'temp-secret'.\n"
    monkeypatch.setattr(app_access_manager_module, "AppManger", lambda: SimpleNamespace(get_app_by_id=lambda *args: app))
    monkeypatch.setattr(
        app_access_manager_module,
        "GiteaManager",
        lambda: SimpleNamespace(get_file_raw_from_repo=lambda *args: json.dumps(graylog_template)),
    )
    monkeypatch.setattr(
        app_access_manager_module,
        "PortainerManager",
        lambda: SimpleNamespace(portainer=SimpleNamespace(read_container_output=lambda *args: log_payload)),
    )
    manager = AppAccessManager()

    rules, help_text = manager._credential_rules("graylog_demo", app)
    assert list(rules) == ["password"]
    assert rules["password"]["source"] == "container-log"
    assert help_text == graylog_template["help"]["login"]
    result = manager.resolve_credential("graylog_demo", "password", 1)
    assert result.status == "ready"
    assert "temp-secret" in (result.content or "")


def test_runtime_log_returns_all_original_content_and_reports_missing_initialization(monkeypatch):
    app = SimpleNamespace(app_name="dsh", endpointId=7, containers=[{"Id": "owned", "Names": ["/dsh_demo"]}])
    template = {
        "credentials": {"token": {"source": "container-log", "match": "regex", "pattern": "token=([^\\s]+)", "group": 1}}
    }
    output = {"raw": b"startup\ntoken=DEMO\nlater output\n"}
    calls = []

    def read_output(*args):
        calls.append(args)
        return output["raw"]

    monkeypatch.setattr(app_access_manager_module, "AppManger", lambda: SimpleNamespace(get_app_by_id=lambda *args: app))
    monkeypatch.setattr(
        app_access_manager_module,
        "GiteaManager",
        lambda: SimpleNamespace(get_file_raw_from_repo=lambda *args: json.dumps(template)),
    )
    monkeypatch.setattr(
        app_access_manager_module,
        "PortainerManager",
        lambda: SimpleNamespace(portainer=SimpleNamespace(read_container_output=read_output)),
    )
    manager = AppAccessManager()
    result = manager.resolve_credential("dsh_demo", "token", 7)
    assert result.status == "ready"
    assert result.content == output["raw"].decode()
    assert calls[0][:3] == (7, "owned", "logs")
    assert calls[0][3]["tail"] == "all"
    output["raw"] = b"only later output"
    result = manager.resolve_credential("dsh_demo", "token", 7)
    assert result.status == "unavailable"
    assert result.content is None


def test_runtime_log_decoder_preserves_order_and_handles_tty():
    def frame(stream, payload):
        return bytes([stream, 0, 0, 0]) + len(payload).to_bytes(4, "big") + payload

    assert AppAccessManager._decode_container_logs(frame(1, b"hello\n") + frame(2, b"warning\n")) == "hello\nwarning\n"
    assert AppAccessManager._decode_container_logs(b"plain tty output") == "plain tty output"


def test_endpoint_log_lines_rule_is_discovered_without_regex_value(monkeypatch):
    template = {
        "services": {
            "dsh": {
                "ports": [
                    {
                        "endpoints": [
                            {
                                "roles": ["web"],
                                "credentials": [
                                    {
                                        "type": "token",
                                        "token": {"source": "log", "lines": 50},
                                        "note": "Read token from logs.",
                                    },
                                ],
                            }
                        ]
                    }
                ]
            }
        }
    }
    monkeypatch.setattr(
        app_access_manager_module,
        "GiteaManager",
        lambda: SimpleNamespace(get_file_raw_from_repo=lambda *args: json.dumps(template)),
    )

    rules, _ = AppAccessManager()._credential_rules("dsh_demo", SimpleNamespace(app_name="dsh"))

    assert rules["token"]["source"] == "container-log"
    assert rules["token"]["match"] == "lines"
    assert rules["token"]["lines"] == 50
    assert rules["token"]["roles"] == ["web"]


def test_runtime_log_lines_read_from_start_and_limit_to_declared_lines(monkeypatch):
    app = SimpleNamespace(
        app_name="dsh",
        endpointId=7,
        containers=[
            {"Id": "owned", "Names": ["/dsh_demo"], "Labels": {"com.docker.compose.service": "dsh"}},
        ],
    )
    template = {
        "services": {
            "dsh": {
                "ports": [
                    {
                        "endpoints": [
                            {
                                "roles": ["web"],
                                "credentials": [
                                    {"type": "token", "token": {"source": "log", "lines": 2}},
                                ],
                            }
                        ]
                    }
                ]
            }
        }
    }
    calls = []

    class FakePortainerAPI:
        def get_container_started_at(self, endpoint_id, container_id):
            return "2026-12-22T08:09:02.19468465Z"

        def read_container_logs_bounded(self, endpoint_id, container_id, params, max_bytes, timeout_seconds):
            calls.append((endpoint_id, container_id, params, max_bytes, timeout_seconds))
            payload = b"line-1\nline-2\nline-3\n"
            raw = bytes([1, 0, 0, 0]) + len(payload).to_bytes(4, "big") + payload
            return raw, False

    monkeypatch.setattr(app_access_manager_module, "AppManger", lambda: SimpleNamespace(get_app_by_id=lambda *args: app))
    monkeypatch.setattr(
        app_access_manager_module,
        "GiteaManager",
        lambda: SimpleNamespace(get_file_raw_from_repo=lambda *args: json.dumps(template)),
    )
    monkeypatch.setattr(
        app_access_manager_module,
        "PortainerManager",
        lambda: SimpleNamespace(portainer=FakePortainerAPI()),
    )
    manager = AppAccessManager()

    result = manager.resolve_credential("dsh_demo", "token", 7)

    assert result.status == "ready"
    assert result.content == "line-1\nline-2"
    assert calls[0][0:2] == (7, "owned")
    assert calls[0][2]["tail"] == "all"
    assert calls[0][2]["since"] == "1797926942.194684"


def test_runtime_file_reads_only_regular_template_file_and_rejects_other_containers(monkeypatch):
    app = SimpleNamespace(app_name="jenkins", endpointId=1, containers=[{"Id": "main", "Names": ["/jenkins_demo"]}])
    rule = {"source": "container-file", "path": "/var/jenkins_home/secrets/initialAdminPassword", "format": "text"}
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w") as bundle:
        member = tarfile.TarInfo("initialAdminPassword")
        member.size = len(b"DEMO-PASSWORD\n")
        bundle.addfile(member, io.BytesIO(b"DEMO-PASSWORD\n"))
    calls = []

    def read_output(*args):
        calls.append(args)
        return raw.getvalue()

    monkeypatch.setattr(app_access_manager_module, "AppManger", lambda: SimpleNamespace(get_app_by_id=lambda *args: app))
    monkeypatch.setattr(
        app_access_manager_module,
        "GiteaManager",
        lambda: SimpleNamespace(get_file_raw_from_repo=lambda *args: json.dumps({"credentials": {"password": rule}})),
    )
    monkeypatch.setattr(
        app_access_manager_module,
        "PortainerManager",
        lambda: SimpleNamespace(portainer=SimpleNamespace(read_container_output=read_output)),
    )
    manager = AppAccessManager()
    assert manager.resolve_credential("jenkins_demo", "password").content == "DEMO-PASSWORD"
    assert calls[0][3] == {"path": rule["path"]}
    app.containers = [{"Id": "other", "Names": ["/unrelated"]}]
    assert manager.resolve_credential("jenkins_demo", "password").error_code == "container_unavailable"
    assert len(calls) == 1
    app.containers = [{"Id": "main", "Names": ["/jenkins_demo"]}]
    rule["path"] = "/unsafe/../secret"
    assert manager.resolve_credential("jenkins_demo", "password").error_code == "invalid_rule"
    assert len(calls) == 1


def test_runtime_errors_do_not_return_partial_content_or_exception_secrets(monkeypatch):
    app = SimpleNamespace(app_name="vault", endpointId=1, containers=[{"Id": "main", "Names": ["/vault_demo"]}])
    rule = {"source": "container-log", "match": "regex", "pattern": "Root Token:"}

    def fail_output(*args):
        raise OverflowError("SECRET MUST NOT LEAK")

    monkeypatch.setattr(app_access_manager_module, "AppManger", lambda: SimpleNamespace(get_app_by_id=lambda *args: app))
    monkeypatch.setattr(
        app_access_manager_module,
        "GiteaManager",
        lambda: SimpleNamespace(get_file_raw_from_repo=lambda *args: json.dumps({"credentials": {"token": rule}})),
    )
    monkeypatch.setattr(
        app_access_manager_module,
        "PortainerManager",
        lambda: SimpleNamespace(portainer=SimpleNamespace(read_container_output=fail_output)),
    )
    result = AppAccessManager().resolve_credential("vault_demo", "token")
    assert result.error_code == "output_too_large"
    assert result.content is None
    assert "SECRET" not in result.model_dump_json()


def test_runtime_transport_limits_output_and_closes_response(monkeypatch):
    from src.external.portainer_api import PortainerAPI

    api = PortainerAPI.__new__(PortainerAPI)

    class FakeResponse:
        status_code = 200
        closed = False

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.closed = True

        def iter_content(self, chunk_size):
            yield b"first"
            yield b"second"

    response = FakeResponse()
    monkeypatch.setattr(api, "_container_output_response", lambda *args: response)
    with pytest.raises(OverflowError):
        api.read_container_output(1, "owned", "logs", {}, 8)
    assert response.closed
    response = FakeResponse()
    assert api.read_container_output(1, "owned", "logs", {}, 20) == b"firstsecond"
    assert response.closed
    response.status_code = 404
    assert api.read_container_output(1, "owned", "archive", {}, 20) is None


def test_container_command_transport_uses_tty_and_bounds_output(monkeypatch):
    import sys

    from src.external.portainer_api import PortainerAPI

    class WebSocketClosed(Exception):
        pass

    websocket_stub = SimpleNamespace(WebSocketConnectionClosedException=WebSocketClosed)
    monkeypatch.setitem(sys.modules, "websocket", websocket_stub)
    api = PortainerAPI.__new__(PortainerAPI)
    api.api = SimpleNamespace(
        base_url="http://portainer/api",
        headers={},
        verify=False,
        post=lambda **kwargs: SimpleNamespace(status_code=201, json=lambda: {"Id": "exec-id"}),
    )
    monkeypatch.setattr("src.external.portainer_api.JWTManager.get_token", lambda: "test-token")
    monkeypatch.setattr("src.external.portainer_api.time.monotonic", lambda: 0)

    class FakeSocket:
        def __init__(self):
            self.sent = None
            self.closed = False
            self.chunks = iter([b"token output", WebSocketClosed()])

        def send(self, content):
            self.sent = json.loads(content)

        def recv(self):
            chunk = next(self.chunks)
            if isinstance(chunk, Exception):
                raise chunk
            return chunk

        def close(self):
            self.closed = True

    fake_socket = FakeSocket()
    calls = []
    websocket_stub.create_connection = lambda *args, **kwargs: calls.append((args, kwargs)) or fake_socket

    assert api.run_container_command(3, "owned", ["openclaw", "gateway", "auth-token", "--show"], 100) == "token output"
    assert calls[0][0][0] == "ws://portainer/api/websocket/exec?endpointId=3&id=exec-id"
    assert calls[0][1]["header"] == {"Authorization": "Bearer test-token"}
    assert fake_socket.sent is None
    assert fake_socket.closed


def test_runtime_route_requires_auth_and_prevents_caching(monkeypatch):
    from fastapi import Response

    from src.api.v1.routers import app as router_module

    called = []

    class FakeAuth:
        def _require_authenticated_operator(self, token):
            if token != "valid":
                raise app_access_manager_module.CustomException(401, "Authentication Required", "Login required")

    def resolve(*args):
        called.append(args)
        return {"field": "token", "source": "container-log", "status": "ready", "content": "DEMO"}

    monkeypatch.setattr(router_module, "ProductAuthService", FakeAuth)
    monkeypatch.setattr(router_module, "AppAccessManager", lambda: SimpleNamespace(resolve_credential=resolve))
    with pytest.raises(app_access_manager_module.CustomException):
        router_module.read_app_credential(Response(), "dsh_demo", "token", 1, None)
    assert not called
    response = Response()
    assert router_module.read_app_credential(response, "dsh_demo", "token", 1, "valid")["content"] == "DEMO"
    assert response.headers["cache-control"] == "no-store"
    assert called == [("dsh_demo", "token", 1)]


def test_cli_route_requires_auth_and_prevents_caching(monkeypatch):
    from fastapi import Response

    from src.api.v1.routers import app as router_module
    from src.schemas.appAccess import AppCliCommandRequest

    called = []

    class FakeAuth:
        def _require_authenticated_operator(self, token):
            if token != "valid":
                raise app_access_manager_module.CustomException(401, "Authentication Required", "Login required")

    def execute(*args):
        called.append(args)
        return {"command": args[1], "status": "ready", "output": "TOKEN"}

    monkeypatch.setattr(router_module, "ProductAuthService", FakeAuth)
    monkeypatch.setattr(router_module, "AppAccessManager", lambda: SimpleNamespace(execute_cli_command=execute))
    payload = AppCliCommandRequest(command="openclaw gateway auth-token --show")
    with pytest.raises(app_access_manager_module.CustomException):
        router_module.execute_app_cli_command(Response(), payload, "openclaw_demo", 1, None)
    assert not called
    response = Response()
    result = router_module.execute_app_cli_command(response, payload, "openclaw_demo", 1, "valid")
    assert result["output"] == "TOKEN"
    assert response.headers["cache-control"] == "no-store"
    assert called == [("openclaw_demo", payload.command, 1)]


@pytest.mark.parametrize("app_name", ["openclaw", "graylog", "ghost", "metabase", "seafile"])
def test_apps_without_runtime_credential_rules_return_empty(monkeypatch, app_name):
    monkeypatch.setattr(
        app_access_manager_module,
        "GiteaManager",
        lambda: SimpleNamespace(
            get_file_raw_from_repo=lambda *args: (
                '{"credentials": {"login": {"password": {"source": "container-env", "name": "W9_LOGIN_PASSWORD"}}}}'
            )
        ),
    )
    assert AppAccessManager()._credential_rules("example", SimpleNamespace(app_name=app_name)) == ({}, None)


def test_openclaw_cli_commands_are_allowlisted_and_run_fixed_argv(monkeypatch):
    app = SimpleNamespace(app_name="openclaw", endpointId=1, containers=[{"Id": "main", "Names": ["/openclaw_demo"]}])
    calls = []
    template = {
        "cli_commands": [
            {
                "id": "show-token",
                "command": "openclaw gateway auth-token --show",
                "argv": ["openclaw", "gateway", "auth-token", "--show"],
            },
            {
                "id": "generate-token",
                "command": "openclaw doctor --generate-gateway-token",
                "argv": ["openclaw", "doctor", "--generate-gateway-token"],
                "action": "generate",
            },
        ]
    }
    monkeypatch.setattr(app_access_manager_module, "AppManger", lambda: SimpleNamespace(get_app_by_id=lambda *args: app))
    monkeypatch.setattr(
        app_access_manager_module,
        "GiteaManager",
        lambda: SimpleNamespace(get_file_raw_from_repo=lambda *args: json.dumps(template)),
    )
    monkeypatch.setattr(
        app_access_manager_module,
        "PortainerManager",
        lambda: SimpleNamespace(
            portainer=SimpleNamespace(
                run_container_command=lambda *args, **kwargs: calls.append((args, kwargs)) or "TOKEN",
            )
        ),
    )
    manager = AppAccessManager()

    commands = manager._cli_commands("openclaw_demo", app)
    assert [item["command"] for item in commands] == [
        "openclaw gateway auth-token --show",
        "openclaw doctor --generate-gateway-token",
    ]
    assert all(item["field"] == "token" for item in commands)
    result = manager.execute_cli_command("openclaw_demo", commands[0]["command"], 1)
    assert result == {"command": commands[0]["command"], "status": "ready", "output": "TOKEN"}
    assert calls[0][0] == (
        1,
        "main",
        ["openclaw", "gateway", "auth-token", "--show"],
        app_access_manager_module.MAX_CLI_OUTPUT_BYTES,
    )
    with pytest.raises(app_access_manager_module.CustomException):
        manager.execute_cli_command("openclaw_demo", "openclaw sh -c id", 1)


def test_openclaw_without_declared_cli_commands_has_no_initial_credentials(monkeypatch):
    app = SimpleNamespace(app_name="openclaw")
    monkeypatch.setattr(app_access_manager_module, "AppManger", lambda: SimpleNamespace(get_app_by_id=lambda *args: app))
    monkeypatch.setattr(
        app_access_manager_module,
        "GiteaManager",
        lambda: SimpleNamespace(get_file_raw_from_repo=lambda *args: '{"credentials": {}}'),
    )
    manager = AppAccessManager()

    assert manager._cli_commands("openclaw_demo", app) == []
    assert manager._credential_rules("openclaw_demo", app) == ({}, None)
    for command in ["openclaw gateway auth-token --show", "openclaw doctor --generate-gateway-token"]:
        with pytest.raises(app_access_manager_module.CustomException):
            manager.execute_cli_command("openclaw_demo", command, 1)


def test_login_help_is_available_without_dynamic_credentials(monkeypatch):
    template = {"help": {"login": "Complete setup before signing in"}}
    monkeypatch.setattr(
        app_access_manager_module,
        "GiteaManager",
        lambda: SimpleNamespace(get_file_raw_from_repo=lambda *args: json.dumps(template)),
    )
    assert AppAccessManager()._login_help("static_demo") == template["help"]["login"]


def test_cli_output_removes_terminal_controls_without_extracting_credentials():
    raw = "\x1b[?25l\x1b[90m\x1b[2K\x1b[38;5;209mOpenClaw\x1b[39m\r\n\x1b]0;Title\x07startup\r\n\r\nDEMO-TOKEN\r\n\x1b[?25h"
    assert AppAccessManager._plain_cli_output(raw) == "OpenClaw\nstartup\n\nDEMO-TOKEN\n"
    assert AppAccessManager._plain_cli_output("first\nsecond\n") == "first\nsecond\n"


def test_cli_template_declares_password_field(monkeypatch):
    template = {
        "cli_commands": [
            {"id": "show-password", "command": "app show-password", "argv": ["app", "show-password"], "field": "password"}
        ]
    }
    monkeypatch.setattr(
        app_access_manager_module,
        "GiteaManager",
        lambda: SimpleNamespace(get_file_raw_from_repo=lambda *args: json.dumps(template)),
    )
    commands = AppAccessManager()._cli_commands("jenkins_demo", SimpleNamespace(app_name="jenkins"))
    assert commands[0]["field"] == "password"


def test_credential_container_selection_uses_service_or_unique_main_container():
    main = {"Id": "main", "Names": ["/demo"], "Labels": {"com.docker.compose.service": "gateway"}}
    init = {"Id": "init", "Names": ["/demo-init"], "Labels": {"com.docker.compose.service": "init"}}
    app = SimpleNamespace(containers=[main, init])
    manager = AppAccessManager()
    assert manager._credential_containers("demo", app, {}) == [main]
    assert manager._credential_containers("demo", app, {"service": "init"}) == [init]
    assert manager._credential_containers("demo", app, {"service": "missing"}) == []
    assert manager._credential_containers("demo", app, {"service": ""}) == []
    app.containers.append(dict(init))
    assert len(manager._credential_containers("demo", app, {"service": "init"})) == 2


def test_build_candidates_supports_multi_container_and_multi_port_compose_layout():
    manager = AppAccessManager()

    containers = [
        {
            "Names": ["/gateway"],
            "Ports": [
                {"PrivatePort": 80, "PublicPort": 18080},
                {"PrivatePort": 443, "PublicPort": 18443},
                {"PrivatePort": 9001, "PublicPort": 19001},
            ],
        },
        {
            "Names": ["/app"],
            "Ports": [
                {"PrivatePort": 8080, "PublicPort": 18081},
            ],
        },
        {
            "Names": ["/redis"],
            "Ports": [
                {"PrivatePort": 6379},
            ],
        },
    ]

    candidates = manager._build_candidates(containers)

    assert [(candidate.container_name, candidate.forward_port) for candidate in candidates] == [
        ("gateway", 80),
        ("gateway", 443),
        ("gateway", 9001),
        ("app", 8080),
        ("redis", 6379),
    ]
    assert candidates[0].published_ports == ["18080:80", "18443:443", "19001:9001"]
    assert candidates[3].published_ports == ["18081:8080"]


def test_save_domain_binding_updates_existing_single_builtin_proxy_without_proxy_id(monkeypatch):
    manager = AppAccessManager()
    called = {}

    class FakeAppManager:
        def get_app_by_id(self, app_id, endpoint_id=None):
            return SimpleNamespace(app_dist='community', env={'W9_HTTP_PORT': '80'})

        def update_proxy_by_app(self, proxy_id, domains, endpoint_id=None, certificate_id=None, ssl_forced=None):
            called['proxy_id'] = proxy_id
            called['domains'] = domains
            called['certificate_id'] = certificate_id
            called['ssl_forced'] = ssl_forced
            return {
                'proxy_id': proxy_id,
                'domain_names': domains,
                'certificate_id': certificate_id,
                'ssl_forced': ssl_forced,
            }

        def create_proxy_by_app(self, *args, **kwargs):
            raise AssertionError('create_proxy_by_app should not be called when a single proxy already exists')

    monkeypatch.setattr(app_access_manager_module, 'AppManger', lambda: FakeAppManager())
    monkeypatch.setattr(
        manager,
        '_resolve_profile',
        lambda app_id, app: SimpleNamespace(
            enabled=True, forward_host='wordpress_us3f2', forward_port=80, forward_scheme='http', locked=True
        ),
    )
    monkeypatch.setattr(
        manager,
        '_resolve_builtin_profile',
        lambda app_id, app: SimpleNamespace(
            enabled=True, forward_host='wordpress_us3f2', forward_port=80, forward_scheme='http', locked=True
        ),
    )
    monkeypatch.setattr(
        manager,
        '_get_proxy_hosts',
        lambda app_id, profile: [{'id': 7, 'domain_names': ['wp.create.websoft9.cn'], 'forward_host': 'wordpress_us3f2'}],
    )

    result = manager.save_domain_binding('wordpress_us3f2', ['wp.create.websoft9.cn'], None, False, None, None)

    assert called['proxy_id'] == 7
    assert called['domains'] == ['wp.create.websoft9.cn']
    assert result['proxy_id'] == 7


def test_save_domain_binding_rejects_domains_used_by_other_proxy(monkeypatch):
    manager = AppAccessManager()

    class FakeAppManager:
        def get_app_by_id(self, app_id, endpoint_id=None):
            return SimpleNamespace(app_dist='community', env={'W9_HTTP_PORT': '80'})

    class FakeProxyManager:
        @staticmethod
        def to_proxy_host_response(proxy_host):
            return proxy_host

        def check_proxy_host_exists(self, domains, exclude_proxy_id=None):
            raise app_access_manager_module.CustomException(400, 'Invalid Request', "['wp.create.websoft9.cn'] already used")

    monkeypatch.setattr(app_access_manager_module, 'AppManger', lambda: FakeAppManager())
    monkeypatch.setattr(app_access_manager_module, 'ProxyManager', FakeProxyManager)
    monkeypatch.setattr(
        manager,
        '_resolve_profile',
        lambda app_id, app: SimpleNamespace(
            enabled=True, forward_host='wordpress_us3f2', forward_port=80, forward_scheme='http', locked=True
        ),
    )
    monkeypatch.setattr(
        manager,
        '_resolve_builtin_profile',
        lambda app_id, app: SimpleNamespace(
            enabled=True, forward_host='wordpress_us3f2', forward_port=80, forward_scheme='http', locked=True
        ),
    )
    monkeypatch.setattr(manager, '_get_proxy_hosts', lambda app_id, profile: [])

    try:
        manager.save_domain_binding('wordpress_us3f2', ['wp.create.websoft9.cn'], None, False, None, None)
    except app_access_manager_module.CustomException as exc:
        assert exc.status_code == 400
        assert exc.details == "['wp.create.websoft9.cn'] already used"
    else:
        raise AssertionError('Expected duplicate-domain validation to reject the binding')


def test_resolve_profile_ignores_top_level_access_scheme():
    manager = AppAccessManager()
    template = {"access": {"defaultScheme": "https", "web": {"port": 8080, "path": "/"}}}
    app = SimpleNamespace(app_dist="community", env={"W9_HTTP_PORT": "8080"})

    profile = manager._resolve_profile("rancher_demo", app, template)

    assert profile.default_scheme == "http"
    assert profile.require_https is False
    assert profile.forward_scheme == "http"
    assert profile.forward_port == 8080


def test_https_required_app_enforces_inner_cert_fallback_and_ssl_forced(monkeypatch):
    manager = AppAccessManager()
    created_calls = []
    updated_calls = []

    class FakeAppManager:
        def get_app_by_id(self, app_id, endpoint_id=None):
            return SimpleNamespace(app_dist="community", env={"W9_HTTPS_PORT": "8443"})

        def create_proxy_by_app(self, app_id, domains, endpoint_id=None, certificate_id=None, ssl_forced=False):
            created_calls.append((app_id, domains, certificate_id, ssl_forced))
            return {"id": 11, "domain_names": domains, "certificate_id": certificate_id, "ssl_forced": ssl_forced}

    class FakeProxyManager:
        @staticmethod
        def to_proxy_host_response(proxy_host):
            return proxy_host

        def check_proxy_host_exists(self, domains, exclude_proxy_id=None):
            return False

        def ensure_inner_certificate(self):
            return {"id": 99, "nice_name": "websoft9-inner", "provider": "other"}

        def request_letsencrypt_certificate(self, email, domain_names, proxy_id=None, ssl_forced=None):
            raise app_access_manager_module.CustomException(400, "Invalid Request", "DNS lookup failed")

        def update_proxy_by_app(self, proxy_id, domain_names, certificate_id=None, ssl_forced=None):
            updated_calls.append((proxy_id, domain_names, certificate_id, ssl_forced))
            return {"id": proxy_id, "domain_names": domain_names, "certificate_id": certificate_id, "ssl_forced": ssl_forced}

    monkeypatch.setattr(app_access_manager_module, "AppManger", lambda: FakeAppManager())
    monkeypatch.setattr(app_access_manager_module, "ProxyManager", FakeProxyManager)
    monkeypatch.setattr(
        manager,
        "_get_proxy_hosts",
        lambda app_id, profile: [{"id": 11, "domain_names": ["rancher.example.com"], "forward_host": "rancher_demo"}],
    )

    binding = manager.save_domain_binding("rancher_demo", ["new.example.com"], None, False, None, None)
    assert created_calls == [("rancher_demo", ["new.example.com"], 99, True)]
    assert binding["certificate_id"] == 99
    assert binding["ssl_forced"] is True

    cert = manager.issue_letsencrypt_certificate("rancher_demo", "admin@example.com", ["rancher.example.com"], 11, None)
    assert cert["id"] == 99
    assert cert["fallback"] is True
    assert updated_calls == [(11, ["rancher.example.com"], 99, True)]


def test_proxy_manager_provision_https_prefers_letsencrypt_and_falls_back_to_inner():
    from src.services.proxy_manager import ProxyManager

    pm = ProxyManager.__new__(ProxyManager)
    updated = []
    pm.update_proxy_by_app = lambda proxy_id, domains, certificate_id=None, ssl_forced=None: (
        updated.append((proxy_id, domains, certificate_id, ssl_forced))
        or {"id": proxy_id, "domain_names": domains, "certificate_id": certificate_id, "ssl_forced": ssl_forced}
    )
    pm.ensure_inner_certificate = lambda: {"id": 42, "nice_name": "websoft9-inner"}
    pm.request_letsencrypt_certificate = lambda email, domains, proxy_id=None, ssl_forced=None: {
        "id": 77,
        "nice_name": domains[0],
    }

    res1 = pm.provision_https_for_proxy_host(5, ["app.example.com"], email="ops@example.com")
    assert res1["certificate_id"] == 77
    assert res1["ssl_forced"] is True

    def fail_le(email, domains, proxy_id=None, ssl_forced=None):
        raise RuntimeError("ACME challenge failed")

    pm.request_letsencrypt_certificate = fail_le
    res2 = pm.provision_https_for_proxy_host(6, ["intranet.local"], email="ops@example.com")
    assert res2["certificate_id"] == 42
    assert res2["ssl_forced"] is True
