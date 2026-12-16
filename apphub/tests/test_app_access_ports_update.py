import io
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from dotenv import dotenv_values
from fastapi import FastAPI
from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.core.exception import CustomException
from src.schemas.appAccess import AppAccessProfile
from src.services import app_access_manager as access_module
from src.services import port_allocator
from src.services.app_access_manager import AppAccessManager

TEMPLATE = {
    "name": "graylog",
    "services": {
        "graylog": {
            "scope": "public",
            "ports": [
                {
                    "port": 9000,
                    "protocol": "tcp",
                    "public": True,
                    "usage": "web-access",
                    "bindings": [{"name": "GRAYLOG_EXTERNAL_URL", "value": "{url}"}],
                    "endpoints": [{"scheme": "http", "roles": ["dashboard"], "path": "/"}],
                },
                {"port": 5140, "protocol": "tcp", "public": False, "usage": "syslog"},
                {"port": 5140, "protocol": "udp", "public": False, "usage": "syslog"},
            ],
        },
        "mongodb": {
            "scope": "internal",
            "providers": [{"type": "internal", "driver": "mongodb"}],
        },
    },
}


class FakeRepository:
    def __init__(self, files):
        self.files = {}
        self._counter = 100
        self.writes = []
        self.env_updates = []
        self.fail_path = None
        for path, content in files.items():
            self._counter += 1
            self.files[path] = {"content": content, "sha": f"sha-{self._counter}"}

    def get_file_raw_from_repo(self, repo_name, file_path):
        item = self.files.get(file_path)
        return item["content"] if item else None

    def read_repo_text_file(self, repo_name, file_path):
        item = self.files.get(file_path)
        if item is None:
            raise CustomException(404, "Not Found", f"File {file_path} not found")
        return {
            "path": file_path,
            "name": Path(file_path).name,
            "sha": item["sha"],
            "content": item["content"],
        }

    def write_repo_text_file(self, repo_name, file_path, content, sha=None):
        if self.fail_path == file_path:
            raise RuntimeError(f"write failed for {file_path}")
        current = self.files.get(file_path)
        if current and sha and current["sha"] != sha:
            raise CustomException(409, "Conflict", "sha mismatch")
        self._counter += 1
        new_sha = f"sha-{self._counter}"
        self.files[file_path] = {"content": content, "sha": new_sha}
        self.writes.append((file_path, content, sha, new_sha))
        return {"path": file_path, "sha": new_sha}

    def update_env_variables(self, repo_name, updates, *, expected_sha=None):
        self.env_updates.append(dict(updates))
        content = self.files[".env"]["content"]
        parsed = dotenv_values(stream=io.StringIO(content), interpolate=False)
        for key, value in updates.items():
            if parsed.get(key) == value:
                continue
            assignment = f"{key}='{value}'"
            pattern = re.compile(rf"(?m)^{re.escape(key)}=.*$")
            if pattern.search(content):
                content = pattern.sub(lambda _: assignment, content, count=1)
            else:
                if content and not content.endswith("\n"):
                    content += "\n"
                content += assignment + "\n"
        return self.write_repo_text_file(repo_name, ".env", content, sha=expected_sha)


def _group(service, port, protocol="tcp", *, domain=None, proxied=False, configured_port=None):
    bindings = []
    if proxied and domain:
        bindings.append(SimpleNamespace(
            proxy_id=1, domain_names=[domain], enabled=True, certificate_id=None
        ))
    return SimpleNamespace(
        service=service,
        container_port=port,
        protocol=protocol,
        configured_port=configured_port,
        mapped_port=None,
        primary_domain=domain if proxied else None,
        bindings=bindings,
    )


