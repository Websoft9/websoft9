import json
import logging
import sys
import types
from pathlib import Path

from click.testing import CliRunner

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def _install_service_stubs(monkeypatch, calls):
    exception_module = types.ModuleType("src.core.exception")

    class CustomException(Exception):
        def __init__(self, details=""):
            super().__init__(details)
            self.details = details
            self.message = details

    exception_module.CustomException = CustomException
    monkeypatch.setitem(sys.modules, "src.core.exception", exception_module)

    schema_module = types.ModuleType("src.schemas.appInstall")

    class Edition:
        def __init__(self, dist, version):
            self.dist = dist
            self.version = version

    class AppInstall:
        def __init__(self, **kwargs):
            self.__dict__.update(kwargs)

    schema_module.Edition = Edition
    schema_module.appInstall = AppInstall
    monkeypatch.setitem(sys.modules, "src.schemas.appInstall", schema_module)

    check_module = types.ModuleType("src.services.common_check")
    check_module.install_validate = lambda payload, endpoint_id: calls.append(("validate", payload, endpoint_id))
    monkeypatch.setitem(sys.modules, "src.services.common_check", check_module)

    manager_module = types.ModuleType("src.services.app_manager")

    class AppManger:
        def create_installation_tracking(self, payload):
            calls.append(("track", payload))
            return "mywp_abcde", "tracking-1"

        def install_app(self, payload, endpoint_id, app_id, tracking_id):
            calls.append(("install", payload, endpoint_id, app_id, tracking_id))

    manager_module.AppManger = AppManger
    monkeypatch.setitem(sys.modules, "src.services.app_manager", manager_module)


def test_install_maps_cli_arguments_to_app_install(monkeypatch):
    from src.cli.app_commands import app_group

    calls = []
    _install_service_stubs(monkeypatch, calls)

    result = CliRunner().invoke(
        app_group,
        [
            "install",
            "wordpress",
            "--app-id",
            "mywp",
            "--version",
            "latest",
            "--domain",
            "192.0.2.10",
            "--set",
            "W9_HTTP_PORT_SET=9002",
            "--json",
        ],
    )

    assert result.exit_code == 0
    assert json.loads(result.stdout) == {"app_id": "mywp_abcde", "tracking_id": "tracking-1"}
    payload = calls[0][1]
    assert payload.settings == {"W9_HTTP_PORT_SET": "9002"}
    assert payload.proxy_enabled is True
    assert [call[0] for call in calls] == ["validate", "track", "install"]


def test_install_routes_backend_logs_to_stderr_preserving_legacy_json(monkeypatch):
    from src.cli.app_commands import app_group

    _install_service_stubs(monkeypatch, [])
    log = logging.getLogger("apphub.install")
    monkeypatch.setattr(log, "level", logging.INFO)
    monkeypatch.setattr(log, "propagate", False)

    def noisy_install(*args):
        log.info("fixture installation progress")

    monkeypatch.setattr(sys.modules["src.services.app_manager"].AppManger, "install_app", noisy_install)
    with CliRunner().isolation() as streams:
        handler = logging.StreamHandler(sys.stdout)
        monkeypatch.setattr(log, "handlers", [handler])
        app_group.main(
            [
                "install",
                "wordpress",
                "--app-id",
                "mywp",
                "--version",
                "latest",
                "--domain",
                "192.0.2.10",
                "--json",
            ],
            standalone_mode=False,
        )
        assert handler.stream is sys.stdout
        stdout = streams[0].getvalue().decode()
        stderr = streams[1].getvalue().decode()
    handler.close()

    assert json.loads(stdout) == {"app_id": "mywp_abcde", "tracking_id": "tracking-1"}
    assert "fixture installation progress" in stderr
    assert "Installing wordpress" in stderr


def test_app_list_serializes_container_runtime_status():
    from src.cli.app_commands import _serialize_app_item

    app = types.SimpleNamespace(
        app_id="demo-app",
        endpointId=1,
        is_compose_app=False,
        app_official=True,
        app_name="wordpress",
        app_dist="community",
        app_version="7.1",
        proxy_enabled=True,
        status=1,
        tracking_id=None,
        phase=None,
        cancel_requested=False,
        error=None,
        containers=[
            {
                "State": "exited",
                "Ports": [
                    {"IP": "0.0.0.0", "PrivatePort": 3306, "PublicPort": 9002, "Type": "tcp"},
                    {"IP": "::", "PrivatePort": 3306, "PublicPort": 9002, "Type": "tcp"},
                ],
            },
            {"State": "exited"},
        ],
    )
    item = _serialize_app_item(app)
    assert item["status"] == {"code": 1, "name": "active"}
    assert item["runtime_status"] == "inactive"
    assert item["published_ports"] == [
        {"private_port": 3306, "public_port": 9002, "protocol": "tcp"}
    ]

    app.containers = [{"State": "running"}, {"State": "exited"}]
    assert _serialize_app_item(app)["runtime_status"] == "active"

    app.status = 3
    app.containers = [{"State": "created"}]
    item = _serialize_app_item(app)
    assert item["status"] == {"code": 3, "name": "installing"}
    assert item["runtime_status"] == "installing"


