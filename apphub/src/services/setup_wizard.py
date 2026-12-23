from __future__ import annotations

import ipaddress
import json
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.core.exception import CustomException
from src.schemas.appInstall import Edition, appInstall
from src.services.app_install_service import accept_store_install
from src.services.app_manager import AppManger
from src.services.app_status import appInstalling, appInstallingError
from src.services.marketplace_bootstrap import MarketplaceBootstrapService
from src.services.port_allocator import suggest_ports
from src.services.portainer_manager import PortainerManager
from src.services.product_auth import ProductAuthService


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalize_app_id(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9]", "", str(value or "").strip().lower())
    if not normalized:
        normalized = "app"
    if not normalized[0].isalpha():
        normalized = f"app{normalized}"
    return normalized[:20]


def _get_default_edition(distributions: object) -> str:
    if not isinstance(distributions, list) or not distributions:
        raise CustomException(400, "Invalid Request", "No distribution data is available for this application")

    community_distribution = next(
        (
            distribution
            for distribution in distributions
            if isinstance(distribution, dict) and str(distribution.get("key") or "").strip().lower() == "community"
        ),
        None,
    )
    if community_distribution is None:
        raise CustomException(400, "Invalid Request", "No community edition is available for this application")

    raw_versions = community_distribution.get("value")
    if isinstance(raw_versions, str):
        versions = [version.strip() for version in raw_versions.split(",") if version.strip()]
    elif isinstance(raw_versions, list):
        versions = [version.strip() for version in raw_versions if isinstance(version, str) and version.strip()]
    else:
        versions = []

    non_latest_versions = [version for version in versions if version.lower() != "latest"]
    numeric_versions = [version for version in non_latest_versions if re.search(r"\d", version)]
    if numeric_versions:
        return max(
            numeric_versions,
            key=lambda version: tuple(int(part) for part in re.findall(r"\d+", version)),
        )
    if non_latest_versions:
        return non_latest_versions[0]
    if versions:
        return "latest"
    raise CustomException(400, "Invalid Request", "No community version is available for this application")


_URL_PORT_SCHEMES = {"http", "https", "ws", "wss"}
_SECURE_PORT_SCHEMES = {"https", "wss"}


def _is_proxy_domain(value: str) -> bool:
    host = str(value or "").strip().strip("[]").lower()
    if not host or host == "localhost":
        return False
    try:
        ipaddress.ip_address(host)
        return False
    except ValueError:
        return "." in host


def _port_schemes(port: dict[str, Any]) -> set[str]:
    return {
        str(endpoint.get("scheme") or "").strip().lower()
        for endpoint in port.get("endpoints") or []
        if isinstance(endpoint, dict)
    }


def _is_bindable_domain_port(port: dict[str, Any]) -> bool:
    return (
        port.get("scope") == "public"
        and str(port.get("protocol") or "tcp").lower() == "tcp"
        and port.get("requireDomain") is not False
        and bool(_port_schemes(port) & _URL_PORT_SCHEMES)
    )


def _allows_direct_port(port: dict[str, Any]) -> bool:
    if port.get("public") is not True or port.get("requireDomain") is True:
        return False
    if port.get("requireHttps") is True:
        return bool(_port_schemes(port) & _SECURE_PORT_SCHEMES)
    return True


def _port_identity(port: dict[str, Any]) -> str:
    protocol = str(port.get("protocol") or "tcp").lower()
    return f"{port.get('service')}:{port.get('container_port')}/{protocol}"


def _primary_bindable_port(ports: list[dict[str, Any]], entry: dict[str, Any]) -> dict[str, Any] | None:
    primary_service = entry.get("service")
    primary_port = entry.get("container_port")
    primary_protocol = str(entry.get("protocol") or "tcp").lower()
    for port in ports:
        if not _is_bindable_domain_port(port):
            continue
        if (
            port.get("service") == primary_service
            and port.get("container_port") == primary_port
            and str(port.get("protocol") or "tcp").lower() == primary_protocol
        ):
            return port
    return next((port for port in ports if _is_bindable_domain_port(port)), None)