def _setup(monkeypatch, *, compose, env="", metadata=None, groups=None, sources=None, containers=None):
    files = {
        "variables.json": json.dumps(TEMPLATE),
        "docker-compose.yml": compose,
    }
    if env:
        files[".env"] = env
    if metadata is not None:
        files[".websoft9/compose-metadata.json"] = json.dumps(metadata)
    repo = FakeRepository(files)
    monkeypatch.setattr(access_module, "GiteaManager", lambda: repo)
    app = SimpleNamespace(containers=containers or [], env={})
    fake_app_manager = SimpleNamespace(get_app_by_id=lambda *args, **kwargs: app)
    monkeypatch.setattr(access_module, "AppManger", lambda: fake_app_manager)
    overview = SimpleNamespace(service_groups=groups or [])
    monkeypatch.setattr(
        AppAccessManager, "get_access_overview",
        lambda self, *args, **kwargs: overview,
    )
    monkeypatch.setattr(port_allocator, "read_port_range", lambda: (9001, 9099))
    monkeypatch.setattr(
        port_allocator, "collect_port_binding_sources", lambda: sources or {}
    )
    redeploy = Mock()
    monkeypatch.setattr(
        AppAccessManager, "_redeploy_group_ports",
        lambda self, manager, app_id, endpoint_id: redeploy(app_id, endpoint_id),
    )
    return repo, redeploy


PROXIED_GROUPS = [
    _group("graylog", 9000, "tcp", domain="graylog-web-access.create.websoft9.cn", proxied=True),
    _group("graylog", 5140, "tcp"),
    _group("graylog", 5140, "udp"),
]


def test_batch_opens_ports_and_keeps_proxied_environment(monkeypatch):
    compose = """services:
  graylog:
    image: graylog/graylog:7.2
    container_name: graylog-demo
"""
    env = "GRAYLOG_EXTERNAL_URL='http://graylog-web-access.create.websoft9.cn'\n"
    metadata = {
        "app_name": "graylog",
        "service_access": {
            "service": "graylog",
            "container_port": 9000,
            "protocol": "tcp",
            "base_url": "http://graylog-web-access.create.websoft9.cn",
            "proxied": True,
        },
    }
    repo, redeploy = _setup(
        monkeypatch, compose=compose, env=env, metadata=metadata, groups=PROXIED_GROUPS
    )

    result = AppAccessManager().update_group_ports(
        "graylog-demo",
        [
            {"service": "graylog", "container_port": 9000, "protocol": "tcp", "mapped_port": 9001},
            {"service": "graylog", "container_port": 5140, "protocol": "tcp", "mapped_port": 9002},
            {"service": "graylog", "container_port": 5140, "protocol": "udp", "mapped_port": 9002},
        ],
        client_host="192.0.2.10:9000",
    )

    assert result["status"] == "redeployed"
    assert result["redeployed"] is True
    assert len(result["updated"]) == 3
    compose_text = repo.files["docker-compose.yml"]["content"]
    assert '"9001:9000/tcp"' in compose_text
    assert '"9002:5140/tcp"' in compose_text
    assert '"9002:5140/udp"' in compose_text
    assert repo.files[".env"]["content"] == env
    assert repo.env_updates == []
    assert json.loads(repo.files[".websoft9/compose-metadata.json"]["content"]) == metadata
    redeploy.assert_called_once_with("graylog-demo", None)


def test_batch_swap_ignores_own_old_ports(monkeypatch):
    compose = """services:
  graylog:
    image: graylog/graylog:7.2
    ports:
      - "9001:9000/tcp"
      - "9002:5140/tcp"
"""
    repo, redeploy = _setup(
        monkeypatch,
        compose=compose,
        env="GRAYLOG_EXTERNAL_URL='http://graylog-web-access.create.websoft9.cn'\n",
        groups=PROXIED_GROUPS,
        sources={(9001, "tcp"): "container", (9002, "tcp"): "container"},
    )

    result = AppAccessManager().update_group_ports(
        "graylog-demo",
        [
            {"service": "graylog", "container_port": 9000, "protocol": "tcp", "mapped_port": 9002},
            {"service": "graylog", "container_port": 5140, "protocol": "tcp", "mapped_port": 9001},
        ],
    )

    assert result["status"] == "redeployed"
    compose_text = repo.files["docker-compose.yml"]["content"]
    assert '"9002:9000/tcp"' in compose_text
    assert '"9001:5140/tcp"' in compose_text
    assert compose_text.count("9002:9000/tcp") == 1
    assert compose_text.count("9001:5140/tcp") == 1
    redeploy.assert_called_once()


