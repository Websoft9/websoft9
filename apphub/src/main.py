import logging
import os
import threading
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import JSONResponse
from starlette.requests import HTTPConnection

from src.api.v1.routers import ai as api_ai
from src.api.v1.routers import app as api_app
from src.api.v1.routers import appstore_sync as api_appstore_sync
from src.api.v1.routers import auth as api_auth
from src.api.v1.routers import backup as api_backup
from src.api.v1.routers import compose_app as api_compose_app
from src.api.v1.routers import domains as api_domains
from src.api.v1.routers import host_access as api_host_access
from src.api.v1.routers import integrations as api_integrations
from src.api.v1.routers import logs as api_logs
from src.api.v1.routers import myapp_volume_browse as api_myapp_volume_browse
from src.api.v1.routers import overview as api_overview
from src.api.v1.routers import ports as api_ports
from src.api.v1.routers import proxy as api_proxy
from src.api.v1.routers import scheduled_tasks as api_scheduled_tasks
from src.api.v1.routers import services as api_services
from src.api.v1.routers import settings as api_settings
from src.api.v1.routers import setup_wizard as api_setup_wizard
from src.core.api_key_auth import should_skip_api_key_auth
from src.core.config import ConfigManager
from src.core.exception import CustomException
from src.core.logger import clear_logging_context, logger, set_request_id
from src.core.request_auth import has_valid_internal_gateway_auth, require_operator_session
from src.schemas.errorResponse import ErrorResponse
from src.services.ai_mcp import ensure_ai_mcp_token
from src.services.apps_stream_cache import apps_stream_cache
from src.services.platform_readiness import PlatformReadinessService
from src.services.product_runtime_state import read_release_channel
from src.services.release_checker import ReleaseVersionChecker
from src.services.scheduled_tasks import ScheduledTaskService
from src.services.upgrade_manager import maybe_start_auto_download

uvicorn_logger = logging.getLogger("uvicorn")
uvicorn_logger.setLevel(logging.INFO)

API_KEY_NAME = "x-api-key"
INTERNAL_GATEWAY_TRUST_KEY_FILE = os.getenv(
    "WEBSOFT9_INTERNAL_GATEWAY_TRUST_KEY_FILE", "/data/config/internal-gateway-auth/trust_key"
)


async def verify_key(connection: HTTPConnection):
    # logger.access("request.url.path: "+request.url.path)
    """
    Verify API Key
    """
    if should_skip_api_key_auth(connection.url.path):
        return None

    api_key_header = connection.headers.get(API_KEY_NAME)

    internal_gateway_secret = None
    if os.path.exists(INTERNAL_GATEWAY_TRUST_KEY_FILE):
        with open(INTERNAL_GATEWAY_TRUST_KEY_FILE, "r", encoding="utf-8") as handle:
            internal_gateway_secret = handle.read().strip() or None

    if has_valid_internal_gateway_auth(connection.headers, internal_gateway_secret):
        return None

    # validate api key is provided
    if api_key_header is None:
        raise CustomException(status_code=400, message="Invalid Request", details="No API Key provided")

    try:
        API_KEY = ConfigManager().get_value("api_key", "key")
    except Exception:
        API_KEY = None

    # validate api key is set
    if API_KEY is None:
        raise CustomException(status_code=500, message="Invalid API Key", details="API Key is not set")
    # validate api key is correct
    if api_key_header != API_KEY:
        logger.error(f"Invalid API Key: {api_key_header}")
        raise CustomException(status_code=400, message="Invalid Request", details="Invalid API Key")
    return api_key_header


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    # host-access.sqlite is lazily created on first use; initialize it eagerly
    # so a fresh cloud boot can reach the fully-ready state.
    api_host_access._get_host_access_service()._ensure_storage()
    try:
        ensure_ai_mcp_token()
    except OSError:
        logger.warning("Unable to initialize the AI MCP token file")
    # The container filesystem is rebuilt from the image on every upgrade, so the cron entries for
    # container scheduled tasks — the platform's own maintenance jobs included — have to be
    # restored here; this also seeds the platform tasks when they are missing.
    threading.Thread(target=_reconcile_scheduled_tasks, daemon=True).start()
    # Warm the release-version cache in the background: a fresh deployment would otherwise
    # show no upgrade hint until the daily check runs. Runs off the request path on purpose.
    threading.Thread(target=_refresh_latest_release_version, daemon=True).start()
    yield


app = FastAPI(
    title="AppHub API",
    description="This documentation describes the AppHub API.",
    version="0.0.1",
    docs_url=None,
    root_path="/api",
    servers=[{"url": "/api"}],
    dependencies=[Depends(verify_key)],
    lifespan=_lifespan,
)


