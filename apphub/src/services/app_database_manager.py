"""Resolve the database declaration of an installed application.

The application package declares *where* its database information lives
(``variables.json`` -> ``database[]``).  The values always come from the same
installation: the container environment of the declared service, its static
Compose environment and the project ``.env`` kept in the app repository.

Nothing here writes to the instance.  Unresolvable values stay ``None`` so the
caller can show "unknown" instead of a guess.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

import yaml

from src.core.config import ConfigManager
from src.core.logger import logger
from src.schemas.appDatabase import (
    AppDatabaseAccount,
    AppDatabaseComponent,
    AppDatabasesResponse,
    AppDatabaseTool,
)
from src.services.external_database import read_datasource
from src.services.gitea_manager import GiteaManager
from src.services.installed_app_state import InstalledAppSnapshot, load_installed_app_snapshot
from src.services.portainer_manager import PortainerManager

_EXPANSION = re.compile(r"\$(?:\{([A-Za-z_][A-Za-z0-9_]*)(?:(:-|-)([^}]*))?\}|([A-Za-z_][A-Za-z0-9_]*))")

_BUNDLED_TYPES = Path(__file__).with_name("database-types.json")
_TYPES_ENV = "WEBSOFT9_DATABASE_TYPES_PATH"

_TOOL_LABEL_CACHE: dict[str, tuple[tuple[int, int], dict[str, str]]] = {}


def _humanize_tool_key(app_key: str) -> str:
    parts = [part for part in re.split(r"[-_]+", app_key) if part]
    return " ".join(part[:1].upper() + part[1:] for part in parts) or app_key


def _tool_labels() -> dict[str, str]:
    """Read display names for tool app keys from the App Store product catalog."""
    try:
        media_path = ConfigManager("system.ini").get_value("app_media", "path")
    except Exception:
        return {}
    if not isinstance(media_path, str) or not media_path:
        return {}
    for filename in ("product_zh.json", "product_en.json"):
        path = Path(media_path) / filename
        try:
            stat = path.stat()
        except OSError:
            continue
        signature = (stat.st_mtime_ns, stat.st_size)
        cached = _TOOL_LABEL_CACHE.get(str(path))
        labels: dict[str, str]
        if cached and cached[0] == signature:
            labels = cached[1]
        else:
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            labels = {}
            if isinstance(payload, list):
                for item in payload:
                    if not isinstance(item, dict):
                        continue
                    key = item.get("key")
                    label = item.get("trademark") or item.get("name") or item.get("title")
                    if isinstance(key, str) and key.strip() and isinstance(label, str) and label.strip():
                        labels[key.strip().lower()] = label.strip()
            _TOOL_LABEL_CACHE[str(path)] = (signature, labels)
        if labels:
            return labels
    return {}


def parse_env_text(text: str | None) -> dict[str, str]:
    """Parse dotenv content, keeping the raw (unexpanded) values."""
    values: dict[str, str] = {}
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if not key or not key.replace("_", "").isalnum():
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key] = value
    return values


def expand_value(
    expression: str, values: dict[str, str], stack: frozenset[str] = frozenset(), strict: bool = True
) -> tuple[str, bool]:
    """Expand ``${VAR}`` / ``${VAR:-default}`` / ``$VAR`` against ``values``.

    Returns the expanded text and whether a *top level* reference could not be
    resolved.  Nested references are expanded once more (templates write
    ``W9_LOGIN_PASSWORD=${W9_POWER_PASSWORD}``) but an unknown name inside an
    already resolved value is kept literally, so passwords that contain a ``$``
    are not silently truncated.  A doubled ``$$`` is a literal dollar sign.
    """
    missing = False

    def replace(match: re.Match[str]) -> str:
        nonlocal missing
        name = match.group(1) or match.group(4) or ""
        operator = match.group(2)
        default = match.group(3) or ""
        if name and name not in stack and name in values:
            text, _ = expand_value(values[name] or "", values, stack | {name}, strict=False)
            return text
        if operator is not None:
            return default
        if strict:
            missing = True
            return ""
        return match.group(0)

    protected = expression.replace("$$", "\x00")
    expanded = _EXPANSION.sub(replace, protected)
    return expanded.replace("\x00", "$"), missing


class EnvironmentResolver:
    """Resolve declaration references against one instance.

    Lookup order follows the contract: the service's effective environment
    (container value first, then Compose ``environment``, then ``env_file``),
    and finally the project ``.env`` for values that Compose interpolates away.
    Other services are never scanned.
    """

    def __init__(self, project_env: dict[str, str], compose_env: dict[str, str], container_env: dict[str, str]):
        self._project_env = project_env
        self._compose_env = compose_env
        self._container_env = container_env

    @property
    def merged(self) -> dict[str, str]:
        merged = dict(self._project_env)
        merged.update(self._compose_env)
        merged.update(self._container_env)
        return merged

    def resolve(self, expression: str) -> str | None:
        value, missing = expand_value(expression, self.merged)
        if missing:
            return None
        value = value.strip()
        if not value:
            return None
        # Braced placeholders that still point at a known variable are
        # unresolved references (possibly a cycle), not passwords that happen
        # to contain a dollar sign. Unbraced ``$name`` stays literal because
        # passwords commonly include it.
        for match in _EXPANSION.finditer(value):
            name = match.group(1) or match.group(4)
            if match.group(1) is not None and name in self.merged:
                return None
        return value


class ContainerProbe:
    """Read the stack containers once and only the env of declared services."""

    def __init__(self, app_id: str, endpoint_id: int | None = None):
        self._app_id = app_id
        self._endpoint_id = endpoint_id
        self._containers: list[dict[str, Any]] | None = None
        self._env: dict[str, dict[str, str]] = {}

    def _stack_containers(self) -> list[dict[str, Any]]:
        if self._containers is not None:
            return self._containers
        try:
            portainer = PortainerManager()
            endpoint = self._endpoint_id if self._endpoint_id is not None else portainer.get_local_endpoint_id()
            self._containers = portainer.get_containers_by_stack_name(self._app_id, endpoint) or []
            self._endpoint = endpoint
        except Exception as exc:
            logger.warning(f"Failed to list containers for {self._app_id}: {exc}")
            self._containers = []
        return self._containers

    def env_for(self, service: str | None) -> dict[str, str]:
        if not service:
            return {}
        if service in self._env:
            return self._env[service]
        resolved: dict[str, str] = {}
        container = self._container_for(service)
        if container is not None and container.get("Id"):
            try:
                info = PortainerManager().get_container_by_id(getattr(self, "_endpoint", 0), container["Id"])
                for entry in (info.get("Config") or {}).get("Env") or []:
                    if isinstance(entry, str) and "=" in entry:
                        key, value = entry.split("=", 1)
                        resolved[key.strip()] = value
            except Exception as exc:
                logger.warning(f"Failed to read container env for {self._app_id}/{service}: {exc}")
                resolved = {}
        self._env[service] = resolved
        return resolved

    def stack_running(self) -> bool:
        return bool(self._stack_containers())

    def has_container(self, service: str | None) -> bool:
        return self._container_for(service) is not None

    def name_for(self, service: str | None) -> str | None:
        """Actual container name of a declared service, when it is running.

        A compose service name repeats across applications (`mysql`, `db`),
        so the panel shows the container name instead.
        """
        container = self._container_for(service)
        names = (container or {}).get("Names") or []
        for name in names:
            if isinstance(name, str) and name.strip():
                return name.strip().lstrip("/")
        return None

    def _container_for(self, service: str | None) -> dict[str, Any] | None:
        if not service:
            return None
        matched = [
            container
            for container in self._stack_containers()
            if (container.get("Labels") or {}).get("com.docker.compose.service") == service
        ]
        return matched[0] if len(matched) == 1 else None


class AppDatabaseManager:
    """Read ``database[]`` from the app repository and resolve it for display."""

    def get_databases(
        self, app_id: str, endpoint_id: int | None = None, *, snapshot: InstalledAppSnapshot | None = None
    ) -> AppDatabasesResponse:
        snapshot = (
            snapshot
            if snapshot is not None
            else load_installed_app_snapshot(app_id, prefetch=False, repository_factory=GiteaManager)
        )
        variables = self._read_variables(app_id, snapshot)
        declaration, mode = self._extract_declaration(variables)
        if mode != "v2":
            return AppDatabasesResponse(app_id=app_id, declaration=mode, components=[])

        project_env = self._project_env(app_id, snapshot)
        legacy_external = (project_env.get("W9_DATABASE_MODE") or "").strip().lower() == "external"
        dictionary = self._type_dictionary()
        tool_labels = _tool_labels()
        compose_services = self._compose_services(app_id, snapshot)
        if variables and variables.get("name") == "wordpress" and "services" in variables:
            legacy_external = "wordpress" in compose_services and "mysql" not in compose_services
        probe = ContainerProbe(app_id, endpoint_id)

        components: list[AppDatabaseComponent] = []
        any_external = False
        for item in declaration:
            component_id = str(item.get("id") or "").strip()
            providers = [provider for provider in item.get("providers") or [] if isinstance(provider, dict)]
            external_provider = next((provider for provider in providers if provider.get("type") == "external"), None)
            internal = next((provider for provider in providers if provider.get("type") == "internal"), None)
            internal_service = str(internal.get("service") or component_id).strip() if internal else ""
            component_external = bool(
                external_provider is not None
                and (
                    (internal_service and internal_service not in compose_services)
                    or (internal is None and self._external_bindings_present(item, project_env))
                    or legacy_external
                )
            )
            any_external = any_external or component_external
            component = self._resolve_component(
                app_id=app_id,
                raw=item,
                dictionary=dictionary,
                compose_services=compose_services,
                project_env=project_env,
                external_active=component_external,
                external_driver=self._external_driver(item, project_env) if component_external else None,
                probe=probe,
                snapshot=snapshot,
                tool_labels=tool_labels,
            )
            if component is not None:
                components.append(component)

        return AppDatabasesResponse(
            app_id=app_id,
            declaration="v2",
            external_active=any_external or legacy_external,
            components=components,
        )

    # ── declaration ──────────────────────────────────────────────────────

    @staticmethod
    def _external_bindings_present(component: dict[str, Any], project_env: dict[str, str]) -> bool:
        for binding in component.get("bindings") or []:
            if not isinstance(binding, dict):
                continue
            name = binding.get("name")
            if isinstance(name, str) and name and str(project_env.get(name) or "").strip():
                return True
        datasource = component.get("datasource")
        if isinstance(datasource, dict):
            variables = datasource.get("variables")
            sources = variables if isinstance(variables, dict) else datasource
            for key, raw in sources.items():
                if (
                    isinstance(raw, str)
                    and str(project_env.get(raw) or "").strip()
                    and key in {"host", "port", "database", "name", "user", "password", "url", "name_key"}
                ):
                    return True
        return False

    @staticmethod
    def _external_driver(component: dict[str, Any], project_env: dict[str, str]) -> str | None:
        providers = [item for item in component.get("providers") or [] if isinstance(item, dict)]
        external = next((item for item in providers if item.get("type") == "external"), None)
        drivers = [
            str(item).strip() for item in (external or {}).get("drivers") or [] if isinstance(item, str) and item.strip()
        ]
        for binding in component.get("bindings") or []:
            if not isinstance(binding, dict):
                continue
            name, expression = binding.get("name"), binding.get("value")
            if not isinstance(name, str) or not isinstance(expression, str) or "{url}" not in expression:
                continue
            value = str(project_env.get(name) or "").strip()
            scheme = urlsplit(value).scheme.lower() if "://" in value else ""
            if scheme in {"postgres", "postgresql"}:
                return "postgresql"
            if scheme == "mysql":
                return "mysql"
            if scheme == "mariadb":
                return "mariadb"
        if len(drivers) == 1:
            return drivers[0]
        if drivers:
            return "external"
        internal = next((item for item in providers if item.get("type") == "internal"), None)
        driver = internal.get("driver") if isinstance(internal, dict) else None
        return driver if isinstance(driver, str) else None

    def _read_variables(self, app_id: str, snapshot: InstalledAppSnapshot | None = None) -> dict[str, Any] | None:
        if snapshot is not None:
            return snapshot.template or None
        try:
            raw = GiteaManager().get_file_raw_from_repo(app_id, "variables.json")
        except Exception as exc:  # pragma: no cover - transport failures only
            logger.warning(f"Failed to read variables.json for {app_id}: {exc}")
            return None
        if not raw:
            return None
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            logger.warning(f"variables.json of {app_id} is not valid JSON: {exc}")
            return None
        return payload if isinstance(payload, dict) else None

    @staticmethod
    def _extract_declaration(variables: dict[str, Any] | None) -> tuple[list[dict[str, Any]], str]:
        if variables and variables.get("name") == "mysql" and isinstance(variables.get("services"), dict):
            service = variables["services"].get("mysql")
            if isinstance(service, dict) and any(
                endpoint.get("scheme") == "mysql" and "db" in endpoint.get("roles", [])
                for port in service.get("ports", [])
                if isinstance(port, dict) and port.get("port") == 3306
                for endpoint in port.get("endpoints", [])
                if isinstance(endpoint, dict)
            ):
                return [
                    {
                        "id": "mysql",
                        "type": "mysql",
                        "names": [],
                        "users": [{"user": "root", "password": "${MYSQL_ROOT_PASSWORD}"}],
                        "providers": [{"type": "internal", "service": "mysql", "driver": "mysql"}],
                    }
                ], "v2"
        if variables and variables.get("name") == "wordpress" and "services" in variables:
            from src.services.external_database import external_database_declaration_from_variables

            external = external_database_declaration_from_variables(variables)
            if external:
                return [
                    {
                        "id": "mysql",
                        "type": "mysql",
                        "datasource": external["datasource"],
                        "providers": [{"type": "internal", "service": "mysql"}, {"type": "external", "drivers": ["mysql"]}],
                    }
                ], "v2"
        services = variables.get("services") if isinstance(variables, dict) else None
        if isinstance(services, dict):
            # Services packages declare their bundled datastores per service. Any service with an
            # internal provider is a database the Data view must show, whatever the application is.
            declared_components: list[dict[str, Any]] = []
            for name, service in services.items():
                if not isinstance(name, str) or not isinstance(service, dict):
                    continue
                providers = service.get("providers")
                provider_items = providers if isinstance(providers, list) else []
                internal = next(
                    (
                        provider
                        for provider in provider_items
                        if isinstance(provider, dict)
                        and provider.get("type") == "internal"
                        and isinstance(provider.get("driver"), str)
                    ),
                    None,
                )
                external = next(
                    (
                        provider
                        for provider in provider_items
                        if isinstance(provider, dict) and provider.get("type") == "external"
                    ),
                    None,
                )
                if internal is None and external is None:
                    continue
                driver = (internal or {}).get("driver") if isinstance(internal, dict) else None
                if not isinstance(driver, str) or not driver:
                    drivers = (external or {}).get("drivers") if isinstance(external, dict) else None
                    driver = str(drivers[0]).strip() if isinstance(drivers, list) and drivers else "unknown"
                component: dict[str, Any] = {"id": name, "type": driver, "providers": []}
                if internal is not None:
                    component["providers"].append({"type": "internal", "service": name, "driver": driver})
                if external is not None:
                    external_drivers = external.get("drivers")
                    component["providers"].append(
                        {
                            "type": "external",
                            "drivers": [item for item in external_drivers if isinstance(item, str)]
                            if isinstance(external_drivers, list)
                            else [],
                        }
                    )
                databases = service.get("databases")
                if isinstance(databases, list) and databases:
                    component["name"] = [item for item in databases if isinstance(item, (str, dict))]
                if isinstance(service.get("users"), list):
                    component["users"] = [item for item in service["users"] if isinstance(item, dict)]
                if isinstance(service.get("bindings"), list):
                    component["bindings"] = [item for item in service["bindings"] if isinstance(item, dict)]
                declared_components.append(component)
            if declared_components:
                return declared_components, "v2"
        if not variables or "database" not in variables:
            return [], "missing"
        raw = variables.get("database")
        if isinstance(raw, list):
            components = [item for item in raw if isinstance(item, dict)]
            return components, "v2" if components else "missing"
        if isinstance(raw, dict):
            return [], "legacy"
        return [], "missing"

    # ── instance configuration ───────────────────────────────────────────

    def _project_env(self, app_id: str, snapshot: InstalledAppSnapshot | None = None) -> dict[str, str]:
        if snapshot is not None:
            return snapshot.env
        try:
            return parse_env_text(GiteaManager().get_file_raw_from_repo(app_id, ".env"))
        except Exception as exc:  # pragma: no cover - transport failures only
            logger.warning(f"Failed to read .env for {app_id}: {exc}")
            return {}

    def _repo_file(self, app_id: str, path: str, snapshot: InstalledAppSnapshot | None = None) -> str:
        if snapshot is not None:
            return snapshot.raw(path)
        try:
            return GiteaManager().get_file_raw_from_repo(app_id, path) or ""
        except Exception:
            return ""

    def _compose_services(self, app_id: str, snapshot: InstalledAppSnapshot | None = None) -> dict[str, Any]:
        if snapshot is not None:
            document = snapshot.compose
            services = document.get("services") if isinstance(document, dict) else None
            return services if isinstance(services, dict) else {}
        for name in ("docker-compose.yml", "docker-compose.yaml"):
            try:
                raw = GiteaManager().get_file_raw_from_repo(app_id, name)
            except Exception:  # pragma: no cover - transport failures only
                continue
            if not raw:
                continue
            try:
                document = yaml.safe_load(raw) or {}
            except yaml.YAMLError as exc:
                logger.warning(f"{name} of {app_id} is not valid YAML: {exc}")
                return {}
            services = document.get("services") if isinstance(document, dict) else None
            return services if isinstance(services, dict) else {}
        return {}

    def _compose_env(
        self,
        app_id: str,
        services: dict[str, Any],
        service: str | None,
        project_env: dict[str, str] | None = None,
        snapshot: InstalledAppSnapshot | None = None,
    ) -> dict[str, str]:
        """Merge the service's ``env_file`` entries and its ``environment``."""
        if not service:
            return {}
        definition = services.get(service)
        if not isinstance(definition, dict):
            return {}

        env: dict[str, str] = {}
        env_files = definition.get("env_file")
        if isinstance(env_files, (str, dict)):
            env_files = [env_files]
        for entry in env_files or []:
            path = entry.get("path") if isinstance(entry, dict) else entry
            if not isinstance(path, str) or not path or path.startswith("/") or ".." in Path(path).parts:
                continue
            env.update(parse_env_text(self._repo_file(app_id, path, snapshot)))

        declared_environment: dict[str, str] = {}
        environment = definition.get("environment")
        if isinstance(environment, dict):
            for key, value in environment.items():
                declared_environment[str(key)] = "" if value is None else str(value)
        elif isinstance(environment, list):
            for item in environment:
                if not isinstance(item, str):
                    continue
                key, _, value = item.partition("=")
                declared_environment[key.strip()] = value

        # Compose interpolates these values from the project ``.env``. A
        # self-reference such as ``MYSQL_ROOT_PASSWORD: ${MYSQL_ROOT_PASSWORD}``
        # must not shadow a usable ``.env`` entry, or the panel would display the
        # placeholder itself.
        source = project_env or {}
        for key, value in declared_environment.items():
            declared_environment[key], _ = expand_value(value, source, strict=False)
        env.update(declared_environment)
        return env

    # ── type dictionary ──────────────────────────────────────────────────

    def _type_dictionary(self) -> dict[str, Any]:
        for candidate in self._type_dictionary_candidates():
            try:
                payload = json.loads(candidate.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if isinstance(payload, dict):
                return payload
        logger.warning("Database type dictionary is unavailable; only declared fields will be shown")
        return {}

    @staticmethod
    def _type_dictionary_candidates() -> list[Path]:
        candidates: list[Path] = []
        override = os.getenv(_TYPES_ENV)
        if override:
            candidates.append(Path(override))
        try:
            library_path = ConfigManager("system.ini").get_value("docker_library", "path")
            candidates.append(Path(library_path).parent / "metadata" / "database-types.json")
        except Exception:
            pass
        candidates.append(_BUNDLED_TYPES)
        return candidates

    # ── components ───────────────────────────────────────────────────────

    def _resolve_component(
        self,
        *,
        app_id: str,
        raw: dict[str, Any],
        dictionary: dict[str, Any],
        compose_services: dict[str, Any],
        project_env: dict[str, str],
        external_active: bool,
        external_driver: str | None,
        probe: ContainerProbe,
        snapshot: InstalledAppSnapshot | None = None,
        tool_labels: dict[str, str] | None = None,
    ) -> AppDatabaseComponent | None:
        component_id = str(raw.get("id") or "").strip()
        providers = [item for item in raw.get("providers") or [] if isinstance(item, dict)]
        if not component_id or not providers:
            return None

        internal = next((item for item in providers if item.get("type") == "internal"), None)
        has_external = any(item.get("type") == "external" for item in providers)
        service = str(internal.get("service") or "").strip() if internal else ""

        driver = ""
        if internal:
            driver = str(internal.get("driver") or "").strip()
        if not driver:
            external = next((item for item in providers if item.get("type") == "external"), None)
            drivers = (external or {}).get("drivers") or []
            driver = str(drivers[0]).strip() if drivers else ""

        if has_external and external_active:
            return _resolve_external_component(
                raw=raw,
                component_id=component_id,
                driver=external_driver or driver,
                service=service,
                project_env=project_env,
                dictionary=dictionary,
                tool_labels=tool_labels,
            )
        if internal is None:
            # External-only component that the instance has not configured yet.
            return None
        if _service_profiles(compose_services, service) and probe.stack_running() and not probe.has_container(service):
            # The service belongs to an optional Compose profile that was never
            # started (phpMyAdmin's bundled `db`). Reporting it would claim a
            # database the installation does not actually run.
            return None

        declared_type = dictionary.get(driver) if driver else None
        type_definition: dict[str, Any] = declared_type if isinstance(declared_type, dict) else {}
        resolver = EnvironmentResolver(
            project_env=project_env,
            compose_env=self._compose_env(app_id, compose_services, service or None, project_env, snapshot),
            container_env=probe.env_for(service or None),
        )

        unknown_fields: list[str] = []
        names = _resolve_names(raw, type_definition, resolver)
        accounts, auth = _resolve_accounts(raw, type_definition, resolver)

        port = type_definition.get("port")
        if not isinstance(port, int):
            port = None
            unknown_fields.append("port")

        host = probe.name_for(service or None)
        if not host:
            # A stopped app has no container, so fall back to the name the
            # template pins for it (`container_name: ${W9_ID}-<service>`).
            host = _compose_container_name(compose_services, service or None, resolver.merged)
        if not host:
            unknown_fields.append("host")

        return AppDatabaseComponent(
            id=component_id,
            driver=driver or "unknown",
            service=service or None,
            mode="internal",
            host=host,
            port=port,
            port_from_dictionary=True,
            names=names,
            accounts=accounts,
            auth=auth,
            unknown_fields=unknown_fields,
            tools=_tools_for(driver, dictionary, tool_labels),
        )


def _tools_for(
    driver: str,
    dictionary: dict[str, Any] | None = None,
    labels: dict[str, str] | None = None,
) -> list[AppDatabaseTool]:
    entry = (dictionary or {}).get(driver.lower()) if isinstance(dictionary, dict) else None
    if entry is None and isinstance(dictionary, dict):
        entry = dictionary.get(driver)
    raw = entry.get("tools") if isinstance(entry, dict) else None
    if not isinstance(raw, list):
        return []
    tools: list[AppDatabaseTool] = []
    seen: set[str] = set()
    for item in raw:
        label = ""
        if isinstance(item, dict):
            app_key = item.get("app_key") or item.get("key") or ""
            raw_label = item.get("label")
            label = raw_label.strip() if isinstance(raw_label, str) else ""
        elif isinstance(item, str):
            app_key = item
        else:
            continue
        app_key = app_key.strip() if isinstance(app_key, str) else ""
        if not app_key or app_key.lower() in seen:
            continue
        seen.add(app_key.lower())
        display = label or (labels or {}).get(app_key.lower()) or _humanize_tool_key(app_key)
        tools.append(AppDatabaseTool(label=display, app_key=app_key))
    return tools


_V3_BINDING_TOKEN = re.compile(r"(?<!\$)\{([^{}]+)\}")


def _read_v3_bindings(bindings: list[Any], project_env: dict[str, str]) -> dict[str, str]:
    values: dict[str, str] = {}
    for binding in bindings:
        if not isinstance(binding, dict):
            continue
        name = binding.get("name")
        template = binding.get("value")
        if not isinstance(name, str) or not isinstance(template, str) or name not in project_env:
            continue
        raw = project_env.get(name) or ""
        tokens = tuple(match[1] for match in _V3_BINDING_TOKEN.finditer(template))
        if not tokens:
            continue
        if tokens == ("url",):
            parsed = urlsplit(raw)
            if parsed.hostname:
                values.setdefault("host", parsed.hostname)
            if parsed.port:
                values.setdefault("port", str(parsed.port))
            if parsed.username:
                values.setdefault("user", unquote(parsed.username))
            if parsed.password is not None:
                values.setdefault("password", unquote(parsed.password))
            database = parsed.path.lstrip("/")
            if database:
                values.setdefault("name", unquote(database))
            continue
        if tokens == ("host", "port") or template.strip() == "{host}:{port}":
            raw_host = raw.strip()
            if raw_host.startswith("["):
                host_part, separator, rest = raw_host.partition("]:")
                host = host_part + "]" if separator else raw_host
                port = rest.split("/", 1)[0] if separator else ""
            else:
                host, separator, port = raw_host.rpartition(":")
                if not separator or not port.isdigit():
                    host, port = raw_host, ""
            if host:
                values.setdefault("host", host)
            if port:
                values.setdefault("port", port)
        elif tokens == ("host",):
            values.setdefault("host", raw.strip())
        elif tokens == ("port",):
            values.setdefault("port", raw.strip())
        elif tokens == ("database",):
            values.setdefault("name", raw)
        elif tokens == ("user",):
            values.setdefault("user", raw)
        elif tokens == ("password",):
            values.setdefault("password", raw)
    return values


def _resolve_external_component(
    *,
    raw: dict[str, Any],
    component_id: str,
    driver: str,
    service: str,
    project_env: dict[str, str],
    dictionary: dict[str, Any] | None = None,
    tool_labels: dict[str, str] | None = None,
) -> AppDatabaseComponent:
    """Read the connection an external installation actually uses.

    The declaration says *where* the values went (``datasource``), so they are
    reversed out of the instance configuration. Instances installed before the
    declaration existed stored the same connection under platform-owned keys,
    which are used as a fallback instead of being reported as unknown.
    """
    datasource = raw.get("datasource")
    mapped = read_datasource(datasource, project_env) if isinstance(datasource, dict) else {}
    if not mapped and isinstance(raw.get("bindings"), list):
        mapped = _read_v3_bindings(raw["bindings"], project_env)

    def value(semantic: str, legacy_key: str) -> str:
        return (mapped.get(semantic) or "").strip() or (project_env.get(legacy_key) or "").strip()

    host = value("host", "W9_DB_HOST_SET")
    raw_port = value("port", "W9_DB_PORT_SET")
    name = value("name", "W9_DB_NAME_SET")
    user = value("user", "W9_DB_USER_SET")
    password = value("password", "W9_DB_PASSWORD_SET")

    unknown_fields: list[str] = []
    port: int | None = None
    if raw_port.isdigit():
        port = int(raw_port)
    else:
        unknown_fields.append("port")
    if not host:
        unknown_fields.append("host")

    accounts: list[AppDatabaseAccount] = []
    auth = "unknown"
    if user:
        accounts.append(AppDatabaseAccount(user=user, usage=[], password=password or None))
        auth = "password" if password else "unknown"

    return AppDatabaseComponent(
        id=component_id,
        driver=driver or "unknown",
        service=service or None,
        mode="external",
        host=host or None,
        port=port,
        port_from_dictionary=False,
        names=[name] if name else [],
        accounts=accounts,
        auth=auth,
        unknown_fields=unknown_fields,
        tools=_tools_for(driver, dictionary, tool_labels),
    )


def _service_profiles(services: dict[str, Any], service: str | None) -> list[str]:
    """Optional Compose profiles declared for a service (empty when always on)."""
    definition = services.get(service) if service else None
    if not isinstance(definition, dict):
        return []
    profiles = definition.get("profiles")
    if isinstance(profiles, str):
        profiles = [profiles]
    return [item.strip() for item in profiles or [] if isinstance(item, str) and item.strip()]


def _compose_container_name(services: dict[str, Any], service: str | None, values: dict[str, str]) -> str | None:
    """Read ``container_name`` of a service, interpolated like Compose would."""
    if not service:
        return None
    definition = services.get(service)
    if not isinstance(definition, dict):
        return None
    declared = definition.get("container_name")
    if not isinstance(declared, str) or not declared.strip():
        return None
    expanded, missing = expand_value(declared, values)
    expanded = expanded.strip()
    return None if missing or not expanded else expanded


def _declared(raw: dict[str, Any], key: str, fallback: Any) -> Any:
    """Inheritance is per field: a declared field replaces the dictionary one."""
    return raw[key] if key in raw else fallback


def _resolve_source(item: Any, resolver: EnvironmentResolver) -> str | None:
    if isinstance(item, str):
        return resolver.resolve(item)
    if not isinstance(item, dict):
        return None
    source = item.get("source")
    raw = item.get("value")
    if source == "literal":
        return raw if isinstance(raw, str) and raw else None
    if source == "env" and isinstance(raw, str) and raw:
        return resolver.resolve("${" + raw + "}")
    return None


def _resolve_names(raw: dict[str, Any], type_definition: dict[str, Any], resolver: EnvironmentResolver) -> list[str]:
    fallback = type_definition.get("name")
    if fallback is None:
        fallback = type_definition.get("databases")
    declared = _declared(raw, "name", fallback or [])
    names: list[str] = []
    for item in declared or []:
        value = _resolve_source(item, resolver)
        if value and value not in names:
            names.append(value)
    return names


def _resolve_accounts(
    raw: dict[str, Any], type_definition: dict[str, Any], resolver: EnvironmentResolver
) -> tuple[list[AppDatabaseAccount], str]:
    declared = _declared(raw, "users", type_definition.get("users") or [])
    accounts: list[AppDatabaseAccount] = []
    for item in declared or []:
        if not isinstance(item, dict):
            continue
        user = _resolve_source(item.get("user"), resolver)
        if not user:
            continue
        password = _resolve_source(item.get("password"), resolver) if item.get("password") is not None else None
        usage = list(
            dict.fromkeys(value.strip() for value in item.get("usage") or [] if isinstance(value, str) and value.strip())
        )
        accounts.append(AppDatabaseAccount(user=user, usage=usage, password=password))

    if not declared:
        return [], "none"
    if not accounts:
        # The declaration asks for accounts but none of their sources resolve.
        # That is "unknown", not "no authentication".
        return [], "unknown"
    if any(account.password for account in accounts):
        return accounts, "password"
    return accounts, "unknown"
