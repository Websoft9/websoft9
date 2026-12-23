from __future__ import annotations

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from src.services.product_auth import PRODUCT_AUTH_COOKIE_NAME, ProductAuthService


@pytest.fixture()
def production_client(tmp_path, monkeypatch):
    config_path = tmp_path / "config.ini"
    config_path.write_text(
        "[api_key]\nkey = fixture-api-key\n\n[product_auth]\nenabled = true\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("WEBSOFT9_APPHUB_CONFIG_PATH", str(config_path))
    monkeypatch.setenv("WEBSOFT9_DATA_ROOT", str(tmp_path / "data"))
    monkeypatch.delenv("WEBSOFT9_PRODUCT_AUTH_ENABLED", raising=False)

    from src.main import app

    return TestClient(app)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/api/proxys/tasks/demo"),
        ("get", "/api/settings/api_key"),
        ("get", "/api/apps"),
        ("get", "/api/appstore/state"),
        ("post", "/api/integrations/gitea/session"),
    ],
)
def test_console_routers_reject_requests_without_credentials(production_client, method, path):
    response = getattr(production_client, method)(path)
    assert response.status_code == 401


def test_settings_api_key_section_is_masked_even_when_authenticated(production_client):
    with patch.object(
        ProductAuthService,
        "_require_authenticated_operator",
        lambda self, token: {"id": "operator"},
    ):
        response = production_client.get(
            "/api/settings/api_key",
            cookies={PRODUCT_AUTH_COOKIE_NAME: "valid-session"},
        )

    assert response.status_code == 200
    assert response.json() == {"key": "********"}


def test_disabled_product_auth_keeps_console_routes_accessible(tmp_path, monkeypatch):
    config_path = tmp_path / "config.ini"
    config_path.write_text("[product_auth]\nenabled = false\n", encoding="utf-8")
    monkeypatch.setenv("WEBSOFT9_APPHUB_CONFIG_PATH", str(config_path))
    monkeypatch.setenv("WEBSOFT9_DATA_ROOT", str(tmp_path / "data"))
    monkeypatch.delenv("WEBSOFT9_PRODUCT_AUTH_ENABLED", raising=False)

    from src.main import app

    client = TestClient(app)
    with patch("src.api.v1.routers.app.AppManger.get_apps", return_value=[]):
        response = client.get("/api/apps")

    assert response.status_code == 200
    assert response.json() == []


def test_api_key_still_supports_service_calls_without_session(production_client):
    with patch("src.api.v1.routers.app.AppManger.get_apps", return_value=[]):
        accepted = production_client.get("/api/apps", headers={"x-api-key": "fixture-api-key"})
        rejected = production_client.get("/api/apps", headers={"x-api-key": "wrong-key"})

    assert accepted.status_code == 200
    assert accepted.json() == []
    assert rejected.status_code == 401


def test_internal_upgrade_dispatch_does_not_require_session(production_client, tmp_path, monkeypatch):
    from src.api.v1.routers import settings

    secret = tmp_path / "trust_key"
    secret.write_text("dispatch-secret\n", encoding="utf-8")
    monkeypatch.setenv("WEBSOFT9_INTERNAL_GATEWAY_TRUST_KEY_FILE", str(secret))
    start = {"called": False}

    def fake_start_prepare():
        start["called"] = True
        return {"state": "downloading", "run_id": "run-1"}

    monkeypatch.setattr(
        settings, "UpgradeManager", lambda: type("M", (), {"start_prepare": staticmethod(fake_start_prepare)})()
    )

    response = production_client.post(
        "/api/settings/internal/upgrade/prepare",
        headers={settings.UPGRADE_DISPATCH_SECRET_HEADER: "dispatch-secret"},
    )

    assert response.status_code == 202
    assert response.json()["run_id"] == "run-1"
    assert start["called"] is True