@app.middleware("http")
async def request_logging_context(request: Request, call_next):
    request_id = request.headers.get("x-request-id") or str(uuid4())
    set_request_id(request_id)
    try:
        response = await call_next(request)
        if request.method in {'POST', 'PUT', 'PATCH', 'DELETE'} and response.status_code < 400:
            route = getattr(request.scope.get('route'), 'path', '')
            if route.startswith(('/apps/{app_id}/', '/compose-apps/{app_id}', '/backup/restore/', '/proxys/')) and not (
                '/access/credentials/' in route or route.endswith('/custom-fields') or '/images/' in route
            ):
                apps_stream_cache.invalidate(request.path_params.get('app_id'))
        response.headers.setdefault("x-request-id", request_id)
        return response
    finally:
        clear_logging_context()


def _reconcile_scheduled_tasks() -> None:
    try:
        service = ScheduledTaskService()
        service.reconcile_local_schedule()
        service.dispatch_prewarm()
    except Exception as exc:  # pragma: no cover - startup must never fail because of this
        logger.warning("Scheduled task reconciliation failed: %s", exc)


def _refresh_latest_release_version() -> None:
    try:
        version = ReleaseVersionChecker().ensure_latest_version(channel=read_release_channel())
        # A release published while the platform was offline is staged right away.
        maybe_start_auto_download(latest_version=version)
    except Exception as exc:  # pragma: no cover - startup must never fail because of this
        logger.warning("Initial release version check failed: %s", exc)


@app.get("/healthz", include_in_schema=False)
async def healthz():
    return {"status": "ok"}


@app.get("/healthz/ready", include_in_schema=False)
async def healthz_ready():
    ready, pending = PlatformReadinessService().check()
    return JSONResponse(
        status_code=200 if ready else 503,
        content={"ready": ready, "pending": pending},
    )


@app.get("/healthz/setup-ready", include_in_schema=False)
async def healthz_setup_ready():
    ready, pending = PlatformReadinessService().check_setup()
    return JSONResponse(
        status_code=200 if ready else 503,
        content={"ready": ready, "pending": pending},
    )


@app.get("/docs", include_in_schema=False)
async def custom_swagger_ui_html():
    return get_swagger_ui_html(
        openapi_url="/api/openapi.json",
        title="AppHub API",
    )


# remove 422 responses
def remove_422_responses():
    original_openapi = app.openapi

    def custom_openapi():
        if app.openapi_schema:
            return app.openapi_schema

        openapi_schema = original_openapi()
        for _path, path_item in openapi_schema["paths"].items():
            for _method, operation in path_item.items():
                operation["responses"].pop("422", None)
        app.openapi_schema = openapi_schema
        return app.openapi_schema

    app.openapi = custom_openapi  # type: ignore[method-assign]


# custom error handler
@app.exception_handler(CustomException)
async def custom_exception_handler(request, exc: CustomException):
    return JSONResponse(
        status_code=exc.status_code,
        content=ErrorResponse(message=exc.message, details=exc.details, code=getattr(exc, "code", None)).model_dump(),
    )


# 422 error handler:set 422 response to 400
@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    # errors = {err['loc'][1]: err['msg'] for err in exc.errors()}
    errors = ", ".join(f"{err['loc'][1]}: {err['msg']}" for err in exc.errors())
    return JSONResponse(
        status_code=400,
        content=ErrorResponse(message="Request Validation Error", details=errors).model_dump(),
    )


operator_session = [Depends(require_operator_session)]
app.include_router(api_app.router, tags=["apps"], dependencies=operator_session)
app.include_router(api_auth.router, tags=["auth"])
app.include_router(api_host_access.router, tags=["host-access"])
app.include_router(api_myapp_volume_browse.router, tags=["myapp-volume-browse"])
app.include_router(api_integrations.router, tags=["integrations"], dependencies=operator_session)
app.include_router(api_logs.router, tags=["logs"])
app.include_router(api_overview.router, tags=["overview"])
app.include_router(api_services.router, tags=["services"])
app.include_router(api_proxy.router, tags=["proxys"], dependencies=operator_session)
app.include_router(api_backup.router, tags=["backup"])
app.include_router(api_settings.router, tags=["settings"], dependencies=operator_session)
app.include_router(api_settings.internal_router, tags=["settings-internal"])
app.include_router(api_ai.router, tags=["ai"], dependencies=operator_session)
app.include_router(api_ai.internal_router, tags=["ai-internal"])
app.include_router(api_compose_app.router, tags=["compose-apps"])
app.include_router(api_appstore_sync.router, tags=["appstore-sync"], dependencies=operator_session)
app.include_router(api_setup_wizard.router, tags=["setup-wizard"])
app.include_router(api_scheduled_tasks.router, tags=["scheduled-tasks"])
app.include_router(api_ports.router, tags=["ports"])
app.include_router(api_domains.router, tags=["domains"])

remove_422_responses()
