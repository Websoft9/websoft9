"""Shared store installation entrypoint.

Both the App Store install endpoints and the cloud-marketplace setup wizard use this module so
V3 package staging, revision checks, validation, domain reservation and background deployment
stay on one code path.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from src.core.config import ConfigManager
from src.core.exception import CustomException
from src.schemas.appInstall import appInstall
from src.schemas.appInstallAcceptedResponse import AppInstallAcceptedResponse
from src.services.app_manager import AppManger
from src.services.apps_stream_cache import apps_stream_cache
from src.services.appstore_availability import require_appstore_assets
from src.services.common_check import install_validate
from src.services.service_package import resolve_service_package, service_package_revision


def accept_store_install(
    app_install: appInstall,
    endpoint_id: int | None,
    library_path: str | None = None,
) -> AppInstallAcceptedResponse:
    """Stage, validate and start an official or local store installation."""
    if not library_path:
        require_appstore_assets()
    if Path(app_install.app_name).name != app_install.app_name or app_install.app_name in {"", ".", ".."}:
        raise CustomException(400, "Invalid Request", "Invalid application key.")
    source = Path(library_path or ConfigManager("system.ini").get_value("docker_library", "path")) / app_install.app_name
    workspace = None
    from src.services.domain_check import release_install_domains, reserve_install_domains

    domain_reservation = None
    app_manager = AppManger()
    try:
        try:
            resolved = resolve_service_package(source, app_install.edition.dist, app_install.edition.version)
        except (ValueError, KeyError, TypeError, OSError) as exc:
            raise CustomException(409, "Install Not Available", f"Invalid application package: {exc}") from exc
        if resolved is not None:
            workspace = TemporaryDirectory(prefix="w9-install-source-")
            staged = Path(workspace.name) / app_install.app_name
            shutil.copytree(source, staged)
            if app_install.package_revision and service_package_revision(staged) != app_install.package_revision:
                raise CustomException(
                    409, "Application Package Changed", "Refresh the App Store and select the package again."
                )
            library_path = workspace.name
        install_validate(app_install, endpoint_id, library_path)
        requested_domains = (
            [domain for group in app_install.port_groups for domain in group.domains]
            if app_install.port_groups is not None
            else (app_install.domain_names or [])
            if app_install.proxy_enabled
            else []
        )
        domain_reservation = reserve_install_domains(requested_domains, app_install.app_id)
        tracked_app_id, tracking_id = app_manager.create_installation_tracking(app_install, library_path)
        apps_stream_cache.invalidate(tracked_app_id)

        def deploy():
            try:
                app_manager.install_app(app_install, endpoint_id, tracked_app_id, tracking_id, library_path)
            finally:
                apps_stream_cache.invalidate(tracked_app_id)
                release_install_domains(domain_reservation)
                if workspace is not None:
                    workspace.cleanup()

        Thread(target=deploy, daemon=True).start()
    except Exception:
        release_install_domains(domain_reservation)
        if workspace is not None:
            workspace.cleanup()
        raise
    return AppInstallAcceptedResponse(
        message="Success",
        details="The app is installing and can be viewed through 'My Apps.'",
        app_id=tracked_app_id,
        tracking_id=tracking_id,
    )