def test_batch_rejects_port_occupied_by_another_app(monkeypatch):
    compose = """services:
  graylog:
    image: graylog/graylog:7.2
"""
    repo, redeploy = _setup(
        monkeypatch,
        compose=compose,
        env="GRAYLOG_EXTERNAL_URL='http://graylog-web-access.create.websoft9.cn'\n",
        groups=PROXIED_GROUPS,
        sources={(9005, "tcp"): "container"},
    )

    with pytest.raises(CustomException) as exc:
        AppAccessManager().update_group_ports(
            "graylog-demo",
            [{"service": "graylog", "container_port": 5140, "protocol": "tcp", "mapped_port": 9005}],
        )
    assert exc.value.status_code == 409
    assert repo.writes == []
    redeploy.assert_not_called()


def test_batch_rejects_port_outside_configured_range(monkeypatch):
    compose = """services:
  graylog:
    image: graylog/graylog:7.2
"""
    repo, redeploy = _setup(monkeypatch, compose=compose, groups=PROXIED_GROUPS)
    with pytest.raises(CustomException) as exc:
        AppAccessManager().update_group_ports(
            "graylog-demo",
            [{"service": "graylog", "container_port": 5140, "protocol": "tcp", "mapped_port": 8080}],
        )
    assert exc.value.status_code == 400
    assert repo.writes == []
    redeploy.assert_not_called()


def test_batch_rejects_undeclared_service_port(monkeypatch):
    compose = """services:
  graylog:
    image: graylog/graylog:7.2
"""
    repo, _ = _setup(monkeypatch, compose=compose, groups=PROXIED_GROUPS)
    with pytest.raises(CustomException) as exc:
        AppAccessManager().update_group_ports(
            "graylog-demo",
            [{"service": "graylog", "container_port": 9999, "protocol": "tcp", "mapped_port": 9001}],
        )
    assert exc.value.status_code == 400
    assert repo.writes == []


def test_batch_moves_direct_url_environment_and_metadata(monkeypatch):
    compose = """services:
  graylog:
    image: graylog/graylog:7.2
    ports:
      - "9001:9000/tcp"
"""
    env = "GRAYLOG_EXTERNAL_URL='http://192.0.2.10:9001'\n"
    metadata = {
        "app_name": "graylog",
        "service_access": {
            "service": "graylog",
            "container_port": 9000,
            "protocol": "tcp",
            "base_url": "http://192.0.2.10:9001",
            "proxied": False,
        },
    }
    groups = [_group("graylog", 9000, "tcp", configured_port=9001)]
    repo, redeploy = _setup(
        monkeypatch, compose=compose, env=env, metadata=metadata, groups=groups
    )

    result = AppAccessManager().update_group_ports(
        "graylog-demo",
        [{"service": "graylog", "container_port": 9000, "protocol": "tcp", "mapped_port": 9003}],
    )

    assert result["status"] == "redeployed"
    compose_text = repo.files["docker-compose.yml"]["content"]
    assert '"9003:9000/tcp"' in compose_text
    assert "9001" not in compose_text
    assert "GRAYLOG_EXTERNAL_URL='http://192.0.2.10:9003'" in repo.files[".env"]["content"]
    assert json.loads(repo.files[".websoft9/compose-metadata.json"]["content"])[
        "service_access"
    ]["base_url"] == "http://192.0.2.10:9003"
    redeploy.assert_called_once()


def test_batch_closing_direct_port_clears_url_and_metadata(monkeypatch):
    compose = """services:
  graylog:
    image: graylog/graylog:7.2
    ports:
      - "9001:9000/tcp"
"""
    env = "GRAYLOG_EXTERNAL_URL='http://192.0.2.10:9001'\n"
    metadata = {
        "app_name": "graylog",
        "service_access": {
            "service": "graylog",
            "container_port": 9000,
            "protocol": "tcp",
            "base_url": "http://192.0.2.10:9001",
            "proxied": False,
        },
    }
    groups = [_group("graylog", 9000, "tcp", configured_port=9001)]
    repo, _ = _setup(
        monkeypatch, compose=compose, env=env, metadata=metadata, groups=groups
    )

    AppAccessManager().update_group_ports(
        "graylog-demo",
        [{"service": "graylog", "container_port": 9000, "protocol": "tcp", "mapped_port": None}],
    )

    assert "ports" not in repo.files["docker-compose.yml"]["content"]
    assert "GRAYLOG_EXTERNAL_URL=''" in repo.files[".env"]["content"]
    assert json.loads(repo.files[".websoft9/compose-metadata.json"]["content"])[
        "service_access"
    ]["base_url"] == ""


