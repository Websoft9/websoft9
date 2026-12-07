import copy
import json
import os
import re
import secrets
from pathlib import Path

import yaml

from src.core.exception import CustomException
from src.schemas.appInstall import appInstall


URL_SCHEMES = {"http", "https", "ws", "wss"}
LEGACY_FIELDS = {"access", "database", "externalDB", "env", "credentials", "help", "runtime", "scope"}
SERVICE_HTTP_PORT = 80
WORDPRESS_MYSQL_PORT = 3306


def _render_bindings(bindings: list, values: dict[str, str], expected_names: set[str]) -> dict[str, str]:
    if not isinstance(bindings, list) or len(bindings) != len(expected_names):
        raise ValueError("Invalid WordPress environment bindings")
    rendered = {}
    for binding in bindings:
        if (not isinstance(binding, dict) or not isinstance(binding.get("name"), str)
                or not isinstance(binding.get("value"), str) or binding["name"] not in expected_names
                or binding["name"] in rendered):
            raise ValueError("Invalid WordPress environment binding")
        rendered[binding["name"]] = re.sub(r"\{([a-z]+)\}", lambda match: values.get(match[1], match[0]), binding["value"])
        if "{" in rendered[binding["name"]] or "}" in rendered[binding["name"]]:
            raise ValueError("Unknown WordPress environment binding placeholder")
    return rendered


def write_wordpress_runtime(directory: str, compose: dict) -> None:
    workspace = Path(directory)
    web = compose["services"]["wordpress"]
    environment = web["environment"]
    runtime = copy.deepcopy(compose)
    runtime_web = runtime["services"]["wordpress"]
    runtime_web.pop("environment")
    runtime_web["env_file"] = ".env"
    (workspace / ".env").write_text(
        "".join(f"{name}={json.dumps(value, ensure_ascii=False)}\n" for name, value in environment.items()),
        encoding="utf-8",
    )
    (workspace / "docker-compose.yml").write_text(yaml.safe_dump(runtime, sort_keys=False), encoding="utf-8")


def render_caddy_package(variables: dict, compose: dict, *, app_id: str, version: str, host_port: int | None) -> dict:
    expected_service = {
        "scope": "public",
        "image": {"tagFrom": "edition"},
        "ports": [{
            "port": SERVICE_HTTP_PORT,
            "public": True,
            "endpoints": [{"roles": ["gateway"], "scheme": "http", "path": "/"}],
        }],
    }
    if (variables.get("name") != "caddy" or LEGACY_FIELDS.intersection(variables)
            or variables.get("services") != {"caddy": expected_service}):
        raise ValueError("Only the Caddy pilot service contract is supported")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", app_id) or not re.fullmatch(r"(?:[0-9]+(?:\.[0-9]+)*|latest)", version):
        raise ValueError("Unsupported Caddy instance ID or edition")
    if host_port is not None and (type(host_port) is not int or not 1 <= host_port <= 65535):
        raise ValueError("Invalid Caddy host port")

    if not isinstance(compose, dict) or set(compose) - {"services", "volumes"}:
        raise ValueError("Unsupported Caddy Compose document")
    services = compose.get("services")
    if not isinstance(services, dict) or set(services) != {"caddy"}:
        raise ValueError("Unsupported Caddy Compose services")
    service = services["caddy"]
    if (not isinstance(service, dict) or not re.fullmatch(r"caddy:[\w.-]+", str(service.get("image", "")))
            or service.get("ports") != ["9001:80"]
            or {"networks", "network_mode", "container_name", "build", "extends"}.intersection(service)):
        raise ValueError("Unsupported Caddy Compose service")

    rendered = copy.deepcopy(compose)
    service = rendered["services"]["caddy"]
    service["image"] = f"caddy:{version}"
    service["container_name"] = app_id
    service.pop("ports")
    if host_port is not None:
        service["ports"] = [f"{host_port}:{SERVICE_HTTP_PORT}"]
    rendered["networks"] = {"default": {"name": os.getenv("W9_NETWORK", "websoft9"), "external": True}}
    return rendered


