from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Callable, Optional

from src.core.exception import CustomException

if TYPE_CHECKING:
    from src.services.ai_context import AiContextBuilder

AI_TOOL_RISK_READ_ONLY = "R0"
AI_TOOL_SERVER_NAME = "websoft9"
PLATFORM_SERVICE_KEYS = {
    "platform-gateway",
    "apphub-api",
    "gitea",
    "portainer",
    "nginx-proxy-manager",
}
PLATFORM_LOG_SOURCES = {"runtime", "service"}
PLATFORM_LOG_LEVELS = {"info", "warning", "error"}
PLATFORM_LOG_TIME_RANGES = {"15m", "1h", "6h", "24h", "7d"}


def _tool_error(code: str, status_code: int, message: str) -> CustomException:
    return CustomException(status_code=status_code, message=message, details=code, code=code)


def _empty_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {},
        "additionalProperties": False,
    }


@dataclass(frozen=True)
class AiToolDefinition:
    name: str
    description: str
    input_schema: dict[str, Any]
    risk_level: str = AI_TOOL_RISK_READ_ONLY
    read_only: bool = True
    handler_name: str = ""

    def as_mcp_tool(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_schema,
            "annotations": {
                "readOnlyHint": self.read_only,
                "destructiveHint": False,
                "idempotentHint": True,
                "openWorldHint": False,
            },
            "_meta": {
                "websoft9/riskLevel": self.risk_level,
            },
        }


