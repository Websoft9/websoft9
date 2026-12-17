import asyncio
import datetime
import json
import shutil
from pathlib import Path as FilePath
from tempfile import TemporaryDirectory
from threading import Thread
from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, Depends, Path, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from src.core.config import ConfigManager
from src.core.exception import CustomException
from src.core.logger import logger
from src.schemas.appAccess import (
    AppAccessCertificateRequest,
    AppAccessCustomCertificateRequest,
    AppAccessDomainBindingRequest,
    AppAccessOverviewResponse,
    AppAccessPortsUpdateRequest,
    AppAccessProfile,
    AppAccessProfileUpdateRequest,
    AppAccessRootUrlRequest,
    AppCliCommandRequest,
    AppCliCommandResult,
    AppCredentialResult,
)
from src.schemas.appAvailable import AppAvailableResponse
from src.schemas.appCatalog import AppCatalogResponse
from src.schemas.appComposeInstall import (
    ComposeInstallAcceptedResponse,
    ComposeInstallRequest,
    ComposeValidationRequest,
    ComposeValidationResponse,
)
from src.schemas.appCustomFields import AppCustomFieldResponse, AppCustomFieldsRequest
from src.schemas.appDatabase import AppDatabasesResponse
from src.schemas.appInstall import ExternalDatabaseConnectionTestRequest, appInstall
from src.schemas.appInstallAcceptedResponse import AppInstallAcceptedResponse
from src.schemas.appPhpInfo import AppPhpInfoResponse
from src.schemas.appPhpMigration import AppPhpMigrationRequest
from src.schemas.appResponse import AppResponse
from src.schemas.errorResponse import ErrorResponse
from src.schemas.scheduledTasks import ImagePrewarmRequest
from src.services.app_access_manager import AppAccessManager
from src.services.app_database_manager import AppDatabaseManager
from src.services.app_manager import AppManger
from src.services.app_status import get_app_custom_fields, request_install_cancel, save_app_custom_fields
from src.services.apps_stream_cache import apps_stream_cache
from src.services.appstore_availability import require_appstore_assets
from src.services.common_check import install_validate
from src.services.compose_install import (
    install_compose_application,
    prepare_compose_install_tracking,
    validate_compose_installation,
)
from src.services.external_database import (
    filter_external_database_profiles,
    v3_external_database_service_allows,
)
from src.services.gitea_manager import GiteaManager
from src.services.image_prewarm import ImagePrewarmService, prewarm_selection_key
from src.services.install_profile import (
    get_external_database_type,
    is_external_database_profile,
    validate_external_database_connection,
)
from src.services.local_app_store import (
    get_local_app_store_apps,
    reload_app_store_catalog,
    resolve_local_app_store_root,
)
from src.services.portainer_manager import PortainerManager
from src.services.product_auth import ProductAuthService, get_product_session_token
from src.services.scheduled_tasks import ScheduledTaskService
from src.services.service_package import resolve_service_package, service_package_revision

router = APIRouter()