def test_batch_rolls_back_compose_and_env_when_metadata_write_fails(monkeypatch):
    compose = """services:
  graylog:
    image: graylog/graylog:7.2
    ports:
      - "9001:9000/tcp"
"""
    env = "GRAYLOG_EXTERNAL_URL='http://192.0.2.10:9001'\n"
    metadata = {
        "app_name": "graylog",
        "service_access": {
            "service": "graylog",
            "container_port": 9000,
            "protocol": "tcp",
            "base_url": "http://192.0.2.10:9001",
            "proxied": False,
        },
    }
    groups = [_group("graylog", 9000, "tcp", configured_port=9001)]
    repo, redeploy = _setup(
        monkeypatch, compose=compose, env=env, metadata=metadata, groups=groups
    )
    repo.fail_path = ".websoft9/compose-metadata.json"

    with pytest.raises(RuntimeError):
        AppAccessManager().update_group_ports(
            "graylog-demo",
            [{"service": "graylog", "container_port": 9000, "protocol": "tcp", "mapped_port": 9003}],
        )

    assert repo.files["docker-compose.yml"]["content"] == compose
    assert repo.files[".env"]["content"] == env
    assert repo.env_updates
    redeploy.assert_not_called()


def test_batch_returns_unchanged_without_writing(monkeypatch):
    compose = """services:
  graylog:
    image: graylog/graylog:7.2
    ports:
      - "9001:9000/tcp"
"""
    repo, redeploy = _setup(
        monkeypatch,
        compose=compose,
        groups=[_group("graylog", 9000, "tcp", configured_port=9001)],
    )
    result = AppAccessManager().update_group_ports(
        "graylog-demo",
        [{"service": "graylog", "container_port": 9000, "protocol": "tcp", "mapped_port": 9001}],
    )
    assert result == {"status": "unchanged", "updated": [], "redeployed": False}
    assert repo.writes == []
    redeploy.assert_not_called()


def test_graylog_overview_exposes_declared_domain_actions(monkeypatch):
    manager = AppAccessManager()
    template = json.loads(json.dumps(TEMPLATE))
    metadata = {
        "app_name": "graylog",
        "service_access": {
            "service": "graylog",
            "forward_host": "graylog-demo",
            "container_port": 9000,
            "protocol": "tcp",
            "base_url": "http://graylog.example.test",
            "proxied": True,
            "endpoints": [{"roles": ["dashboard"], "path": "/"}],
        },
    }
    containers = [{
        "Names": ["/graylog-demo"],
        "State": "exited",
        "Labels": {"com.docker.compose.service": "graylog"},
        "NetworkSettings": {"Networks": {"websoft9": {}}},
    }]
    app = SimpleNamespace(
        app_name="graylog", app_dist="community", has_service_access=True,
        env={}, containers=containers,
    )
    profile = AppAccessProfile(
        enabled=True, source="builtin", locked=True,
        forward_host="graylog-demo", forward_port=9000, forward_scheme="http",
    )
    proxy_hosts = [{
        "id": 1, "forward_host": "graylog-demo", "forward_port": 9000,
        "domain_names": ["graylog.example.test"], "enabled": True,
    }]
    monkeypatch.setattr(manager, "_read_template", lambda *_: template)
    monkeypatch.setattr(manager, "_resolve_profile", lambda *_: profile)
    monkeypatch.setattr(manager, "_get_proxy_hosts", lambda *a, **k: proxy_hosts)
    monkeypatch.setattr(manager, "_credential_rules", lambda *a, **k: ({}, None))
    monkeypatch.setattr(manager, "_login_help", lambda *a, **k: None)
    monkeypatch.setattr(manager, "_cli_commands", lambda *a, **k: [])
    monkeypatch.setattr(access_module.AppManger, "get_app_by_id", lambda *a, **k: app)
    monkeypatch.setattr(
        access_module.AppManger, "_read_compose_metadata_safe",
        lambda self, app_id: metadata,
    )
    monkeypatch.setattr(
        access_module.AppDatabaseManager, "_compose_services",
        lambda *a: {
            "graylog": {"container_name": "graylog-demo"},
            "mongodb": {"container_name": "graylog-demo-mongodb"},
        },
    )
    monkeypatch.setattr(access_module.ProxyManager, "__init__", lambda self: None)
    monkeypatch.setattr(access_module.ProxyManager, "get_all_certificates", lambda *_: [])
    monkeypatch.setattr(access_module.ProxyManager, "get_proxy_hosts", lambda *a: proxy_hosts)

    overview = manager.get_access_overview("graylog-demo", public_host="192.0.2.10")
    group = next(
        item for item in overview.service_groups
        if item.service == "graylog" and item.container_port == 9000 and item.protocol == "tcp"
    )
    assert group.domain_scheme == "http"
    assert group.domain_updates_environment is True
    assert group.can_set_primary_domain is True