_TOOL_DEFINITIONS: tuple[AiToolDefinition, ...] = (
    AiToolDefinition(
        name="platform.overview",
        description=(
            "Read the current Websoft9 platform overview: product version and edition, "
            "installed app counts, service health, runtime resource usage, and alerts."
        ),
        input_schema=_empty_schema(),
        handler_name="platform_overview",
    ),
    AiToolDefinition(
        name="platform.services",
        description=(
            "List bundled Websoft9 core services with sanitized runtime state, health state, "
            "and health indicators. Use platform.logs to inspect recent service logs."
        ),
        input_schema=_empty_schema(),
        handler_name="platform_services",
    ),
    AiToolDefinition(
        name="platform.logs",
        description=(
            "Read recent sanitized Websoft9 platform logs. Use source runtime for platform "
            "runtime-console logs, or source service with service_key for a bundled core service. "
            "Narrow results with level, keyword and time_range, and keep limit small. Log text "
            "may be long; summarize relevant errors instead of dumping raw log lines."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "source": {
                    "type": "string",
                    "enum": ["runtime", "service"],
                    "description": "Log source: runtime console logs or one bundled core service.",
                },
                "service_key": {
                    "type": "string",
                    "enum": [
                        "platform-gateway",
                        "apphub-api",
                        "gitea",
                        "portainer",
                        "nginx-proxy-manager",
                    ],
                    "description": "Bundled service key; required when source is service.",
                },
                "level": {
                    "type": "string",
                    "enum": ["info", "warning", "error"],
                    "description": "Optional severity filter.",
                },
                "keyword": {
                    "type": "string",
                    "description": "Optional case-insensitive keyword filter.",
                    "maxLength": 100,
                },
                "time_range": {
                    "type": "string",
                    "enum": ["15m", "1h", "6h", "24h", "7d"],
                    "description": "Lookback window, defaults to 1h.",
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum log entries, defaults to 50.",
                    "minimum": 1,
                    "maximum": 100,
                },
            },
            "additionalProperties": False,
        },
        handler_name="platform_logs",
    ),
    AiToolDefinition(
        name="apps.list",
        description=(
            "List installed Websoft9 applications with sanitized status, app_id, endpoint_id, "
            "app name, distribution, version, proxy state, and phase."
        ),
        input_schema=_empty_schema(),
        handler_name="list_apps",
    ),
    AiToolDefinition(
        name="apps.get",
        description=(
            "Get one installed Websoft9 application by app_id. Pass endpoint_id when the same "
            "app_id is installed on multiple endpoints."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "app_id": {
                    "type": "string",
                    "description": "Installed application ID returned by apps.list.",
                },
                "endpoint_id": {
                    "type": "integer",
                    "description": "Optional endpoint ID for disambiguating the application.",
                    "minimum": 1,
                },
            },
            "required": ["app_id"],
            "additionalProperties": False,
        },
        handler_name="get_app",
    ),
    AiToolDefinition(
        name="apps.diagnose",
        description=(
            "Diagnose one installed Websoft9 application: returns sanitized app state, container "
            "evidence, findings, and suggested next steps. Pass endpoint_id when needed."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "app_id": {
                    "type": "string",
                    "description": "Installed application ID returned by apps.list.",
                },
                "endpoint_id": {
                    "type": "integer",
                    "description": "Optional endpoint ID for disambiguating the application.",
                    "minimum": 1,
                },
                "locale": {
                    "type": "string",
                    "enum": ["en", "zh"],
                    "description": "Language for diagnostic metadata, defaults to en.",
                },
            },
            "required": ["app_id"],
            "additionalProperties": False,
        },
        handler_name="diagnose_app",
    ),
    AiToolDefinition(
        name="app_access.get",
        description=(
            "Inspect external access for one installed Websoft9 application: access URLs, "
            "domain bindings, and service ports. Pass endpoint_id when needed. Never returns "
            "credentials or passwords."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "app_id": {
                    "type": "string",
                    "description": "Installed application ID returned by apps.list.",
                },
                "endpoint_id": {
                    "type": "integer",
                    "description": "Optional endpoint ID for disambiguating the application.",
                    "minimum": 1,
                },
            },
            "required": ["app_id"],
            "additionalProperties": False,
        },
        handler_name="get_app_access",
    ),
    AiToolDefinition(
        name="appstore.search",
        description=(
            "Search available Websoft9 App Store templates by keyword. Returns sanitized "
            "template keys, summaries, editions and versions for recommendations and "
            "comparisons. Pass locale zh or en to choose the catalog language."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Optional search keyword. Empty lists available templates.",
                    "maxLength": 120,
                },
                "locale": {
                    "type": "string",
                    "enum": ["en", "zh"],
                    "description": "Catalog language, defaults to en.",
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum matches to return, defaults to 10.",
                    "minimum": 1,
                    "maximum": 50,
                },
            },
            "additionalProperties": False,
        },
        handler_name="search_appstore",
    ),
    AiToolDefinition(
        name="databases.list",
        description=(
            "List database components declared by an installed Websoft9 application: engine, "
            "mode, service, internal host and port, database names and admin tools. Never returns "
            "account names, passwords or credentials."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "app_id": {
                    "type": "string",
                    "description": "Installed application ID returned by apps.list.",
                },
                "endpoint_id": {
                    "type": "integer",
                    "description": "Optional endpoint ID for disambiguating the application.",
                    "minimum": 1,
                },
            },
            "required": ["app_id"],
            "additionalProperties": False,
        },
        handler_name="list_databases",
    ),
    AiToolDefinition(
        name="backups.list",
        description=(
            "List backup snapshots from the platform backup repository, optionally filtered by "
            "installed app_id. Returns snapshot time, short ID, tags and safe summary counts; never "
            "returns credentials, raw paths or host details."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "app_id": {
                    "type": "string",
                    "description": "Optional installed application ID used to filter snapshots.",
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum snapshots to return, defaults to 20.",
                    "minimum": 1,
                    "maximum": 50,
                },
            },
            "additionalProperties": False,
        },
        handler_name="list_backups",
    ),
    AiToolDefinition(
        name="scheduled_tasks.list",
        description=(
            "List scheduled tasks visible to the current user, plus platform system tasks. "
            "Returns sanitized names, schedules, enabled state and last/next run status; never "
            "returns raw commands, scripts or host paths."
        ),
        input_schema=_empty_schema(),
        handler_name="list_scheduled_tasks",
    ),
    AiToolDefinition(
        name="files.volumes",
        description=(
            "List persistent volumes attached to an installed Websoft9 application. Returns safe "
            "volume names, drivers, scopes and creation times; never returns host mount paths, "
            "labels or credentials."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "app_id": {
                    "type": "string",
                    "description": "Installed application ID returned by apps.list.",
                },
                "endpoint_id": {
                    "type": "integer",
                    "description": "Optional endpoint ID for disambiguating the application.",
                    "minimum": 1,
                },
            },
            "required": ["app_id"],
            "additionalProperties": False,
        },
        handler_name="list_volumes",
    ),
    AiToolDefinition(
        name="settings.summary",
        description=(
            "Read a masked summary of Websoft9 platform settings. Sensitive or secret settings are "
            "omitted; values are sanitized and never include credentials."
        ),
        input_schema=_empty_schema(),
        handler_name="get_settings_summary",
    ),
    AiToolDefinition(
        name="upgrade.status",
        description=(
            "Read the current Websoft9 platform version, channel, upgrade state and last failure "
            "summary. Never returns log paths or internal run identifiers."
        ),
        input_schema=_empty_schema(),
        handler_name="get_upgrade_status",
    ),
    AiToolDefinition(
        name="apps.start",
        description=(
            "Start a stopped installed Websoft9 application. The OpenCode permission layer "
            "asks the user for approval according to the conversation permission mode before "
            "this tool is called; once called, the application is started immediately."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "app_id": {
                    "type": "string",
                    "description": "Installed application ID returned by apps.list.",
                },
                "endpoint_id": {
                    "type": "integer",
                    "description": "Optional endpoint ID for disambiguating the application.",
                    "minimum": 1,
                },
            },
            "required": ["app_id"],
            "additionalProperties": False,
        },
        risk_level="R1",
        read_only=False,
        handler_name="start_app",
    ),
    AiToolDefinition(
        name="apps.restart",
        description=(
            "Restart a running installed Websoft9 application. The OpenCode permission layer "
            "asks the user for approval according to the conversation permission mode before "
            "this tool is called; once called, the application is restarted immediately."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "app_id": {
                    "type": "string",
                    "description": "Installed application ID returned by apps.list.",
                },
                "endpoint_id": {
                    "type": "integer",
                    "description": "Optional endpoint ID for disambiguating the application.",
                    "minimum": 1,
                },
            },
            "required": ["app_id"],
            "additionalProperties": False,
        },
        risk_level="R2",
        read_only=False,
        handler_name="restart_app",
    ),
    AiToolDefinition(
        name="apps.stop",
        description=(
            "Stop a running installed Websoft9 application. The OpenCode permission layer "
            "asks the user for approval according to the conversation permission mode before "
            "this tool is called; once called, the application is stopped immediately."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "app_id": {
                    "type": "string",
                    "description": "Installed application ID returned by apps.list.",
                },
                "endpoint_id": {
                    "type": "integer",
                    "description": "Optional endpoint ID for disambiguating the application.",
                    "minimum": 1,
                },
            },
            "required": ["app_id"],
            "additionalProperties": False,
        },
        risk_level="R2",
        read_only=False,
        handler_name="stop_app",
    ),
    AiToolDefinition(
        name="apps.install",
        description=(
            "Install an application from the Websoft9 App Store. Use appstore.search first to "
            "get app_name, distribution and version. Only call after the user explicitly chooses "
            "the app from recommended candidates and confirms the template, edition, version and "
            "app_id; never recommend and install in the same turn. Installation runs asynchronously "
            "and returns an accepted installation result; never claim it finished until the app "
            "state shows installed. OpenCode permission approval is required."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "app_name": {"type": "string", "description": "App Store template key."},
                "dist": {"type": "string", "description": "Edition distribution from appstore.search."},
                "version": {"type": "string", "description": "Edition version from appstore.search."},
                "app_id": {
                    "type": "string",
                    "description": "New installed app ID: 2-20 lowercase letters/digits, starting with a letter.",
                },
                "endpoint_id": {"type": "integer", "minimum": 1, "description": "Optional endpoint ID."},
                "proxy_enabled": {
                    "type": "boolean",
                    "description": "Whether to expose the app through the domain proxy; defaults to false.",
                },
                "domain_names": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Domain names when proxy_enabled is true.",
                },
                "settings": {"type": "object", "description": "Optional installation setting overrides."},
                "profile": {"type": "string", "description": "Optional local installation profile."},
            },
            "required": ["app_name", "dist", "version", "app_id"],
            "additionalProperties": False,
        },
        risk_level="R2",
        read_only=False,
        handler_name="install_app",
    ),
    AiToolDefinition(
        name="apps.cancel_install",
        description=(
            "Request cancellation of an in-progress application installation. OpenCode permission "
            "approval is required."
        ),
        input_schema={
            "type": "object",
            "properties": {"app_id": {"type": "string", "description": "Installed app ID."}},
            "required": ["app_id"],
            "additionalProperties": False,
        },
        risk_level="R2",
        read_only=False,
        handler_name="cancel_install",
    ),
    AiToolDefinition(
        name="apps.redeploy",
        description=(
            "Rebuild/redeploy an installed Websoft9 application. Optionally pull the latest image "
            "first (defaults to false). OpenCode permission approval is required."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "app_id": {"type": "string", "description": "Installed app ID."},
                "endpoint_id": {"type": "integer", "minimum": 1, "description": "Optional endpoint ID."},
                "pull_image": {"type": "boolean", "description": "Whether to pull the image first; defaults to false."},
            },
            "required": ["app_id"],
            "additionalProperties": False,
        },
        risk_level="R2",
        read_only=False,
        handler_name="redeploy_app",
    ),
    AiToolDefinition(
        name="apps.uninstall",
        description=(
            "Uninstall an installed Websoft9 application. By default data is kept and the app "
            "becomes inactive; set purge_data true to permanently remove volumes and data. "
            "This is a high-risk R3 operation and is never auto-approved."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "app_id": {"type": "string", "description": "Installed app ID."},
                "endpoint_id": {"type": "integer", "minimum": 1, "description": "Optional endpoint ID."},
                "purge_data": {"type": "boolean", "description": "Permanently remove data; defaults to false."},
            },
            "required": ["app_id"],
            "additionalProperties": False,
        },
        risk_level="R3",
        read_only=False,
        handler_name="uninstall_app",
    ),
    AiToolDefinition(
        name="app_access.domains_update",
        description=(
            "Create or update domain bindings for an installed application. Pass service and "
            "container_port together when targeting a specific service port. OpenCode permission "
            "approval is required."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "app_id": {"type": "string", "description": "Installed app ID."},
                "endpoint_id": {"type": "integer", "minimum": 1, "description": "Optional endpoint ID."},
                "domain_names": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "maxItems": 20,
                },
                "certificate_id": {"type": ["integer", "null"], "minimum": 1},
                "ssl_forced": {"type": "boolean", "description": "Whether to force HTTPS; defaults to false."},
                "proxy_id": {"type": ["integer", "null"], "minimum": 1},
                "service": {"type": "string", "description": "Optional declared service name."},
                "container_port": {"type": ["integer", "null"], "minimum": 1, "maximum": 65535},
            },
            "required": ["app_id", "domain_names"],
            "additionalProperties": False,
        },
        risk_level="R2",
        read_only=False,
        handler_name="domains_update",
    ),
    AiToolDefinition(
        name="app_access.root_url_update",
        description=(
            "Set the primary Root URL domain for an installed application. Pass service and "
            "container_port together when targeting a specific service port. OpenCode permission "
            "approval is required."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "app_id": {"type": "string", "description": "Installed app ID."},
                "endpoint_id": {"type": "integer", "minimum": 1, "description": "Optional endpoint ID."},
                "domain_name": {"type": "string", "description": "Domain to use as the Root URL."},
                "service": {"type": "string", "description": "Optional declared service name."},
                "container_port": {"type": ["integer", "null"], "minimum": 1, "maximum": 65535},
            },
            "required": ["app_id", "domain_name"],
            "additionalProperties": False,
        },
        risk_level="R2",
        read_only=False,
        handler_name="root_url_update",
    ),
    AiToolDefinition(
        name="app_access.ports_update",
        description=(
            "Open, close or change published host ports for installed application service groups. "
            "Set mapped_port to an integer to publish/change a port, or null to close it. OpenCode "
            "permission approval is required."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "app_id": {"type": "string", "description": "Installed app ID."},
                "endpoint_id": {"type": "integer", "minimum": 1, "description": "Optional endpoint ID."},
                "groups": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 64,
                    "items": {
                        "type": "object",
                        "properties": {
                            "service": {"type": "string"},
                            "container_port": {"type": "integer", "minimum": 1, "maximum": 65535},
                            "protocol": {"type": "string", "enum": ["tcp", "udp"]},
                            "mapped_port": {"type": ["integer", "null"], "minimum": 1, "maximum": 65535},
                        },
                        "required": ["service", "container_port", "mapped_port"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["app_id", "groups"],
            "additionalProperties": False,
        },
        risk_level="R2",
        read_only=False,
        handler_name="ports_update",
    ),
    AiToolDefinition(
        name="app_access.certs_add",
        description=(
            "Request a Let's Encrypt certificate for an installed application's domains. Custom "
            "private-key upload is intentionally not exposed. OpenCode permission approval is "
            "required."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "app_id": {"type": "string", "description": "Installed app ID."},
                "endpoint_id": {"type": "integer", "minimum": 1, "description": "Optional endpoint ID."},
                "email": {"type": "string", "description": "Let's Encrypt account email."},
                "domain_names": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "maxItems": 20,
                },
                "proxy_id": {"type": ["integer", "null"], "minimum": 1},
            },
            "required": ["app_id", "email", "domain_names"],
            "additionalProperties": False,
        },
        risk_level="R2",
        read_only=False,
        handler_name="certs_add",
    ),
)