def render_wordpress_package(variables: dict, compose: dict, *, app_id: str,
                             version: str, host_port: int | None, domain: str = "",
                             mysql_host_port: int | None = None) -> dict:
    metadata = variables.get("services")
    if (variables.get("name") != "wordpress" or LEGACY_FIELDS.intersection(variables)
            or not isinstance(metadata, dict) or set(metadata) != {"wordpress", "mysql"}):
        raise ValueError("Unsupported WordPress service metadata")
    web, database = metadata["wordpress"], metadata["mysql"]
    if (not isinstance(web, dict) or not isinstance(database, dict)
            or database.get("scope") != "internal" or "ports" in database
            or not isinstance(database.get("providers"), list)
            or {"type": "internal", "driver": "mysql"} not in (database.get("providers") or [])
            or web.get("scope") != "public" or web.get("image") != {"tagFrom": "edition"}
            or web.get("ports") != [{
                "port": SERVICE_HTTP_PORT, "public": True,
                "bindings": [{"name": name, "value": "{url}"} for name in ("WP_HOME", "WP_SITEURL")],
                "endpoints": [
                    {"roles": ["web"], "scheme": "http", "path": "/"},
                    {"roles": ["admin"], "scheme": "http", "path": "/wp-admin"},
                ],
            }]):
        raise ValueError("Unsupported WordPress service contract")
    if (not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", app_id)
            or not re.fullmatch(r"(?:[0-9]+(?:\.[0-9]+)*|latest)", version)
                 or any(port is not None and (type(port) is not int or not 1 <= port <= 65535)
                     for port in (host_port, mysql_host_port))
                 or (mysql_host_port is not None and mysql_host_port == host_port)):
        raise ValueError("Invalid WordPress instance settings")
    services = compose.get("services") if isinstance(compose, dict) else None
    if not isinstance(services, dict) or set(services) != {"wordpress", "mysql"} or set(compose) - {"services", "volumes"}:
        raise ValueError("Unsupported WordPress Compose document")
    rendered = copy.deepcopy(compose)
    web, database = rendered["services"]["wordpress"], rendered["services"]["mysql"]
    for service in (web, database):
        if not isinstance(service, dict) or {"networks", "network_mode", "container_name", "build", "extends"}.intersection(service):
            raise ValueError("Unsupported WordPress Compose service")
    if (not re.fullmatch(r"wordpress:[\w.-]+", str(web.get("image", "")))
            or web.get("ports") != ["9001:80"] or web.get("depends_on") != ["mysql"]
            or database.get("image") != "mysql:8.4"
            or {"ports", "env_file"}.intersection(database)):
        raise ValueError("Unsupported WordPress or MySQL Compose settings")

    password = secrets.token_urlsafe(24)
    database_env = database.get("environment")
    if not isinstance(database_env, dict) or not all(isinstance(database_env.get(key), str) and database_env[key]
                                                     for key in ("MYSQL_DATABASE", "MYSQL_USER")):
        raise ValueError("Missing MySQL database or user in WordPress Compose template")
    web_bindings = _render_bindings(metadata["wordpress"]["ports"][0]["bindings"], {"url": domain}, {"WP_HOME", "WP_SITEURL"})
    db_bindings = _render_bindings(metadata["mysql"].get("bindings"), {
        "host": "mysql", "port": str(WORDPRESS_MYSQL_PORT), "database": database_env["MYSQL_DATABASE"],
        "user": database_env["MYSQL_USER"], "password": password,
    }, {"WORDPRESS_DB_HOST", "WORDPRESS_DB_NAME", "WORDPRESS_DB_USER", "WORDPRESS_DB_PASSWORD"})
    web.update(image=f"wordpress:{version}", container_name=app_id, networks=["gateway", "database"], environment={
        **web_bindings, **db_bindings,
        "WORDPRESS_CONFIG_EXTRA": "define('WP_ALLOW_MULTISITE', true); require '/usr/local/share/websoft9-url.php';",
    })
    web.pop("env_file", None)
    web.pop("ports")
    if host_port is not None:
        web["ports"] = [f"{host_port}:{SERVICE_HTTP_PORT}"]
    database["networks"] = ["database"]
    database_env.update(MYSQL_PASSWORD=password, MYSQL_ROOT_PASSWORD=secrets.token_urlsafe(24))
    if mysql_host_port is not None:
        database["ports"] = [f"{mysql_host_port}:{WORDPRESS_MYSQL_PORT}"]
    rendered["networks"] = {
        "gateway": {"name": os.getenv("W9_NETWORK", "websoft9"), "external": True},
        "database": {"internal": mysql_host_port is None},
    }
    return rendered