def test_overview_builds_direct_entry_after_domain_removal(monkeypatch):
    manager = AppAccessManager()
    template = json.loads(json.dumps(TEMPLATE))
    metadata = {
        "app_name": "graylog",
        "service_access": {
            "service": "graylog",
            "forward_host": "graylog-demo",
            "container_port": 9000,
            "protocol": "tcp",
            "base_url": "",
            "proxied": False,
            "endpoints": [{"roles": ["dashboard"], "path": "/"}],
        },
        "service_primary_domains": {"graylog:9000/tcp": {"domain": "removed.example.test", "proxy_id": 9}},
    }
    containers = [{
        "Names": ["/graylog-demo"],
        "State": "running",
        "Labels": {"com.docker.compose.service": "graylog"},
        "NetworkSettings": {"Networks": {"websoft9": {}}},
        "Ports": [{"PrivatePort": 9000, "PublicPort": 9004, "Type": "tcp"}],
    }]
    app = SimpleNamespace(
        app_name="graylog", app_dist="community", has_service_access=True,
        env={}, containers=containers,
    )
    profile = AppAccessProfile(
        enabled=False, forward_host="graylog-demo", forward_port=9000, forward_scheme="http",
    )
    monkeypatch.setattr(manager, "_read_template", lambda *_: template)
    monkeypatch.setattr(manager, "_resolve_profile", lambda *_: profile)
    monkeypatch.setattr(manager, "_get_proxy_hosts", lambda *a, **k: [])
    monkeypatch.setattr(manager, "_credential_rules", lambda *a, **k: ({}, None))
    monkeypatch.setattr(manager, "_login_help", lambda *a, **k: None)
    monkeypatch.setattr(manager, "_cli_commands", lambda *a, **k: [])
    monkeypatch.setattr(access_module.AppManger, "get_app_by_id", lambda *a, **k: app)
    monkeypatch.setattr(
        access_module.AppManger, "_read_compose_metadata_safe",
        lambda self, app_id: metadata,
    )
    monkeypatch.setattr(
        access_module.AppDatabaseManager, "_compose_services",
        lambda *a: {"graylog": {"container_name": "graylog-demo"}},
    )
    monkeypatch.setattr(access_module.ProxyManager, "__init__", lambda self: None)
    monkeypatch.setattr(access_module.ProxyManager, "get_all_certificates", lambda *_: [])
    monkeypatch.setattr(access_module.ProxyManager, "get_proxy_hosts", lambda *a: [])

    overview = manager.get_access_overview("graylog-demo", public_host="192.0.2.10")
    group = next(
        item for item in overview.service_groups
        if item.service == "graylog" and item.container_port == 9000 and item.protocol == "tcp"
    )
    assert group.primary_domain is None
    assert [entry.url for entry in group.entries] == ["http://192.0.2.10:9004/"]