def test_install_rejects_empty_settings_key():
    from src.cli.app_commands import app_group

    result = CliRunner().invoke(
        app_group,
        ["install", "wordpress", "--app-id", "mywp", "--version", "latest", "--domain", "192.0.2.10", "--set", "=9002"],
    )

    assert result.exit_code != 0
    assert "key cannot be empty" in result.output


def test_install_json_rejects_installation_options(tmp_path):
    from src.cli.app_commands import app_group

    runner = CliRunner()
    install_json = tmp_path / "install.json"
    install_json.write_text(json.dumps({}), encoding="utf-8")

    result = runner.invoke(
        app_group,
        ["install", "--from-json", str(install_json), "--profile", "external-db"],
    )

    assert result.exit_code != 0
    assert "profile" in result.output


def _install_local_app_store_stub(monkeypatch, reload_app_store_catalog):
    local_app_store_module = types.ModuleType("src.services.local_app_store")
    local_app_store_module.reload_app_store_catalog = reload_app_store_catalog
    monkeypatch.setitem(sys.modules, "src.services.local_app_store", local_app_store_module)


def test_reload_outputs_private_app_report_as_json(monkeypatch):
    from src.cli.apphub_cli import appstore

    _install_local_app_store_stub(
        monkeypatch,
        lambda mode="strict": {
            "official": {"loaded": {"zh": 2, "en": 2}, "errors": []},
            "custom": {"loaded": 2, "skipped": 0, "errors": []},
        },
    )

    result = CliRunner().invoke(appstore, ["reload", "--json"])

    assert result.exit_code == 0
    assert json.loads(result.output) == {
        "official": {"loaded": {"zh": 2, "en": 2}, "errors": []},
        "custom": {"loaded": 2, "skipped": 0, "errors": []},
    }


def test_reload_returns_nonzero_when_private_apps_are_skipped(monkeypatch):
    from src.cli.apphub_cli import appstore

    _install_local_app_store_stub(
        monkeypatch,
        lambda mode="strict": {
            "official": {"loaded": {"zh": 2, "en": 2}, "errors": []},
            "custom": {"loaded": 1, "skipped": 1, "errors": [{"app": "invalid-app", "error": "missing compose file"}]},
        },
    )

    result = CliRunner().invoke(appstore, ["reload", "--json"])

    assert result.exit_code == 2
    assert json.loads(result.output) == {
        "official": {"loaded": {"zh": 2, "en": 2}, "errors": []},
        "custom": {"loaded": 1, "skipped": 1, "errors": [{"app": "invalid-app", "error": "missing compose file"}]},
    }


def test_reload_surfaces_local_catalog_validation_errors(monkeypatch):
    from src.cli.apphub_cli import appstore

    _install_local_app_store_stub(
        monkeypatch,
        lambda mode="strict": {
            "official": {"loaded": {"zh": 2, "en": 2}, "errors": []},
            "custom": {
                "loaded": 0,
                "skipped": 1,
                "errors": [{"app": "custom", "error": "no valid local applications were found"}],
            },
        },
    )

    result = CliRunner().invoke(appstore, ["reload"])

    assert result.exit_code == 2
    assert "no valid local applications were found" in result.output


def test_the_deprecated_app_refresh_alias_still_reloads_the_catalog(monkeypatch):
    """Older scripts call `app refresh`; it must keep working until they migrate."""
    from src.cli.app_commands import app_group

    _install_local_app_store_stub(
        monkeypatch,
        lambda mode="strict": {
            "official": {"loaded": {"zh": 1, "en": 1}, "errors": []},
            "custom": {"loaded": 1, "skipped": 0, "errors": []},
        },
    )

    result = CliRunner().invoke(app_group, ["refresh", "--json"])

    assert result.exit_code == 0
    assert json.loads(result.output.splitlines()[-1])["custom"]["loaded"] == 1
    assert "appstore reload" in result.output


def test_reload_local_flag_requests_the_local_mode(monkeypatch):
    """A pull request verifies an unreleased application with `appstore reload --local`."""
    from src.cli.apphub_cli import appstore

    requested_modes = []

    def reload_app_store_catalog(*_args, mode="strict", **_kwargs):
        requested_modes.append(mode)
        return {
            "official": {"loaded": {"zh": 1, "en": 1}, "errors": []},
            "custom": {"loaded": 0, "skipped": 0, "errors": []},
        }

    _install_local_app_store_stub(monkeypatch, reload_app_store_catalog)

    result = CliRunner().invoke(appstore, ["reload", "--local", "--json"])

    assert result.exit_code == 0
    assert requested_modes == ["local"]

    requested_modes.clear()
    assert CliRunner().invoke(appstore, ["reload", "--json"]).exit_code == 0
    assert requested_modes == ["strict"]