@router.post(
    "/apps/images/prewarm",
    status_code=202,
    responses={
        400: {"model": ErrorResponse},
        401: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def enqueue_app_image_prewarm(payload: ImagePrewarmRequest, session_token: Optional[str] = Depends(get_product_session_token)):
    service = ScheduledTaskService()
    operator = service.auth_service._require_authenticated_operator(session_token)
    if payload.origin == "official":
        require_appstore_assets()
    version_key = prewarm_selection_key(payload.version, payload.dist, payload.origin)
    existing = service.get_prewarm_task(session_token, payload.app_name, version_key)
    if existing and existing["queue_state"] in {"success", "failed", "cancelled"}:
        task = service.retry_prewarm(session_token, existing["task_id"], refresh=payload.refresh)
    else:
        task = service.enqueue_prewarm(session_token, payload.app_name, version_key, refresh=payload.refresh)
    service.dispatch_prewarm()
    return service._public_task(service._get_task(str(operator["id"]), task["task_id"]))


@router.get(
    "/apps/images/prewarm/status",
    responses={
        400: {"model": ErrorResponse},
        401: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def get_app_image_prewarm_status(
    app_name: str = Query(...),
    version: str = Query(...),
    session_token: Optional[str] = Depends(get_product_session_token),
    dist: str = "community",
    origin: str = "official",
):
    version_key = prewarm_selection_key(version, dist, origin)
    status = ImagePrewarmService().status(app_name, version_key)
    status["version"] = version
    status["task"] = ScheduledTaskService().get_prewarm_task(session_token, app_name, version_key)
    return status


@router.get(
    "/apps/catalog/{locale}",
    summary="List Catalogs",
    description="Primary App Store catalog payload for product-origin shells.",
    responses={
        200: {"model": list[AppCatalogResponse]},
        400: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def get_catalog_apps(
    locale: str = Path(..., description="Language to get catalogs from", pattern="^(zh|en)(-[A-Za-z]{2})?$"),
):
    return AppManger().get_catalog_apps(locale)


@router.get(
    "/apps/available/{locale}",
    summary="List Available Apps",
    description="Primary App Store browse payload for product-origin shells. Media URLs preserve the original remote addresses when available, with local default paths only for missing or invalid assets.",
    responses={
        200: {"model": list[AppAvailableResponse]},
        400: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def get_available_apps(
    locale: str = Path(..., description="Language to get available apps from", pattern="^(zh|en)(-[A-Za-z]{2})?$"),
):
    return AppManger().get_available_apps(locale)


@router.get("/apps/local/available", summary="List Local App Store Apps")
def get_local_available_apps():
    try:
        return filter_external_database_profiles(get_local_app_store_apps())
    except ValueError as exc:
        raise CustomException(503, "Service Unavailable", str(exc)) from exc


@router.post(
    "/apps/local/refresh",
    summary="Reload App Store Catalogs (deprecated)",
    description="Deprecated: use POST /appstore/reload. Kept so older console builds and scripts keep working.",
    deprecated=True,
)
def refresh_local_apps():
    # Deprecated entry point: the catalogs belong to the App Store, and the
    # operation reloads them instead of fetching. `POST /appstore/reload` is the
    # supported route; this alias keeps older console builds and scripts working.
    return reload_app_store_catalog()


@router.get(
    "/apps",
    summary="List Installed Apps",
    description="List all installed apps",
    responses={
        200: {"model": list[AppResponse]},
        400: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
def get_apps(
    endpointId: int = Query(None, description="Endpoint ID to get apps from. If not set, get apps from the local endpoint"),
    locale: str = Query("en", description="Language used to resolve installed app media", pattern="^(zh|en)(-[A-Za-z]{2})?$"),
):
    return AppManger().get_apps(endpointId, locale)


@router.get(
    "/apps/stream",
    summary="Stream Installed Apps",
    description="Server-sent events stream for installed app inventory snapshots.",
    responses={
        200: {"description": "Apps stream established"},
        400: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
async def stream_apps(
    request: Request,
    endpointId: int = Query(None, description="Endpoint ID to get apps from. If not set, get apps from the local endpoint"),
    locale: str = Query("en", description="Language used to resolve installed app media", pattern="^(zh|en)(-[A-Za-z]{2})?$"),
):
    async def event_generator():
        last_digest: str | None = None

        while True:
            if await request.is_disconnected():
                break

            sleep_seconds = 5.0

            try:
                snapshot = apps_stream_cache.get_snapshot(endpointId, locale, force_refresh=last_digest is None)
                sleep_seconds = min(max(snapshot.refresh_interval_seconds, 1.0), 5.0)

                if snapshot.digest != last_digest:
                    last_digest = snapshot.digest
                    yield f"retry: {int(snapshot.refresh_interval_seconds * 1000)}\n"
                    yield f"event: snapshot\ndata: {snapshot.event_json}\n\n"
                else:
                    yield ": keep-alive\n\n"
            except Exception as exc:
                logger.warning(f"Apps stream failed: {exc}")
                payload = json.dumps({"message": "Apps stream refresh failed"}, separators=(",", ":"))
                yield f"event: error\ndata: {payload}\n\n"

            await asyncio.sleep(sleep_seconds)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get(
    "/databases",
    summary="List External Databases",
    description="List external databases across installed apps.",
    responses={
        200: {"description": "Successful Response"},
        400: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
def get_external_databases(
    endpointId: int = Query(
        None, description="Endpoint ID to get databases from. If not set, get databases from the local endpoint"
    ),
    locale: str = Query("en", description="Language used to resolve installed app media", pattern="^(zh|en)(-[A-Za-z]{2})?$"),
):
    return AppManger().get_external_databases(endpointId, locale)


@router.get(
    "/apps/{app_id}",
    summary="Inspect App",
    description="Retrieve details about an app",
    responses={
        200: {"model": AppResponse},
        400: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
def get_app_by_id(
    app_id: str = Path(..., description="App ID to get details from"),
    endpointId: int = Query(
        None, description="Endpoint ID to get app details from. If not set, get details from the local endpoint"
    ),
    locale: str = Query("en", description="Language used to resolve installed app media", pattern="^(zh|en)(-[A-Za-z]{2})?$"),
):
    return AppManger().get_app_by_id(app_id, endpointId, locale)


@router.get(
    "/apps/{app_id}/access",
    summary="Inspect App Access",
    description="Retrieve access definition, proxy bindings, and certificate options for an app",
    responses={
        200: {"model": AppAccessOverviewResponse},
        400: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
def get_app_access(
    request: Request,
    app_id: str = Path(..., description="App ID to inspect access for"),
    endpointId: int = Query(None, description="Endpoint ID to inspect app details from. If not set, use the local endpoint"),
):
    return AppAccessManager().get_access_overview(app_id, endpointId, public_host=request.url.hostname)


@router.get(
    "/apps/{app_id}/databases",
    summary="Inspect App Databases",
    description=(
        "Resolve the database declaration of an installed app against that installation. "
        "Returns declaration=v2 with resolved components, or legacy/missing so the caller keeps "
        "its previous rendering. Values that cannot be resolved are returned as null."
    ),
    responses={
        200: {"model": AppDatabasesResponse},
        400: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
def get_app_databases(
    app_id: str = Path(..., description="App ID to inspect databases for"),
    endpointId: int = Query(None, description="Endpoint ID to inspect the app from. If not set, use the local endpoint"),
):
    return AppDatabaseManager().get_databases(app_id, endpointId)


@router.post(
    "/apps/{app_id}/access/credentials/{field}",
    response_model=AppCredentialResult,
    summary="Read App Runtime Credential",
)
def read_app_credential(
    response: Response,
    app_id: str = Path(...),
    field: str = Path(..., pattern=r"^(?:setup-)?(?:username|password|token)(?:-[1-9][0-9]*)?$"),
    endpointId: int = Query(None),
    session_token: Optional[str] = Depends(get_product_session_token),
):
    ProductAuthService()._require_authenticated_operator(session_token)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return AppAccessManager().resolve_credential(app_id, field, endpointId)


@router.post(
    "/apps/{app_id}/access/cli",
    response_model=AppCliCommandResult,
    summary="Execute Allowed App CLI Command",
)
def execute_app_cli_command(
    response: Response,
    payload: AppCliCommandRequest = Body(...),
    app_id: str = Path(...),
    endpointId: int = Query(None),
    session_token: Optional[str] = Depends(get_product_session_token),
):
    ProductAuthService()._require_authenticated_operator(session_token)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return AppAccessManager().execute_cli_command(app_id, payload.command, endpointId)


@router.put(
    "/apps/{app_id}/access/profile",
    summary="Update App Access Profile",
    description="Persist the selected web access target for an app",
    responses={
        200: {"model": AppAccessProfile},
        400: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
def update_app_access_profile(
    payload: AppAccessProfileUpdateRequest = Body(...),
    app_id: str = Path(..., description="App ID to update access profile for"),
    endpointId: int = Query(None, description="Endpoint ID to inspect app details from. If not set, use the local endpoint"),
):
    return AppAccessManager().update_profile(
        app_id,
        payload.enabled,
        payload.forward_host,
        payload.forward_port,
        payload.forward_scheme,
        endpointId,
    )


@router.put(
    "/apps/{app_id}/access/domains",
    summary="Save App Domains",
    description="Create or update proxy bindings for an app using the current access profile",
    responses={
        200: {"model": dict},
        400: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
def save_app_access_domains(
    payload: AppAccessDomainBindingRequest = Body(...),
    app_id: str = Path(..., description="App ID to bind domains for"),
    endpointId: int = Query(None, description="Endpoint ID to inspect app details from. If not set, use the local endpoint"),
):
    return AppAccessManager().save_domain_binding(
        app_id, payload.domain_names, payload.certificate_id, payload.ssl_forced, payload.proxy_id, endpointId,
        service=payload.service, container_port=payload.container_port,
    )


@router.put(
    "/apps/{app_id}/access/ports",
    summary="Update App Access Ports",
    description="Open, move, or close host ports of installed service groups and redeploy the app",
    responses={
        200: {"model": dict},
        400: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
def update_app_access_ports(
    request: Request,
    payload: AppAccessPortsUpdateRequest = Body(...),
    app_id: str = Path(..., description="App ID to update access ports for"),
    endpointId: int = Query(None, description="Endpoint ID to inspect app details from. If not set, use the local endpoint"),
):
    client_host = request.headers.get("Host", "")
    return AppAccessManager().update_group_ports(
        app_id,
        [group.model_dump() for group in payload.groups],
        endpointId,
        client_host=client_host,
    )


@router.put(
    "/apps/{app_id}/access/root-url",
    summary="Update App Root URL",
    description="Persist the selected bound domain as the application root URL",
    responses={
        200: {"model": dict},
        400: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
def update_app_access_root_url(
    payload: AppAccessRootUrlRequest = Body(...),
    app_id: str = Path(..., description="App ID to update root URL for"),
    endpointId: int = Query(None, description="Endpoint ID to inspect app details from. If not set, use the local endpoint"),
):
    return AppAccessManager().update_root_url(app_id, payload.domain_name, endpointId,
                                             service=payload.service, container_port=payload.container_port)


@router.delete(
    "/apps/{app_id}/access/domains/{proxy_id}",
    summary="Delete App Domain Binding",
    description="Remove a proxy binding from an app",
    status_code=204,
    responses={
        204: {"description": "Delete domain binding success"},
        400: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
def delete_app_access_domain(
    request: Request,
    response: Response,
    app_id: str = Path(..., description="App ID to remove proxy binding from"),
    proxy_id: int = Path(..., description="Proxy ID to delete"),
    endpointId: int = Query(None, description="Endpoint ID to inspect app details from. If not set, use the local endpoint"),
    fallback: str = Query("existing", pattern="^(existing|internal|publish)$"),
    replacement_domain: str | None = Query(None, min_length=1, max_length=253),
):
    manager = AppAccessManager()
    arguments = (app_id, proxy_id, request.headers.get("Host", ""), endpointId)
    options = {}
    if fallback != "existing":
        options["fallback"] = fallback
    if replacement_domain is not None:
        options["replacement_domain"] = replacement_domain
    manager.delete_domain_binding(*arguments, **options)


@router.post(
    "/apps/{app_id}/access/certificates/letsencrypt",
    summary="Issue Let's Encrypt Certificate",
    description="Request a Let's Encrypt certificate through Nginx Proxy Manager and optionally bind it to a proxy host",
    responses={
        200: {"model": dict},
        400: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
def issue_app_letsencrypt_certificate(
    payload: AppAccessCertificateRequest = Body(...),
    app_id: str = Path(..., description="App ID to request a certificate for"),
    endpointId: int = Query(None, description="Endpoint ID to inspect app details from. If not set, use the local endpoint"),
):
    return AppAccessManager().issue_letsencrypt_certificate(
        app_id, payload.email, payload.domain_names, payload.proxy_id, endpointId
    )


@router.post(
    "/apps/{app_id}/access/certificates/custom",
    summary="Upload Custom SSL Certificate",
    description="Upload a custom PEM certificate and key through Nginx Proxy Manager and optionally bind it to a proxy host",
    responses={
        200: {"model": dict},
        400: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
def upload_app_custom_certificate(
    payload: AppAccessCustomCertificateRequest = Body(...),
    app_id: str = Path(..., description="App ID to upload a certificate for"),
    endpointId: int = Query(None, description="Endpoint ID to inspect app details from. If not set, use the local endpoint"),
):
    return AppAccessManager().upload_custom_certificate(
        app_id, payload.nice_name, payload.certificate_pem, payload.key_pem, payload.proxy_id, payload.domain_names, endpointId
    )


@router.get(
    "/apps/{app_id}/php",
    summary="Inspect PHP runtime",
    description="Retrieve PHP version and modules for PHP-capable apps",
    responses={
        200: {"model": AppPhpInfoResponse},
        400: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
def get_app_php_info(
    app_id: str = Path(..., description="App ID to inspect PHP runtime from"),
    endpointId: int = Query(None, description="Endpoint ID to inspect app details from. If not set, use the local endpoint"),
):
    return AppManger().get_php_info(app_id, endpointId)


@router.post(
    "/apps/{app_id}/php/migration-request",
    summary="Submit PHP migration request",
    description="Submit a PHP version migration request for PHP-capable apps",
    responses={
        200: {"description": "PHP migration request accepted"},
        400: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
def submit_app_php_migration_request(
    payload: AppPhpMigrationRequest,
    app_id: str = Path(..., description="App ID to request PHP migration for"),
    endpointId: int = Query(None, description="Endpoint ID to inspect app details from. If not set, use the local endpoint"),
):
    return AppManger().request_php_migration(app_id, payload.target_version, payload.remarks, endpointId)


@router.post(
    "/apps/install",
    summary="Install App",
    response_model=AppInstallAcceptedResponse,
    response_model_exclude_defaults=True,
    description="Install an app on an endpoint",
    responses={
        200: {"model": AppInstallAcceptedResponse},
        400: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def apps_install(
    appInstall: appInstall,
    endpointId: int = Query(None, description="Endpoint ID to install app on,if not set, install on the local endpoint"),
):
    return _accept_store_install(appInstall, endpointId)


@router.post(
    "/apps/local/install",
    summary="Install Local App Store App",
    response_model=AppInstallAcceptedResponse,
    response_model_exclude_defaults=True,
)
async def local_apps_install(
    appInstall: appInstall,
    endpointId: int = Query(None, description="Endpoint ID to install app on, if not set, install on the local endpoint"),
):
    try:
        local_apps = get_local_app_store_apps()
    except ValueError as exc:
        raise CustomException(503, "Service Unavailable", str(exc)) from exc

    requested_key = appInstall.app_name.strip().lower()
    requested_version = appInstall.edition.version
    local_app = next((app for app in local_apps if app.get("key", "").lower() == requested_key), None)
    if local_app is None:
        raise CustomException(400, "Invalid Request", f"app_name:{appInstall.app_name} not supported by the local app store")
    versions = [version for item in local_app.get("distribution") or []
                if isinstance(item, dict) and item.get("key") == appInstall.edition.dist
                and isinstance(item.get("value"), list) for version in item["value"]]
    if requested_version not in versions:
        raise CustomException(400, "Invalid Request", f"app_version:{requested_version} not supported by the local app store")

    return _accept_store_install(appInstall, endpointId, str(resolve_local_app_store_root() / "apps"))


def _accept_store_install(app_install: appInstall, endpoint_id: int | None,
                          library_path: str | None = None) -> AppInstallAcceptedResponse:
    if not library_path:
        require_appstore_assets()
    if FilePath(app_install.app_name).name != app_install.app_name or app_install.app_name in {"", ".", ".."}:
        raise CustomException(400, "Invalid Request", "Invalid application key.")
    source = FilePath(library_path or ConfigManager("system.ini").get_value("docker_library", "path")) / app_install.app_name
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
            staged = FilePath(workspace.name) / app_install.app_name
            shutil.copytree(source, staged)
            if app_install.package_revision and service_package_revision(staged) != app_install.package_revision:
                raise CustomException(409, "Application Package Changed", "Refresh the App Store and select the package again.")
            library_path = workspace.name
        install_validate(app_install, endpoint_id, library_path)
        requested_domains = ([domain for group in app_install.port_groups for domain in group.domains]
                     if app_install.port_groups is not None else
                     (app_install.domain_names or []) if app_install.proxy_enabled else [])
        domain_reservation = reserve_install_domains(requested_domains, app_install.app_id)
        tracked_app_id, tracking_id = app_manager.create_installation_tracking(app_install, library_path)

        def deploy():
            try:
                app_manager.install_app(app_install, endpoint_id, tracked_app_id, tracking_id, library_path)
            finally:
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


@router.post("/apps/{app_id}/install/cancel", status_code=202, responses={409: {"model": ErrorResponse}})
def cancel_app_install(app_id: str = Path(..., description="App ID whose image pull should be cancelled")):
    tracking_id = request_install_cancel(app_id)
    if tracking_id is None:
        raise CustomException(409, "Installation Cannot Be Cancelled", "The application is not currently pulling images.")
    return {"app_id": app_id, "tracking_id": tracking_id, "cancel_requested": True}


@router.post(
    "/apps/install/external-db/test-connection",
    summary="Test External Database Connection",
    responses={
        200: {"model": dict},
        400: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def test_external_database_install_connection(payload: ExternalDatabaseConnectionTestRequest):
    if payload.app_origin == "local":
        if not any(app.get("key") == payload.app_name for app in get_local_app_store_apps()):
            raise CustomException(400, "Invalid Request", "The application is not in the local app store.")
        library_path = resolve_local_app_store_root() / "apps"
    else:
        require_appstore_assets()
        library_path = ConfigManager("system.ini").get_value("docker_library", "path")
    app_directory = f"{library_path}/{payload.app_name}"
    if payload.service or payload.driver:
        if not payload.service or not payload.driver:
            raise CustomException(400, "Invalid Request", "The external database service and driver are required.")
        try:
            variables = json.loads(FilePath(app_directory, "variables.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CustomException(400, "Invalid Request", "The selected application package is not available.") from exc
        if not v3_external_database_service_allows(variables, payload.service, payload.driver):
            raise CustomException(
                400, "Invalid Request", "The selected service does not support this external database driver."
            )
        database_type = payload.driver.strip().lower()
        database_name = payload.database or payload.database_name
    else:
        if not payload.profile:
            raise CustomException(400, "Invalid Request", "The selected installation profile does not use an external database.")
        if not is_external_database_profile(app_directory, payload.profile):
            raise CustomException(400, "Invalid Request", "The selected installation profile does not use an external database.")
        database_type = get_external_database_type(app_directory)
        database_name = payload.database_name

    actual_type = validate_external_database_connection(
        database_type,
        payload.host,
        payload.port,
        database_name,
        payload.username,
        payload.password,
    )
    return {"status": "success", "database_type": actual_type.database_type}


@router.post(
    "/apps/install/compose",
    summary="Install Custom Compose Application",
    response_model=ComposeInstallAcceptedResponse,
    response_model_exclude_defaults=True,
    description="Install a custom Docker Compose application through the same AppHub-managed repository and stack pipeline used by the marketplace.",
    responses={
        200: {"model": ComposeInstallAcceptedResponse},
        400: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
async def install_compose_app(
    payload: ComposeInstallRequest,
    endpointId: int = Query(None, description="Endpoint ID to install on. If not set, install on the local endpoint"),
):
    validate_compose_installation(payload)
    tracked_app_id, tracking_id = prepare_compose_install_tracking(payload)
    Thread(target=install_compose_application, args=(payload, endpointId, tracked_app_id, tracking_id), daemon=True).start()
    return ComposeInstallAcceptedResponse(
        message="Success",
        details="The compose application is installing and can be viewed through 'My Apps'.",
        app_id=tracked_app_id,
        tracking_id=tracking_id,
    )


@router.post(
    "/apps/install/compose/validate",
    summary="Validate Custom Compose Installation",
    response_model=ComposeValidationResponse,
    response_model_exclude_defaults=True,
    description="Validate uploaded or inline-authored Docker Compose content through AppHub-owned parsing.",
    responses={
        200: {"model": ComposeValidationResponse},
        400: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
def validate_compose_install(
    payload: ComposeValidationRequest,
):
    return validate_compose_installation(payload)

    # async def log_generator(queue: asyncio.Queue):
    #     while True:
    #         message = await queue.get()
    #         if message is None:
    #             break
    #         yield f"{message}\n"

    # queue = asyncio.Queue()
    # app_manager = AppManger()
    # asyncio.create_task(app_manager.install_app(appInstall, endpointId, queue))
    # return StreamingResponse(log_generator(queue), media_type="text/plain",status_code=200)


@router.post(
    "/apps/{app_id}/start",
    summary="Start App",
    description="Start an app on an endpoint",
    status_code=204,
    responses={
        204: {"description": "App started successfully"},
        400: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
def app_start(
    app_id: str = Path(..., description="App ID to start"),
    endpointId: int = Query(None, description="Endpoint ID to start app on. If not set, start on the local endpoint"),
):
    AppManger().start_app(app_id, endpointId)


@router.post(
    "/apps/{app_id}/stop",
    summary="Stop App",
    response_model_exclude_defaults=True,
    description="Stop an app on an endpoint",
    status_code=204,
    responses={
        204: {"description": "App stopped successfully"},
        400: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
def app_stop(
    app_id: str = Path(..., description="App ID to stop"),
    endpointId: int = Query(None, description="Endpoint ID to stop app on. If not set, stop on the local endpoint"),
):
    AppManger().stop_app(app_id, endpointId)


@router.post(
    "/apps/{app_id}/restart",
    summary="Restart App",
    response_model_exclude_defaults=True,
    description="Restart an app on an endpoint",
    status_code=204,
    responses={
        204: {"description": "App restarted successfully"},
        400: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
def app_restart(
    app_id: str = Path(..., description="App ID to restart"),
    endpointId: int = Query(None, description="Endpoint ID to Restart app on. If not set, Restart on the local endpoint"),
):
    AppManger().restart_app(app_id, endpointId)


@router.put(
    "/apps/{app_id}/redeploy",
    summary="Redeploy App",
    response_model_exclude_defaults=True,
    description="Redeploy an app on an endpoint",
    # status_code=200,
    responses={
        200: {"description": "Success"},
        400: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
async def app_redeploy(
    app_id: str = Path(..., description="App ID to redeploy"),
    endpointId: int = Query(None, description="Endpoint ID to redeploy app on. If not set, redeploy on the local endpoint"),
    pullImage: bool = Query(..., description="Whether to pull the image when redeploying the app"),
):

    async def log_generator(queue: asyncio.Queue):
        error_occurred = False
        try:
            while True:
                item = await queue.get()

                # 构建基础消息结构
                log_entry: Dict[str, Any] = {"timestamp": datetime.datetime.now().isoformat(), "type": "log", "data": None}

                # 处理不同消息类型
                if isinstance(item, dict):
                    if item.get("type") == "error":
                        log_entry.update(
                            {
                                "type": "error",
                                "code": item.get("code", 500),
                                "message": item.get("message", "Unknown error"),
                                "details": item.get("details"),
                            }
                        )
                        error_occurred = True
                    elif item.get("type") == "end":
                        log_entry["type"] = "end"
                    else:
                        log_entry["data"] = item
                elif isinstance(item, CustomException):
                    log_entry.update(
                        {"type": "error", "code": item.status_code, "message": item.message, "details": item.details}
                    )
                    error_occurred = True
                else:
                    log_entry["data"] = str(item)

                # 序列化并发送
                yield json.dumps(log_entry) + "\n"

                # 错误或结束信号后终止
                if error_occurred or log_entry["type"] == "end":
                    break
        finally:
            # 记录最终状态
            final_status = {
                "status": "failed" if error_occurred else "success",
                "timestamp": datetime.datetime.now().isoformat(),
            }
            yield json.dumps(final_status) + "\n"

    async def task_wrapper():
        try:
            # 成功执行后发送明确的结束标记
            await app_manager.redeploy_app(app_id, pullImage, endpointId, queue=queue)
            await queue.put({"type": "end"})
        except CustomException as e:
            # 标准化错误格式
            await queue.put(
                {
                    "type": "error",
                    "code": e.status_code,
                    "message": e.message,
                    "details": e.details,
                    "timestamp": datetime.datetime.now().isoformat(),  # 添加时间戳
                }
            )
        except Exception as e:
            # 处理未预期的异常类型
            await queue.put(
                {
                    "type": "error",
                    "code": 500,
                    "message": "Internal Server Error",
                    "details": f"{type(e).__name__}: {str(e)}",
                    "timestamp": datetime.datetime.now().isoformat(),
                }
            )
        finally:
            # 确保流结束
            await queue.put({"type": "end"})  # 冗余保障

    queue: asyncio.Queue[dict] = asyncio.Queue(maxsize=100)
    app_manager = AppManger()

    asyncio.create_task(task_wrapper())
    # asyncio.create_task(app_manager.redeploy_app(app_id, pullImage,endpointId,queue))
    return StreamingResponse(log_generator(queue), media_type="text/plain")


@router.delete(
    "/apps/{app_id}/uninstall",
    summary="Uninstall App",
    description="Uninstall an app on an endpoint",
    status_code=204,
    responses={
        204: {"description": "App uninstalled successfully"},
        400: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
def apps_uninstall(
    app_id: str = Path(..., description="App ID to uninstall"),
    endpointId: int = Query(None, description="Endpoint ID to uninstall app on,if not set, uninstall on the local endpoint"),
    purge_data: bool = Query(..., description="Whether to purge data when uninstalling the app"),
):
    AppManger().uninstall_app(app_id, purge_data, endpointId)


@router.delete(
    "/apps/{app_id}/remove",
    summary="Remove App",
    response_model_exclude_defaults=True,
    description="Remove an app on an endpoint where the app is empty(status is 'inactive')",
    status_code=204,
    responses={
        204: {"description": "App removed successfully"},
        400: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
def app_remove(
    app_id: str = Path(..., description="App ID to remove"),
    endpointId: int = Query(None, description="Endpoint ID to remove app on. If not set, remove on the local endpoint"),
):
    AppManger().remove_app(app_id, endpointId)


@router.delete(
    "/apps/{app_id}/error/remove",
    summary="Remove Error App",
    response_model_exclude_defaults=True,
    description="Remove an app on an endpoint where the app is error(status is 'error')",
    status_code=204,
    responses={
        204: {"description": "App removed successfully"},
        400: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
def app_remove_error(
    app_id: str = Path(..., description="The error app ID to remove"),
):
    AppManger().remove_error_app(app_id)


@router.post(
    "/apps/debug/inject-error",
    summary="[DEBUG] Inject a fake error app",
    description="Injects a fake app entry into the error state for UI testing. Never call in production.",
    status_code=201,
)
def debug_inject_error(
    app_id: str = Query("debug_app", description="Fake app_id"),
    app_name: str = Query("Debug Error App", description="Fake app name"),
    error_msg: str = Query(
        "This is a simulated installation error.\nLine 2 of error.\nFailed to deploy a stack: compose up operation failed.",
        description="Error message",
    ),
):
    import uuid

    from src.services.app_status import appInstallingError

    uid = str(uuid.uuid4())
    appInstallingError[uid] = {
        "app_id": app_id,
        "app_name": app_name,
        "app_official": True,
        "status": 4,
        "tracking_id": uid,
        "error": error_msg,
        "logs": [
            {"title": "Prepare", "sub_logs": ["Clone repository", "Render template", "Validate config"]},
            {
                "title": "Deploy",
                "sub_logs": [
                    "Pulling image websoft9/moodle:latest",
                    "Creating network moodle_default",
                    error_msg.split("\n")[0],
                ],
            },
            {"title": "Post-install", "sub_logs": []},
        ],
    }
    return {"tracking_id": uid, "app_id": app_id}


@router.get(
    "/apps/{app_id}/custom-fields",
    summary="Get App Custom Fields",
    response_model=list[AppCustomFieldResponse],
    responses={
        200: {"model": list[AppCustomFieldResponse]},
        500: {"model": ErrorResponse},
    },
)
def get_custom_fields(
    app_id: str = Path(..., description="App ID to get custom fields for"),
):
    return get_app_custom_fields(app_id)


@router.put(
    "/apps/{app_id}/custom-fields",
    summary="Save App Custom Fields",
    response_model=list[AppCustomFieldResponse],
    responses={
        200: {"model": list[AppCustomFieldResponse]},
        400: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
def save_custom_fields(
    payload: AppCustomFieldsRequest = Body(...),
    app_id: str = Path(..., description="App ID to save custom fields for"),
):
    fields = [f.model_dump() for f in payload.fields]
    return save_app_custom_fields(app_id, fields)


class AppRepositoryFileWriteRequest(BaseModel):
    path: str = Field(..., min_length=1, max_length=512, description="Repository-relative file path")
    content: str = Field(default="", description="UTF-8 text content")
    sha: Optional[str] = Field(default=None, description="Current blob SHA of the file")


def _resolve_deployed_commit_sha(app_id: str, endpoint_id: Optional[int] = None) -> str:
    try:
        pm = PortainerManager()
        resolved_endpoint = endpoint_id or pm.get_local_endpoint_id()
        stack = pm.get_stack_by_name(app_id, resolved_endpoint) or {}
        git_cfg = stack.get("GitConfig") if isinstance(stack, dict) else None
        if isinstance(git_cfg, dict):
            return str(git_cfg.get("ConfigHash") or "")
    except Exception:
        pass
    return ""


@router.get(
    "/apps/{app_id}/repository/files",
    summary="List App Repository Files",
    responses={
        200: {"model": dict},
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
def list_app_repository_files(
    response: Response,
    app_id: str = Path(..., description="App ID whose repository files should be listed"),
    path: str = Query("", max_length=512, description="Optional directory path inside repository"),
    endpointId: Optional[int] = Query(None, description="Endpoint ID"),
    session_token: Optional[str] = Depends(get_product_session_token),
):
    ProductAuthService()._require_authenticated_operator(session_token)
    response.headers["Cache-Control"] = "no-store"
    repo_tree = GiteaManager().list_repo_files(app_id, dir_path=path)
    head_sha = str(repo_tree.get("head_sha") or "")
    deployed_sha = _resolve_deployed_commit_sha(app_id, endpointId)
    return {
        "app_id": app_id,
        "current_dir": repo_tree.get("current_dir") or "",
        "head_sha": head_sha,
        "deployed_sha": deployed_sha,
        "pending_redeploy": bool(head_sha and deployed_sha and head_sha != deployed_sha),
        "files": repo_tree.get("files") or [],
        "all_entries": repo_tree.get("all_entries") or repo_tree.get("files") or [],
    }


@router.get(
    "/apps/{app_id}/repository/file",
    summary="Read App Repository File",
    responses={
        200: {"model": dict},
        400: {"model": ErrorResponse},
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
def read_app_repository_file(
    response: Response,
    app_id: str = Path(..., description="App ID"),
    path: str = Query(..., min_length=1, max_length=512, description="Repository-relative file path"),
    session_token: Optional[str] = Depends(get_product_session_token),
):
    ProductAuthService()._require_authenticated_operator(session_token)
    response.headers["Cache-Control"] = "no-store"
    return GiteaManager().read_repo_text_file(app_id, path)


@router.put(
    "/apps/{app_id}/repository/file",
    summary="Update App Repository File",
    responses={
        200: {"model": dict},
        400: {"model": ErrorResponse},
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
def update_app_repository_file(
    response: Response,
    payload: AppRepositoryFileWriteRequest = Body(...),
    app_id: str = Path(..., description="App ID"),
    endpointId: Optional[int] = Query(None, description="Endpoint ID"),
    session_token: Optional[str] = Depends(get_product_session_token),
):
    ProductAuthService()._require_authenticated_operator(session_token)
    response.headers["Cache-Control"] = "no-store"
    saved = GiteaManager().write_repo_text_file(app_id, payload.path, payload.content, payload.sha)
    head_sha = str(saved.get("head_sha") or "")
    deployed_sha = _resolve_deployed_commit_sha(app_id, endpointId)
    return {
        **saved,
        "deployed_sha": deployed_sha,
        "pending_redeploy": bool(head_sha and deployed_sha and head_sha != deployed_sha),
    }