def test_generic_publish_fallback_updates_metadata_and_environment(monkeypatch):
    manager = AppAccessManager()
    repo = FakeRepository({
        "variables.json": json.dumps(TEMPLATE),
        "docker-compose.yml": "services:\n  graylog:\n    image: graylog/graylog:7.2\n",
        ".env": "GRAYLOG_EXTERNAL_URL='http://old.example.test'\n",
        ".websoft9/compose-metadata.json": json.dumps({
            "app_name": "graylog",
            "service_access": {
                "service": "graylog",
                "container_port": 9000,
                "protocol": "tcp",
                "base_url": "http://old.example.test",
                "proxied": True,
            },
        }),
    })
    monkeypatch.setattr(access_module, "GiteaManager", lambda: repo)
    monkeypatch.setattr(port_allocator, "suggest_ports", lambda *a, **k: [{"port": 9007}])
    group = AppAccessManager._declared_port_group(
        "graylog",
        {
            "port": 9000,
            "protocol": "tcp",
            "bindings": [{"name": "GRAYLOG_EXTERNAL_URL", "value": "{url}"}],
        },
        [{"scheme": "http", "roles": ["dashboard"], "path": "/"}],
        {},
        "graylog-demo",
        [{
            "Names": ["/graylog-demo"], "State": "running",
            "NetworkSettings": {"Networks": {"websoft9": {}}},
        }],
        proxy_hosts=[{
            "id": 1, "forward_host": "graylog-demo", "forward_port": 9000,
            "domain_names": ["old.example.test"], "enabled": True,
        }],
        public_host="192.0.2.10",
    )
    app = SimpleNamespace(
        app_name="graylog", has_service_access=True, env={}, containers=[],
    )
    app_manager = Mock()
    app_manager.redeploy_app = AsyncMock()
    proxy = Mock()
    monkeypatch.setattr(access_module, "ProxyManager", lambda: proxy)

    manager._publish_declared_fallback(
        app_manager, "graylog-demo", app, group, 1, None, "192.0.2.10:9000",
    )

    compose_text = repo.files["docker-compose.yml"]["content"]
    assert "9007:9000/tcp" in compose_text
    assert "GRAYLOG_EXTERNAL_URL='http://192.0.2.10:9007'" in repo.files[".env"]["content"]
    metadata = json.loads(repo.files[".websoft9/compose-metadata.json"]["content"])
    assert metadata["service_access"]["base_url"] == "http://192.0.2.10:9007"
    assert metadata["service_access"]["proxied"] is False
    assert metadata["service_access"]["direct_base_url"] == "http://192.0.2.10:9007"
    proxy.remove_proxy_host_by_id.assert_called_once_with(1)


def test_update_ports_route_passes_batch_payload(monkeypatch):
    from src.api.v1.routers import app as app_router

    captured = {}
    fake_manager = SimpleNamespace(
        update_group_ports=lambda app_id, changes, endpoint_id, client_host="": (
            captured.update(
                app_id=app_id, changes=changes, endpoint_id=endpoint_id, client_host=client_host
            ) or {"status": "redeploying"}
        )
    )
    monkeypatch.setattr(app_router, "AppAccessManager", lambda: fake_manager)
    api = FastAPI()
    api.include_router(app_router.router)
    with TestClient(api) as client:
        response = client.put(
            "/apps/graylog-demo/access/ports",
            json={
                "groups": [
                    {"service": "graylog", "container_port": 9000, "protocol": "tcp", "mapped_port": 9001},
                    {"service": "graylog", "container_port": 5140, "protocol": "tcp", "mapped_port": None},
                ]
            },
        )

    assert response.status_code == 200
    assert response.json()["status"] == "redeploying"
    assert captured["app_id"] == "graylog-demo"
    assert captured["endpoint_id"] is None
    assert captured["changes"] == [
        {"service": "graylog", "container_port": 9000, "protocol": "tcp", "mapped_port": 9001},
        {"service": "graylog", "container_port": 5140, "protocol": "tcp", "mapped_port": None},
    ]