def _service_install_entry(app: dict[str, Any], dist: str, version: str) -> dict[str, Any] | None:
    versions = app.get("service_install_versions")
    if isinstance(versions, dict) and versions:
        dist_versions = versions.get(dist)
        entry = dist_versions.get(version) if isinstance(dist_versions, dict) else None
        if isinstance(entry, dict):
            return entry
        raise CustomException(409, "Install Not Available", "This application version cannot be installed.")
    entry = app.get("service_install")
    if isinstance(entry, dict) and entry.get("declared"):
        return entry
    return None


def _existing_host_port(settings: dict[str, str], setting: str) -> int | None:
    existing = str(settings.get(setting) or "").strip()
    if not existing:
        return None
    if not re.fullmatch(r"[0-9]{1,5}", existing) or not 1 <= int(existing) <= 65535:
        raise CustomException(400, "Invalid Request", "Invalid host port.")
    return int(existing)


def _suggest_host_ports(
    settings: dict[str, str],
    pending: list[tuple[str, str, dict[str, Any]]],
    *,
    excluded: list[int] | None = None,
) -> None:
    suggestions = suggest_ports(
        [setting for setting, _, _ in pending],
        [[protocol] for _, protocol, _ in pending],
        exclude=excluded or [],
    )
    for (setting, _, group), suggestion in zip(pending, suggestions, strict=True):
        suggested = suggestion.get("port") if isinstance(suggestion, dict) else None
        if suggested is None:
            raise CustomException(409, "Install Not Available", "No free host port is available for this application.")
        settings[setting] = str(suggested)
        group["mapped_port"] = int(suggested)


def _build_install_payload(
    *,
    app_slug: str,
    app: dict[str, Any],
    dist: str,
    version: str,
    app_id: str,
    domain_name: str,
    settings: dict[str, str],
) -> appInstall:
    entry = _service_install_entry(app, dist, version)
    if entry is None:
        return appInstall(
            app_name=app_slug,
            edition=Edition(dist=dist, version=version),
            app_id=app_id,
            proxy_enabled=False,
            domain_names=[domain_name],
            settings=settings,
        )

    ports = [port for port in entry.get("ports") or [] if isinstance(port, dict)]
    primary = _primary_bindable_port(ports, entry)
    proxy_domain = domain_name if _is_proxy_domain(domain_name) else ""
    proxy_enabled = bool(proxy_domain and primary is not None)
    request_settings = dict(settings)
    port_groups: list[dict[str, Any]] = []
    pending_direct: list[tuple[str, str, dict[str, Any]]] = []
    existing_ports: list[int] = []
    for port in ports:
        if port.get("scope") != "public":
            continue
        group_id = _port_identity(port)
        if proxy_enabled and primary is not None and _port_identity(primary) == group_id:
            port_groups.append(
                {
                    "id": group_id,
                    "mapped_port": None,
                    "domains": [proxy_domain],
                    "primary_domain": proxy_domain,
                }
            )
            continue
        if _allows_direct_port(port):
            setting = str(port.get("setting") or "").strip()
            if not setting:
                continue
            protocol = str(port.get("protocol") or "tcp").lower()
            existing = _existing_host_port(request_settings, setting)
            group: dict[str, Any] = {
                "id": group_id,
                "mapped_port": existing,
                "domains": [],
                "primary_domain": None,
            }
            port_groups.append(group)
            if existing is not None:
                existing_ports.append(existing)
            else:
                pending_direct.append((setting, protocol, group))
            continue
        port_groups.append(
            {
                "id": group_id,
                "mapped_port": None,
                "domains": [],
                "primary_domain": None,
            }
        )
    if pending_direct:
        _suggest_host_ports(request_settings, pending_direct, excluded=existing_ports)

    package_revision = app.get("package_revision")
    return appInstall(
        app_name=app_slug,
        edition=Edition(dist=dist, version=version),
        app_id=app_id,
        proxy_enabled=proxy_enabled,
        domain_names=[domain_name] if domain_name else [],
        settings=request_settings,
        port_groups=port_groups,
        direct_host=domain_name or None,
        package_revision=str(package_revision) if package_revision else None,
    )