def prepare_service_package(directory: str, request: appInstall, app_id: str) -> dict | None:
    template = Path(directory)
    try:
        variables = json.loads((template / "variables.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    if isinstance(variables.get("access"), list):
        raise CustomException(409, "Install Not Available", "Development access arrays are not supported.")
    if "services" not in variables:
        return None
    allowed_settings = {"W9_HTTP_PORT_SET"}
    if request.app_name == "wordpress":
        allowed_settings.add("W9_DB_PORT_SET")
    if (request.app_name not in {"caddy", "wordpress"} or request.app_name != variables.get("name")
            or request.profile or set(request.settings or {}) - allowed_settings):
        raise CustomException(409, "Install Not Available", "Unsupported services package or installation settings.")

    version = request.edition.version
    if not any(item.get("dist") == "community" and version in item.get("version", [])
               for item in variables.get("edition", [])):
        raise CustomException(400, "Invalid Request", f"app_version:{version} not supported")
    ports = {}
    for key, raw_port in (request.settings or {}).items():
        if not re.fullmatch(r"[0-9]{1,5}", str(raw_port)) or not 1 <= int(raw_port) <= 65535:
            raise CustomException(400, "Invalid Request", "Invalid host port.")
        ports[key] = int(raw_port)
    if len(set(ports.values())) != len(ports):
        raise CustomException(400, "Invalid Request", "Each service must use a different host port.")
    host_port = ports.get("W9_HTTP_PORT_SET")
    if request.proxy_enabled and not request.domain_names:
        raise CustomException(400, "Invalid Request", "Domain names are required for proxied installations.")
    if not request.proxy_enabled and host_port is None:
        raise CustomException(400, "Invalid Request", "A host port is required for direct installations.")
    try:
        compose = yaml.safe_load((template / "docker-compose.yml").read_text(encoding="utf-8"))
        if request.app_name == "wordpress":
            domain = request.domain_names[0] if request.proxy_enabled and request.domain_names else ""
            return render_wordpress_package(variables, compose, app_id=app_id, version=version,
                                            host_port=host_port, domain=domain,
                                            mysql_host_port=ports.get("W9_DB_PORT_SET"))
        return render_caddy_package(variables, compose, app_id=app_id, version=version, host_port=host_port)
    except (ValueError, OSError, yaml.YAMLError) as exc:
        raise CustomException(409, "Install Not Available", "Unsupported services package template.") from exc


def service_install_fields(variables: dict, directory: Path) -> dict:
    if "services" not in variables and not isinstance(variables.get("access"), list):
        return {}
    try:
        compose = yaml.safe_load((directory / "docker-compose.yml").read_text(encoding="utf-8"))
        if variables.get("name") == "wordpress":
            render_wordpress_package(variables, compose, app_id="preview", version="7.1", host_port=None)
            return {"service_install": {
                "service": "wordpress", "container_port": SERVICE_HTTP_PORT, "protocol": "tcp", "role": "web",
                "ports": [
                    {"service": "wordpress", "scope": "public", "container_port": SERVICE_HTTP_PORT,
                     "protocol": "tcp", "setting": "W9_HTTP_PORT_SET",
                     "endpoints": variables["services"]["wordpress"]["ports"][0]["endpoints"]},
                    {"service": "mysql", "scope": "internal", "container_port": WORDPRESS_MYSQL_PORT,
                     "protocol": "tcp", "setting": "W9_DB_PORT_SET", "endpoints": []},
                ],
            }}
        render_caddy_package(variables, compose, app_id="preview", version="2.11", host_port=None)
    except (ValueError, OSError, yaml.YAMLError):
        return {"service_install": None}
    return {"service_install": {
        "service": "caddy", "container_port": SERVICE_HTTP_PORT, "protocol": "tcp", "role": "gateway",
    }}


def service_preview_fields(variables: dict) -> dict:
    if "services" not in variables:
        return {}
    services = variables["services"]
    if not isinstance(services, dict) or not services or LEGACY_FIELDS.intersection(variables):
        raise ValueError("Invalid services package declaration")

    default_scheme = None
    for service in services.values():
        if not isinstance(service, dict) or service.get("scope") not in ("public", "internal", "none"):
            raise ValueError("Invalid service scope")
        ports = service.get("ports", [])
        if not isinstance(ports, list) or (service["scope"] == "none" and "ports" in service):
            raise ValueError("Invalid service ports")
        for port in ports:
            if not isinstance(port, dict) or type(port.get("public")) is not bool:
                raise ValueError("Invalid service port declaration")
            endpoints = port.get("endpoints", [])
            if not isinstance(endpoints, list):
                raise ValueError("Invalid service endpoints")
            for endpoint in endpoints:
                if not isinstance(endpoint, dict) or not isinstance(endpoint.get("scheme"), str):
                    raise ValueError("Invalid service endpoint scheme")
                scheme = endpoint["scheme"]
                if scheme not in URL_SCHEMES:
                    continue
                path = endpoint.get("path")
                if not isinstance(path, str) or not path.startswith("/"):
                    raise ValueError("URL endpoints must declare a path")
                if service["scope"] == "public" and default_scheme is None:
                    default_scheme = "https" if port.get("requireHttps") or scheme in {"https", "wss"} else "http"

    return {"is_web_app": default_scheme is not None, "default_scheme": default_scheme or "http"}