_TOOL_DEFINITIONS_BY_NAME = {tool.name: tool for tool in _TOOL_DEFINITIONS}


def list_ai_tool_definitions() -> list[dict[str, Any]]:
    return [tool.as_mcp_tool() for tool in _TOOL_DEFINITIONS]


def list_ai_tool_metadata() -> list[dict[str, Any]]:
    return [
        {
            "name": tool.name,
            "description": tool.description,
            "input_schema": tool.input_schema,
            "risk_level": tool.risk_level,
            "read_only": tool.read_only,
        }
        for tool in _TOOL_DEFINITIONS
    ]


class AiToolRegistry:
    """Platform-owned tool registry for the Ask AI MCP provider."""

    def __init__(
        self,
        *,
        context_builder: Optional["AiContextBuilder"] = None,
        start_app_executor: Optional[Callable[[str, int], None]] = None,
        restart_app_executor: Optional[Callable[[str, int], None]] = None,
        stop_app_executor: Optional[Callable[[str, int], None]] = None,
    ):
        if context_builder is None:
            from src.services.ai_context import AiContextBuilder as _AiContextBuilder

            context_builder = _AiContextBuilder()
        self.context_builder = context_builder
        self._start_app_executor = start_app_executor
        self._restart_app_executor = restart_app_executor
        self._stop_app_executor = stop_app_executor
        self._read_handlers: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
            "platform_overview": self._platform_overview,
            "platform_services": self._platform_services,
            "platform_logs": self._platform_logs,
            "list_apps": self._list_apps,
            "get_app": self._get_app,
            "diagnose_app": self._diagnose_app,
            "get_app_access": self._get_app_access,
            "search_appstore": self._search_appstore,
            "list_databases": self._list_databases,
            "list_backups": self._list_backups,
            "list_volumes": self._list_volumes,
            "get_settings_summary": self._get_settings_summary,
            "get_upgrade_status": self._get_upgrade_status,
        }
        self._write_handlers: dict[str, Callable[[dict[str, Any], str, str], dict[str, Any]]] = {
            "start_app": self._start_app,
            "restart_app": self._restart_app,
            "stop_app": self._stop_app,
            "install_app": self._install_app,
            "cancel_install": self._cancel_install,
            "redeploy_app": self._redeploy_app,
            "uninstall_app": self._uninstall_app,
            "domains_update": self._domains_update,
            "root_url_update": self._root_url_update,
            "ports_update": self._ports_update,
            "certs_add": self._certs_add,
        }

    @staticmethod
    def _validate_arguments(
        tool: AiToolDefinition,
        arguments: Optional[dict[str, Any]],
    ) -> dict[str, Any]:
        if arguments is None:
            normalized: dict[str, Any] = {}
        elif isinstance(arguments, dict):
            normalized = arguments
        else:
            raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
        allowed = set((tool.input_schema.get("properties") or {}).keys())
        unknown = sorted(key for key in normalized if key not in allowed)
        if unknown:
            raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
        required = [str(key) for key in tool.input_schema.get("required") or []]
        for key in required:
            value = normalized.get(key)
            if value is None or (isinstance(value, str) and not value.strip()):
                raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
        return normalized

    @staticmethod
    def _optional_endpoint_id(arguments: dict[str, Any]) -> Optional[int]:
        if "endpoint_id" not in arguments or arguments.get("endpoint_id") is None:
            return None
        raw = arguments.get("endpoint_id")
        if isinstance(raw, bool):
            raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
        try:
            endpoint_id = int(raw)
        except (TypeError, ValueError) as exc:
            raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments") from exc
        if endpoint_id < 1:
            raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
        return endpoint_id

    @staticmethod
    def _required_app_id(arguments: dict[str, Any]) -> str:
        raw = arguments.get("app_id")
        if not isinstance(raw, str) or not raw.strip():
            raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
        return raw.strip()

    def list_tools(self) -> list[dict[str, Any]]:
        return list_ai_tool_definitions()

    def get_tool(self, name: str) -> Optional[AiToolDefinition]:
        return _TOOL_DEFINITIONS_BY_NAME.get(str(name or ""))

    def execute(
        self,
        name: str,
        arguments: Optional[dict[str, Any]] = None,
        *,
        owner_id: Optional[str] = None,
        session_id: Optional[str] = None,
    ) -> dict[str, Any]:
        tool = self.get_tool(name)
        if tool is None:
            raise _tool_error("AI_TOOL_NOT_FOUND", 404, "Tool Not Found")
        normalized = self._validate_arguments(tool, arguments)
        if tool.read_only:
            if tool.handler_name == "list_scheduled_tasks":
                return self._list_scheduled_tasks(normalized, owner_id=owner_id)
            handler = self._read_handlers.get(tool.handler_name)
            if handler is None:
                raise _tool_error("AI_TOOL_NOT_FOUND", 404, "Tool Not Found")
            return handler(normalized)
        write_handler = self._write_handlers.get(tool.handler_name)
        if write_handler is None:
            raise _tool_error("AI_TOOL_NOT_FOUND", 404, "Tool Not Found")
        if not owner_id or not session_id:
            raise _tool_error("AI_TOOL_CONTEXT_REQUIRED", 400, "AI Session Context Is Required")
        return write_handler(normalized, str(owner_id), str(session_id))

    @staticmethod
    def _default_start_app(app_id: str, endpoint_id: int) -> None:
        from src.services.app_manager import AppManger

        AppManger().start_app(app_id, endpoint_id)

    @staticmethod
    def _default_stop_app(app_id: str, endpoint_id: int) -> None:
        from src.services.app_manager import AppManger

        AppManger().stop_app(app_id, endpoint_id)

    @staticmethod
    def _default_restart_app(app_id: str, endpoint_id: int) -> None:
        from src.services.app_manager import AppManger

        AppManger().restart_app(app_id, endpoint_id)

    def _execute_app_lifecycle(
        self,
        arguments: dict[str, Any],
        *,
        executor: Callable[[str, int], None],
        outcome: str,
    ) -> dict[str, Any]:
        app_id = self._required_app_id(arguments)
        resolved = self.context_builder.read_installed_app(
            app_id,
            endpoint_id=self._optional_endpoint_id(arguments),
        )
        app = resolved.get("app") if isinstance(resolved, dict) else None
        if not isinstance(app, dict):
            raise _tool_error("AI_INVALID_APP", 404, "Application Not Found")
        resolved_endpoint = app.get("endpoint_id")
        if not isinstance(resolved_endpoint, int):
            raise _tool_error("AI_INVALID_APP", 400, "Application Context Required")
        executor(app_id, resolved_endpoint)
        refreshed_app = app
        try:
            refreshed_payload = self.context_builder.read_installed_app(app_id, resolved_endpoint)
            refreshed_candidate = (
                refreshed_payload.get("app") if isinstance(refreshed_payload, dict) else None
            )
            if isinstance(refreshed_candidate, dict):
                refreshed_app = refreshed_candidate
        except CustomException:
            pass
        raw_status = refreshed_app.get("status")
        app_status = raw_status if isinstance(raw_status, dict) else (
            {"name": str(raw_status)} if raw_status else None
        )
        return {
            "app_id": app_id,
            "endpoint_id": resolved_endpoint,
            "status": outcome,
            "app_name": str(refreshed_app.get("app_name") or app.get("app_name") or app_id),
            "app_status": app_status,
        }

    def _start_app(self, arguments: dict[str, Any], owner_id: str, session_id: str) -> dict[str, Any]:
        del owner_id, session_id
        return self._execute_app_lifecycle(
            arguments,
            executor=self._start_app_executor or self._default_start_app,
            outcome="started",
        )

    def _restart_app(self, arguments: dict[str, Any], owner_id: str, session_id: str) -> dict[str, Any]:
        del owner_id, session_id
        return self._execute_app_lifecycle(
            arguments,
            executor=self._restart_app_executor or self._default_restart_app,
            outcome="restarted",
        )

    def _stop_app(self, arguments: dict[str, Any], owner_id: str, session_id: str) -> dict[str, Any]:
        del owner_id, session_id
        return self._execute_app_lifecycle(
            arguments,
            executor=self._stop_app_executor or self._default_stop_app,
            outcome="stopped",
        )

    @staticmethod
    def _require_bool(arguments: dict[str, Any], key: str, default: bool) -> bool:
        raw = arguments.get(key, default)
        if not isinstance(raw, bool):
            raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
        return raw

    @staticmethod
    def _optional_positive_int(arguments: dict[str, Any], key: str) -> Optional[int]:
        raw = arguments.get(key)
        if raw is None:
            return None
        if isinstance(raw, bool) or not isinstance(raw, int) or raw < 1:
            raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
        return raw

    @staticmethod
    def _domain_names(arguments: dict[str, Any], key: str = "domain_names") -> list[str]:
        raw = arguments.get(key)
        if not isinstance(raw, list) or not raw or len(raw) > 20:
            raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
        domains: list[str] = []
        for item in raw:
            if not isinstance(item, str) or not item.strip() or len(item.strip()) > 253:
                raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
            domains.append(item.strip())
        if len(set(domains)) != len(domains):
            raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
        return domains

    @staticmethod
    def _optional_service_port(arguments: dict[str, Any]) -> tuple[Optional[str], Optional[int]]:
        raw_service = arguments.get("service")
        raw_port = arguments.get("container_port")
        if raw_service is None and raw_port is None:
            return None, None
        if (
            not isinstance(raw_service, str)
            or not raw_service.strip()
            or len(raw_service.strip()) > 100
            or isinstance(raw_port, bool)
            or not isinstance(raw_port, int)
            or not 1 <= raw_port <= 65535
        ):
            raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
        return raw_service.strip(), raw_port

    def _resolve_target_app(self, arguments: dict[str, Any]) -> tuple[str, int, dict[str, Any]]:
        app_id = self._required_app_id(arguments)
        resolved = self.context_builder.read_installed_app(
            app_id,
            endpoint_id=self._optional_endpoint_id(arguments),
        )
        app = resolved.get("app") if isinstance(resolved, dict) else None
        if not isinstance(app, dict):
            raise _tool_error("AI_INVALID_APP", 404, "Application Not Found")
        endpoint_id = app.get("endpoint_id")
        if not isinstance(endpoint_id, int):
            raise _tool_error("AI_INVALID_APP", 400, "Application Context Required")
        return app_id, endpoint_id, app

    def _install_app(self, arguments: dict[str, Any], owner_id: str, session_id: str) -> dict[str, Any]:
        del owner_id, session_id
        from pydantic import ValidationError

        from src.core.exception import CustomException as PlatformException
        from src.schemas.appInstall import appInstall
        from src.services.app_install_service import accept_store_install

        app_name = arguments.get("app_name")
        dist = arguments.get("dist")
        version = arguments.get("version")
        app_id = arguments.get("app_id")
        for value in (app_name, dist, version, app_id):
            if not isinstance(value, str) or not value.strip():
                raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
        proxy_enabled = self._require_bool(arguments, "proxy_enabled", False)
        raw_domains = arguments.get("domain_names", [])
        if raw_domains is None:
            raw_domains = []
        if not isinstance(raw_domains, list) or len(raw_domains) > 20:
            raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
        domains: list[str] = []
        for item in raw_domains:
            if not isinstance(item, str) or not item.strip():
                raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
            domains.append(item.strip())
        settings = arguments.get("settings")
        if settings is not None and not isinstance(settings, dict):
            raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
        profile = arguments.get("profile")
        if profile is not None and (not isinstance(profile, str) or not profile.strip()):
            raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
        try:
            payload = appInstall(
                app_name=app_name.strip(),
                edition={"dist": dist.strip(), "version": version.strip()},
                app_id=app_id.strip(),
                proxy_enabled=proxy_enabled,
                domain_names=domains,
                settings=settings,
                profile=profile.strip() if isinstance(profile, str) else None,
            )
        except (ValidationError, PlatformException) as exc:
            raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments") from exc
        accepted = accept_store_install(payload, self._optional_endpoint_id(arguments))
        if hasattr(accepted, "model_dump"):
            response = accepted.model_dump()
        elif isinstance(accepted, dict):
            response = dict(accepted)
        else:
            response = {
                key: getattr(accepted, key, None)
                for key in ("app_id", "tracking_id", "message", "details")
            }
        return {
            "app_id": str(response.get("app_id") or payload.app_id),
            "tracking_id": str(response.get("tracking_id") or ""),
            "status": "installing",
            "message": str(response.get("message") or "Accepted"),
            "details": str(response.get("details") or ""),
        }

    def _cancel_install(self, arguments: dict[str, Any], owner_id: str, session_id: str) -> dict[str, Any]:
        del owner_id, session_id
        from src.services.app_status import request_install_cancel

        app_id = self._required_app_id(arguments)
        tracking_id = request_install_cancel(app_id)
        if not tracking_id:
            raise _tool_error("AI_INVALID_REQUEST", 409, "Installation Cannot Be Cancelled")
        return {"app_id": app_id, "status": "cancel_requested", "tracking_id": str(tracking_id)}

    def _redeploy_app(self, arguments: dict[str, Any], owner_id: str, session_id: str) -> dict[str, Any]:
        del owner_id, session_id
        from src.services.app_manager import AppManger

        app_id, endpoint_id, app = self._resolve_target_app(arguments)
        pull_image = self._require_bool(arguments, "pull_image", False)
        asyncio.run(AppManger().redeploy_app(app_id, pull_image, endpoint_id))
        refreshed_app = app
        try:
            refreshed_payload = self.context_builder.read_installed_app(app_id, endpoint_id)
            refreshed_candidate = (
                refreshed_payload.get("app") if isinstance(refreshed_payload, dict) else None
            )
            if isinstance(refreshed_candidate, dict):
                refreshed_app = refreshed_candidate
        except CustomException:
            pass
        raw_status = refreshed_app.get("status")
        app_status = raw_status if isinstance(raw_status, dict) else (
            {"name": str(raw_status)} if raw_status else None
        )
        return {
            "app_id": app_id,
            "endpoint_id": endpoint_id,
            "status": "redeployed",
            "pull_image": pull_image,
            "app_name": str(refreshed_app.get("app_name") or app.get("app_name") or app_id),
            "app_status": app_status,
        }

    def _uninstall_app(self, arguments: dict[str, Any], owner_id: str, session_id: str) -> dict[str, Any]:
        del owner_id, session_id
        from src.services.app_manager import AppManger

        app_id, endpoint_id, app = self._resolve_target_app(arguments)
        purge_data = self._require_bool(arguments, "purge_data", False)
        AppManger().uninstall_app(app_id, purge_data, endpoint_id)
        return {
            "app_id": app_id,
            "endpoint_id": endpoint_id,
            "status": "uninstalled",
            "purge_data": purge_data,
            "resulting_state": "removed" if purge_data else "inactive",
            "app_name": str(app.get("app_name") or app_id),
        }

    def _domains_update(self, arguments: dict[str, Any], owner_id: str, session_id: str) -> dict[str, Any]:
        del owner_id, session_id
        from src.services.app_access_manager import AppAccessManager

        app_id, endpoint_id, _ = self._resolve_target_app(arguments)
        domains = self._domain_names(arguments)
        service, container_port = self._optional_service_port(arguments)
        certificate_id = self._optional_positive_int(arguments, "certificate_id")
        proxy_id = self._optional_positive_int(arguments, "proxy_id")
        ssl_forced = self._require_bool(arguments, "ssl_forced", False)
        AppAccessManager().save_domain_binding(
            app_id,
            domains,
            certificate_id,
            ssl_forced,
            proxy_id=proxy_id,
            endpoint_id=endpoint_id,
            service=service,
            container_port=container_port,
        )
        return {
            "app_id": app_id,
            "domain_names": domains,
            "ssl_forced": ssl_forced,
            "certificate_id": certificate_id,
            "service": service,
            "container_port": container_port,
            "status": "updated",
        }

    def _root_url_update(self, arguments: dict[str, Any], owner_id: str, session_id: str) -> dict[str, Any]:
        del owner_id, session_id
        from src.services.app_access_manager import AppAccessManager

        app_id, endpoint_id, _ = self._resolve_target_app(arguments)
        raw_domain = arguments.get("domain_name")
        if not isinstance(raw_domain, str) or not raw_domain.strip() or len(raw_domain.strip()) > 253:
            raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
        domain_name = raw_domain.strip()
        service, container_port = self._optional_service_port(arguments)
        result = AppAccessManager().update_root_url(
            app_id,
            domain_name,
            endpoint_id,
            service=service,
            container_port=container_port,
        )
        result = result if isinstance(result, dict) else {}
        return {
            "app_id": app_id,
            "domain_name": domain_name,
            "root_url": str(result.get("root_url") or domain_name),
            "updated": bool(result.get("updated", True)),
            "service": service,
            "container_port": container_port,
            "status": "updated",
        }

    def _ports_update(self, arguments: dict[str, Any], owner_id: str, session_id: str) -> dict[str, Any]:
        del owner_id, session_id
        from src.services.app_access_manager import AppAccessManager

        app_id, endpoint_id, _ = self._resolve_target_app(arguments)
        raw_groups = arguments.get("groups")
        if not isinstance(raw_groups, list) or not 1 <= len(raw_groups) <= 64:
            raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
        changes: list[dict[str, Any]] = []
        for item in raw_groups:
            if (
                not isinstance(item, dict)
                or "mapped_port" not in item
                or set(item) - {"service", "container_port", "protocol", "mapped_port"}
            ):
                raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
            service = item.get("service")
            container_port = item.get("container_port")
            protocol = item.get("protocol", "tcp")
            mapped_port = item.get("mapped_port")
            if (
                not isinstance(service, str)
                or not service.strip()
                or len(service.strip()) > 100
                or isinstance(container_port, bool)
                or not isinstance(container_port, int)
                or not 1 <= container_port <= 65535
                or protocol not in {"tcp", "udp"}
                or (
                    mapped_port is not None
                    and (
                        isinstance(mapped_port, bool)
                        or not isinstance(mapped_port, int)
                        or not 1 <= mapped_port <= 65535
                    )
                )
            ):
                raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
            changes.append(
                {
                    "service": service.strip(),
                    "container_port": container_port,
                    "protocol": protocol,
                    "mapped_port": mapped_port,
                }
            )
        result = AppAccessManager().update_group_ports(app_id, changes, endpoint_id)
        result = result if isinstance(result, dict) else {}
        updated = result.get("updated") if isinstance(result.get("updated"), list) else []
        safe_updated = [
            {
                "service": str(entry.get("service") or ""),
                "container_port": entry.get("container_port"),
                "protocol": str(entry.get("protocol") or "tcp"),
                "mapped_port": entry.get("mapped_port"),
            }
            for entry in updated
            if isinstance(entry, dict)
        ]
        return {
            "app_id": app_id,
            "status": str(result.get("status") or "updated"),
            "updated": safe_updated,
            "redeployed": bool(result.get("redeployed", False)),
        }

    def _certs_add(self, arguments: dict[str, Any], owner_id: str, session_id: str) -> dict[str, Any]:
        del owner_id, session_id
        from src.services.app_access_manager import AppAccessManager

        app_id, endpoint_id, _ = self._resolve_target_app(arguments)
        raw_email = arguments.get("email")
        if (
            not isinstance(raw_email, str)
            or not raw_email.strip()
            or len(raw_email.strip()) > 254
            or "@" not in raw_email
            or any(char.isspace() for char in raw_email)
        ):
            raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
        domains = self._domain_names(arguments)
        proxy_id = self._optional_positive_int(arguments, "proxy_id")
        certificate = AppAccessManager().issue_letsencrypt_certificate(
            app_id,
            raw_email.strip(),
            domains,
            proxy_id,
            endpoint_id=endpoint_id,
        )
        certificate = certificate if isinstance(certificate, dict) else {}
        certificate_id = certificate.get("id")
        if not isinstance(certificate_id, int) or isinstance(certificate_id, bool):
            certificate_id = None
        return {
            "app_id": app_id,
            "domain_names": domains,
            "certificate_id": certificate_id,
            "provider": "letsencrypt",
            "status": "issued",
            "fallback": bool(certificate.get("fallback", False)),
        }

    def _platform_overview(self, arguments: dict[str, Any]) -> dict[str, Any]:
        del arguments
        return self.context_builder.read_platform_overview()

    def _platform_services(self, arguments: dict[str, Any]) -> dict[str, Any]:
        del arguments
        return self.context_builder.read_platform_services()

    def _platform_logs(self, arguments: dict[str, Any]) -> dict[str, Any]:
        source = arguments.get("source", "runtime")
        if not isinstance(source, str) or source not in PLATFORM_LOG_SOURCES:
            raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")

        raw_service_key = arguments.get("service_key")
        service_key: Optional[str] = None
        if raw_service_key is not None:
            if not isinstance(raw_service_key, str) or raw_service_key not in PLATFORM_SERVICE_KEYS:
                raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
            service_key = raw_service_key
        if source == "service" and not service_key:
            raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
        if source == "runtime" and service_key is not None:
            raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")

        raw_level = arguments.get("level")
        level: Optional[str] = None
        if raw_level is not None:
            if not isinstance(raw_level, str) or raw_level not in PLATFORM_LOG_LEVELS:
                raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
            level = raw_level

        raw_keyword = arguments.get("keyword", "")
        if raw_keyword is None:
            raw_keyword = ""
        if not isinstance(raw_keyword, str):
            raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
        keyword = raw_keyword.strip()
        if len(keyword) > 100:
            raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")

        time_range = arguments.get("time_range", "1h")
        if not isinstance(time_range, str) or time_range not in PLATFORM_LOG_TIME_RANGES:
            raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")

        raw_limit = arguments.get("limit", 50)
        if isinstance(raw_limit, bool) or not isinstance(raw_limit, int) or not 1 <= raw_limit <= 100:
            raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")

        return self.context_builder.read_platform_logs(
            source=source,
            service_key=service_key,
            level=level,
            keyword=keyword or None,
            time_range=time_range,
            limit=raw_limit,
        )

    def _list_apps(self, arguments: dict[str, Any]) -> dict[str, Any]:
        del arguments
        return self.context_builder.read_installed_apps()

    def _list_databases(self, arguments: dict[str, Any]) -> dict[str, Any]:
        return self.context_builder.read_app_databases(
            self._required_app_id(arguments),
            endpoint_id=self._optional_endpoint_id(arguments),
        )

    def _list_backups(self, arguments: dict[str, Any]) -> dict[str, Any]:
        raw_app_id = arguments.get("app_id")
        app_id: Optional[str] = None
        if raw_app_id is not None:
            if not isinstance(raw_app_id, str) or not raw_app_id.strip():
                raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
            app_id = raw_app_id.strip()
        raw_limit = arguments.get("limit", 20)
        if isinstance(raw_limit, bool) or not isinstance(raw_limit, int) or not 1 <= raw_limit <= 50:
            raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
        return self.context_builder.read_backups(app_id=app_id, limit=raw_limit)

    def _list_scheduled_tasks(
        self,
        arguments: dict[str, Any],
        *,
        owner_id: Optional[str],
    ) -> dict[str, Any]:
        del arguments
        normalized_owner = str(owner_id or "").strip()
        if not normalized_owner:
            raise _tool_error("AI_TOOL_CONTEXT_REQUIRED", 400, "AI Session Context Is Required")
        return self.context_builder.read_scheduled_tasks(owner_id=normalized_owner)

    def _list_volumes(self, arguments: dict[str, Any]) -> dict[str, Any]:
        return self.context_builder.read_app_volumes(
            self._required_app_id(arguments),
            endpoint_id=self._optional_endpoint_id(arguments),
        )

    def _get_settings_summary(self, arguments: dict[str, Any]) -> dict[str, Any]:
        del arguments
        return self.context_builder.read_settings_summary()

    def _get_upgrade_status(self, arguments: dict[str, Any]) -> dict[str, Any]:
        del arguments
        return self.context_builder.read_upgrade_status()

    def _get_app(self, arguments: dict[str, Any]) -> dict[str, Any]:
        return self.context_builder.read_installed_app(
            self._required_app_id(arguments),
            endpoint_id=self._optional_endpoint_id(arguments),
        )

    def _diagnose_app(self, arguments: dict[str, Any]) -> dict[str, Any]:
        raw_locale = arguments.get("locale")
        locale: Optional[str] = None
        if raw_locale is not None:
            if not isinstance(raw_locale, str) or raw_locale not in {"en", "zh"}:
                raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
            locale = raw_locale
        return self.context_builder.diagnose_installed_app(
            self._required_app_id(arguments),
            endpoint_id=self._optional_endpoint_id(arguments),
            locale=locale,
        )

    def _get_app_access(self, arguments: dict[str, Any]) -> dict[str, Any]:
        return self.context_builder.read_app_access(
            self._required_app_id(arguments),
            endpoint_id=self._optional_endpoint_id(arguments),
        )

    def _search_appstore(self, arguments: dict[str, Any]) -> dict[str, Any]:
        raw_query = arguments.get("query", "")
        if raw_query is None:
            raw_query = ""
        if not isinstance(raw_query, str):
            raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
        query = raw_query.strip()
        if len(query) > 120:
            raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
        raw_locale = arguments.get("locale", "en")
        if not isinstance(raw_locale, str) or raw_locale not in {"en", "zh"}:
            raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
        raw_limit = arguments.get("limit", 10)
        if isinstance(raw_limit, bool) or not isinstance(raw_limit, int) or not 1 <= raw_limit <= 50:
            raise _tool_error("AI_TOOL_INVALID_ARGUMENT", 400, "Invalid Tool Arguments")
        return self.context_builder.search_appstore(
            query=query,
            locale=raw_locale,
            limit=raw_limit,
        )


__all__ = [
    "AI_TOOL_RISK_READ_ONLY",
    "AI_TOOL_SERVER_NAME",
    "AiToolDefinition",
    "AiToolRegistry",
    "list_ai_tool_definitions",
    "list_ai_tool_metadata",
]