class SetupWizardService:
    _lock = threading.RLock()

    def __init__(self, data_dir: str | None = None):
        data_root = os.getenv("WEBSOFT9_DATA_ROOT", "/opt/websoft9/data")
        self.data_dir = Path(data_dir or os.getenv("WEBSOFT9_SETUP_WIZARD_DATA_DIR") or f"{data_root}/config/setup-wizard")
        self.state_file = self.data_dir / "state.json"
        self.bootstrap = MarketplaceBootstrapService()

    def should_use_wizard(self) -> bool:
        return self.bootstrap.is_cloud_marketplace()

    def require_enabled(self) -> None:
        if not self.should_use_wizard():
            raise CustomException(404, "Not Found", "The setup wizard is not available for this runtime")

    def is_pending_setup(self) -> bool:
        if not self.should_use_wizard():
            return False
        state = self._load_state()
        if state.get("completed"):
            return False
        # Once the install has been triggered (running or failed), the user
        # should be in the platform, not locked on the setup page.
        return state.get("current_step") not in {"app_init_running", "app_init_failed"}

    def get_state(self, session_token: str | None = None) -> dict[str, Any]:
        base_state = self._load_state()
        app_slug = self.get_app_slug()
        bootstrap_meta = self._read_marketplace_app_metadata()

        if not self.should_use_wizard():
            return self._disabled_state(app_slug, bootstrap_meta)

        current_step = str(base_state.get("current_step") or "welcome")

        # Once the install has been triggered, the setup wizard has done its
        # job.  Return disabled so the frontend redirects away from /setup.
        if current_step in {"app_init_running", "app_init_failed"}:
            return self._disabled_state(app_slug, bootstrap_meta)

        completed = bool(base_state.get("completed"))
        if completed:
            current_step = "complete"
        else:
            status = ProductAuthService().get_status(session_token=session_token)
            if status.get("authenticated"):
                if current_step not in {"app_init_running", "app_init_failed", "complete"}:
                    current_step = "app_init_ready"
            elif current_step not in {"welcome", "platform_init"}:
                current_step = "welcome"

        last_error = base_state.get("last_error")
        return {
            "enabled": True,
            "current_step": current_step,
            "app_slug": app_slug,
            "default_locale": bootstrap_meta.get("default_locale"),
            "installed_app_id": base_state.get("installed_app_id"),
            "completed": completed,
            "tracking_id": base_state.get("tracking_id"),
            "pending_app_id": base_state.get("pending_app_id"),
            "last_error": last_error,
            "updated_at": base_state.get("updated_at") or _utc_now(),
            "completed_at": base_state.get("completed_at"),
        }

    def _disabled_state(self, app_slug: str | None, bootstrap_meta: dict[str, Any]) -> dict[str, Any]:
        return {
            "enabled": False,
            "current_step": "welcome",
            "app_slug": app_slug,
            "default_locale": bootstrap_meta.get("default_locale") if bootstrap_meta else None,
            "installed_app_id": None,
            "completed": False,
            "tracking_id": None,
            "pending_app_id": None,
            "last_error": None,
            "updated_at": _utc_now(),
            "completed_at": None,
        }

    def _find_catalog_app(self, locale: str | None = None) -> tuple[str, dict[str, Any]]:
        app_slug = self.get_app_slug()
        if not app_slug:
            raise CustomException(404, "Marketplace App Not Found", "The marketplace app metadata is unavailable")

        for catalog_locale in self._resolve_catalog_locales(locale):
            apps = AppManger().get_available_apps(catalog_locale)
            app = next((item for item in apps if str(item.get("key") or "").strip().lower() == app_slug), None)
            if app is not None:
                return app_slug, app
        raise CustomException(404, "Marketplace App Not Found", f"The app '{app_slug}' was not found in the app catalog")

    def _build_app_info(self, app_slug: str, app: dict[str, Any]) -> dict[str, Any]:
        settings = {
            str(key): "" if value is None else str(value)
            for key, value in (app.get("settings") or {}).items()
            if str(key).strip()
        }
        required_inputs = [
            {
                "name": key,
                "label": key,
                "type": "password" if "PASSWORD" in key.upper() else "number" if "PORT" in key.upper() else "text",
                "required": True,
                "default_value": value or None,
                "placeholder": None,
                "description": None,
            }
            for key, value in settings.items()
            if not str(value).strip()
        ]

        edition = _get_default_edition(app.get("distribution"))

        return {
            "app_slug": app_slug,
            "display_name": str(app.get("trademark") or app_slug),
            "logo_url": str(((app.get("logo") or {}).get("imageurl") or "")).strip() or None,
            "edition": edition,
            "default_app_id": _normalize_app_id(app_slug),
            "is_web_app": bool(app.get("is_web_app")),
            "requires_user_inputs": len(required_inputs) > 0,
            "required_inputs": required_inputs,
            "settings": settings,
        }

    def get_app(self, locale: str | None = None) -> dict[str, Any]:
        self.require_enabled()
        app_slug, app = self._find_catalog_app(locale)
        return self._build_app_info(app_slug, app)

    def mark_platform_init_complete(self, session_token: str | None = None) -> dict[str, Any]:
        self.require_enabled()
        self._require_authenticated(session_token)
        state = self._update_state(current_step="app_init_ready", last_error=None)
        return {
            "current_step": state["current_step"],
            "updated_at": state["updated_at"],
        }

    def install_app(
        self, payload: dict[str, Any], session_token: str | None = None, endpoint_id: int | None = None
    ) -> dict[str, Any]:
        self.require_enabled()
        self._require_authenticated(session_token)
        app_slug, app = self._find_catalog_app()
        app_info = self._build_app_info(app_slug, app)
        settings = dict(app_info.get("settings") or {})
        for key, value in (payload.get("user_inputs") or {}).items():
            settings[str(key)] = str(value)

        dist = "community"
        version = str(payload.get("edition") or app_info["edition"])
        app_id = str(payload.get("app_id") or app_info["default_app_id"])
        domain_name = str(payload.get("domain_name") or "").strip()
        install_payload = _build_install_payload(
            app_slug=app_slug,
            app=app,
            dist=dist,
            version=version,
            app_id=app_id,
            domain_name=domain_name,
            settings=settings,
        )

        resolved_endpoint_id = endpoint_id if endpoint_id is not None else PortainerManager().get_local_endpoint_id()
        try:
            accepted = accept_store_install(install_payload, resolved_endpoint_id)
        except CustomException as e:
            self._update_state(
                current_step="app_init_failed",
                last_error={
                    "code": e.code or "INSTALL_VALIDATION_FAILED",
                    "message": str(e.details or e.message),
                    "retryable": True,
                    "field_names": [],
                },
            )
            raise

        self._update_state(
            current_step="app_init_running",
            tracking_id=accepted.tracking_id,
            pending_app_id=accepted.app_id,
            installed_app_id=None,
            last_error=None,
        )
        return {
            "tracking_id": accepted.tracking_id,
            "current_step": "app_init_running",
        }

    def get_install_status(self, tracking_id: str) -> dict[str, Any]:
        self.require_enabled()
        state = self._load_state()
        pending_app_id = state.get("pending_app_id")
        if state.get("tracking_id") != tracking_id:
            raise CustomException(404, "Install Task Not Found", "The requested setup-wizard install task was not found")

        running_task = appInstalling.get(tracking_id)
        if running_task is not None:
            return {
                "status": "running",
                "current_step": "app_init_running",
                "installed_app_id": None,
                "last_error": None,
            }

        failed_task = appInstallingError.get(tracking_id)
        if failed_task is not None:
            error = {
                "code": "INSTALL_TASK_FAILED",
                "message": str(failed_task.get("error") or "准备失败，请重试。"),
                "retryable": True,
                "field_names": [],
            }
            self._update_state(current_step="app_init_failed", last_error=error)
            return {
                "status": "failed",
                "current_step": "app_init_failed",
                "installed_app_id": None,
                "last_error": error,
            }

        app_id = str(state.get("installed_app_id") or pending_app_id or "").strip()
        if app_id:
            try:
                AppManger().get_app_by_id(app_id)
                return {
                    "status": "succeeded",
                    "current_step": "complete",
                    "installed_app_id": app_id,
                    "last_error": None,
                }
            except Exception:
                pass

        return {
            "status": "running",
            "current_step": "app_init_running",
            "installed_app_id": None,
            "last_error": None,
        }

    def complete(self, session_token: str | None = None) -> dict[str, Any]:
        self.require_enabled()
        self._require_authenticated(session_token)
        state = self._load_state()
        installed_app_id = str(state.get("installed_app_id") or state.get("pending_app_id") or "").strip()
        if not installed_app_id:
            raise CustomException(400, "Invalid Request", "The setup wizard has no installed app to complete")

        completed_at = _utc_now()
        next_state = self._update_state(
            current_step="complete",
            completed=True,
            installed_app_id=installed_app_id,
            completed_at=completed_at,
            tracking_id=state.get("tracking_id"),
            pending_app_id=installed_app_id,
            last_error=None,
        )
        return {
            "current_step": next_state["current_step"],
            "installed_app_id": installed_app_id,
            "completed": True,
            "completed_at": completed_at,
        }

    def get_app_slug(self) -> str | None:
        metadata = self._read_marketplace_app_metadata()
        app_slug = str(metadata.get("app_slug") or "").strip().lower()
        return app_slug or None

    def _require_authenticated(self, session_token: str | None) -> dict[str, Any]:
        status = ProductAuthService().get_status(session_token=session_token)
        if not status.get("authenticated"):
            raise CustomException(401, "Authentication Required", "Sign in before continuing the setup wizard")
        return status

    def _read_marketplace_app_metadata(self) -> dict[str, Any]:
        return self.bootstrap.read()

    def _resolve_catalog_locales(self, locale: str | None) -> list[str]:
        # Use explicit locale if provided, otherwise fall back to the
        # default_locale from marketplace bootstrap metadata.
        locale_to_use = locale or self._read_marketplace_app_metadata().get("default_locale")
        preferred_locale = "zh" if str(locale_to_use or "").strip().lower().startswith("zh") else "en"
        locales = [preferred_locale]
        for fallback_locale in ("en", "zh"):
            if fallback_locale not in locales:
                locales.append(fallback_locale)
        return locales

    def _default_state(self) -> dict[str, Any]:
        return {
            "current_step": "welcome",
            "installed_app_id": None,
            "completed": False,
            "tracking_id": None,
            "pending_app_id": None,
            "last_error": None,
            "updated_at": _utc_now(),
            "completed_at": None,
        }

    def _load_state(self) -> dict[str, Any]:
        with self._lock:
            if not self.state_file.exists():
                return self._default_state()
            try:
                payload = json.loads(self.state_file.read_text(encoding="utf-8"))
            except Exception:
                return self._default_state()
            if not isinstance(payload, dict):
                return self._default_state()
            state = self._default_state()
            state.update(payload)
            return state

    def _write_state(self, state: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            self.state_file.write_text(json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
        return state

    def _update_state(self, **changes: Any) -> dict[str, Any]:
        state = self._load_state()
        state.update(changes)
        state["updated_at"] = _utc_now()
        return self._write_state(state)
