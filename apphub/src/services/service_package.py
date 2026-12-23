import base64
import copy
import hashlib
import ipaddress
import json
import re
import secrets
import shutil
import string
from collections.abc import Callable
from contextlib import suppress
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit, urlunsplit

import yaml
from dotenv import dotenv_values
from ruamel.yaml.scalarstring import DoubleQuotedScalarString

from src.core.exception import CustomException
from src.core.logger import logger
from src.schemas.appInstall import InstallPortGroup, appInstall
from src.services.compose_format import format_compose_document, format_compose_text, load_compose_document
from src.services.external_database import (
    EXTERNAL_DATABASE_CONNECTION_SETTING_KEYS,
    EXTERNAL_DATABASE_PROFILE,
    v3_external_database_allowed,
)
from src.services.install_profile import external_database_datasource_values, get_external_database_type
from src.services.secret_rules import _sign_jwt, load_service_secret_rules
from src.utils.env_file import has_compose_env_reference

URL_SCHEMES = {"http", "https", "ws", "wss"}
LEGACY_FIELDS = {"database", "externalDB", "env", "credentials", "help", "runtime", "scope"}
SERVICE_HTTP_PORT = 80
GRAYLOG_SETUP_PATTERN = r"username 'admin' and password '([^']+)'"


def public_endpoint_ports(template: dict):
    services = template.get("services")
    if not isinstance(services, dict):
        return
    for service_key, service in services.items():
        if not isinstance(service, dict) or service.get("scope") != "public":
            continue
        ports = service.get("ports")
        for port in ports if isinstance(ports, list) else ():
            if not isinstance(port, dict) or port.get("protocol", "tcp") not in ("tcp", "udp"):
                continue
            number = port.get("port")
            if not (
                (type(number) is int and 1 <= number <= 65535)
                or (isinstance(number, str) and re.fullmatch(r"\$\{[A-Za-z_][A-Za-z0-9_]*\}", number))
            ):
                continue
            endpoints = port.get("endpoints")
            if not isinstance(endpoints, list):
                continue
            valid = [
                entry
                for entry in endpoints
                if isinstance(entry, dict) and isinstance(entry.get("scheme"), str) and entry["scheme"].strip()
            ]
            if valid:
                yield service_key, port, valid


def service_access_capability(template: dict) -> bool | None:
    if not isinstance(template.get("services"), dict):
        return None
    return next(public_endpoint_ports(template), None) is not None


def _service_objects(declaration: dict, field: str, service_key: str) -> list[dict]:
    items = declaration.get(field, [])
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        raise ValueError(f"Invalid {field} declaration for service {service_key!r}")
    return items


def _has_public_web_endpoint(service: dict, service_key: str) -> bool:
    has_web_endpoint = False
    for port in _service_objects(service, "ports", service_key):
        for endpoint in _service_objects(port, "endpoints", service_key):
            roles = endpoint.get("roles", [])
            if not isinstance(roles, list) or not all(isinstance(role, str) for role in roles):
                raise ValueError(f"Invalid endpoint roles for service {service_key!r}")
            if endpoint.get("scheme") in ("http", "https") and any(role in ("web", "admin", "dashboard") for role in roles):
                has_web_endpoint = True
    return service.get("scope") == "public" and has_web_endpoint


def _image_registry(image: str) -> str:
    first, separator, _ = image.partition("/")
    if separator and ("." in first or ":" in first or first == "localhost"):
        return first
    return "docker.io"


_COMPOSE_IMAGE_VAR = re.compile(r"\$\$|\$(?:\{([A-Za-z_][A-Za-z0-9_]*)(?:(:-|-)([^}]*))?\}|([A-Za-z_][A-Za-z0-9_]*))")


def _resolve_compose_image(image: str, env: dict[str, str], service_key: str) -> str:
    def replace(match: re.Match[str]) -> str:
        token = match.group(0)
        if token == "$$":
            return "\x00"
        name = match.group(1) or match.group(4)
        operator, default = match.group(2), match.group(3)
        value = env.get(name)
        if operator == ":-":
            if value:
                return value
            if default is not None:
                return default
        elif operator == "-":
            return value if value is not None else (default or "")
        elif value is not None:
            return value
        raise ValueError(f"Missing Compose image variable {name} for service {service_key!r}")

    resolved = _COMPOSE_IMAGE_VAR.sub(replace, image).replace("\x00", "$")
    if not resolved or "$" in resolved:
        raise ValueError(f"Service {service_key!r} requires a concrete Compose image")
    return resolved


def _container_name_suffix(service_key: str) -> str:
    suffix = re.sub(r"[^a-z0-9-]+", "-", service_key.lower().replace("_", "-"))
    suffix = re.sub(r"-+", "-", suffix).strip("-")
    return suffix or "service"


def _planned_image(
    service_key: str, declaration: dict, compose_service: dict, version: str, env: dict[str, str] | None = None
) -> str | None:
    image = compose_service.get("image")
    if image is None and compose_service.get("build") and "image" not in declaration:
        return None
    if not isinstance(image, str) or not image:
        raise ValueError(f"Service {service_key!r} requires a concrete Compose image")
    image = _resolve_compose_image(image, env or {}, service_key)
    if "image" not in declaration:
        return image

    image_rule = declaration["image"]
    if (
        not isinstance(image_rule, dict)
        or image_rule.get("tagFrom") != "edition"
        or "versionEnv" in declaration
        or "@" in image
    ):
        raise ValueError(f"Unsupported edition image rule for service {service_key!r}")
    template = image_rule.get("template", "{version}")
    if not isinstance(template, str) or "{version}" not in template:
        raise ValueError(f"Invalid image tag template for service {service_key!r}")
    tag = template.replace("{version}", version)
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}", tag):
        raise ValueError(f"Invalid edition image tag for service {service_key!r}")

    registry, separator, image_name = image.rpartition("/")
    return f"{registry}{separator}{image_name.split(':', 1)[0]}:{tag}"


def without_profile_services(variables: dict, compose: dict) -> tuple[dict, dict]:
    """Drop optional profile services so the platform installs the default service set."""
    services = variables.get("services")
    compose_services = compose.get("services") if isinstance(compose, dict) else None
    if not isinstance(services, dict) or not isinstance(compose_services, dict):
        return variables, compose
    ignored = {
        key
        for key in services.keys() | compose_services.keys()
        if (isinstance(services.get(key), dict) and "profile" in services[key])
        or (isinstance(compose_services.get(key), dict) and "profiles" in compose_services[key])
    }
    if not ignored:
        return variables, compose

    def uses_ignored_service(entries: object) -> bool:
        for entry in entries if isinstance(entries, list) else []:
            value = entry.get("value") if isinstance(entry, dict) else None
            if isinstance(value, str) and any(
                match[1].strip() in ignored for match in re.finditer(r"(?<!\$)\{service\.([^{}]+)\}", value)
            ):
                return True
        return False

    def filter_bindings(declaration: dict) -> dict:
        declaration = dict(declaration)
        bindings = declaration.get("bindings")
        if isinstance(bindings, list):
            kept = [entry for entry in bindings if not uses_ignored_service([entry])]
            if kept:
                declaration["bindings"] = kept
            else:
                declaration.pop("bindings", None)
        ports = declaration.get("ports")
        if isinstance(ports, list):
            filtered_ports = []
            for port in ports:
                if isinstance(port, dict) and uses_ignored_service(port.get("bindings")):
                    port = dict(port)
                    kept = [entry for entry in port.get("bindings", []) if not uses_ignored_service([entry])]
                    if kept:
                        port["bindings"] = kept
                    else:
                        port.pop("bindings", None)
                filtered_ports.append(port)
            declaration["ports"] = filtered_ports
        return declaration

    filtered_services = {
        key: filter_bindings(value) if isinstance(value, dict) else value
        for key, value in services.items()
        if key not in ignored
    }
    filtered_compose_services = {}
    for key, value in compose_services.items():
        if key in ignored:
            continue
        if isinstance(value, dict):
            value = dict(value)
            depends_on = value.get("depends_on")
            if isinstance(depends_on, dict):
                depends_on = {name: item for name, item in depends_on.items() if name not in ignored}
                if depends_on:
                    value["depends_on"] = depends_on
                else:
                    value.pop("depends_on", None)
            elif isinstance(depends_on, list):
                depends_on = [name for name in depends_on if name not in ignored]
                if depends_on:
                    value["depends_on"] = depends_on
                else:
                    value.pop("depends_on", None)
            for field in ("links", "volumes_from"):
                refs = value.get(field)
                if isinstance(refs, list):
                    kept = [ref for ref in refs if str(ref).split(":", 1)[0] not in ignored]
                    if kept:
                        value[field] = kept
                    else:
                        value.pop(field, None)
        filtered_compose_services[key] = value
    return ({**variables, "services": filtered_services}, {**compose, "services": filtered_compose_services})


def plan_service_package(
    variables: dict,
    compose: dict,
    *,
    dist: str,
    version: str,
    instance_id: str,
    package_paths: frozenset[str],
    env: dict[str, str] | None = None,
) -> dict:
    """Calculate root-Compose topology from a snapshot and its package-relative file paths."""
    variables, compose = without_profile_services(variables, compose)
    services = variables.get("services")
    if not isinstance(services, dict) or not services:
        raise ValueError("A services package is required")
    editions = variables.get("edition", [])
    if not isinstance(editions, list) or not any(
        isinstance(edition, dict)
        and edition.get("dist") == dist
        and isinstance(edition.get("version"), list)
        and version in edition["version"]
        for edition in editions
    ):
        raise ValueError(f"Unsupported edition: {dist}/{version}")
    if any(f"versions/{version}/{filename}" in package_paths for filename in ("compose.override.yml", "docker-compose.yml")):
        raise ValueError(f"Compose version overrides are not supported: {version}")

    if "include" in compose:
        raise ValueError("Compose includes are not supported by the root Compose planner")
    compose_services = compose.get("services")
    if not isinstance(compose_services, dict) or services.keys() != compose_services.keys():
        raise ValueError("Package and Compose service keys must match")
    for service_key, declaration in services.items():
        compose_service = compose_services[service_key]
        if not isinstance(declaration, dict) or not isinstance(compose_service, dict):
            raise ValueError(f"Invalid service definition: {service_key!r}")
        if "extends" in compose_service:
            raise ValueError(f"Compose extends is not supported for service {service_key!r}")

    web_candidates = [
        service_key for service_key, declaration in services.items() if _has_public_web_endpoint(declaration, service_key)
    ]
    push_candidates = [
        service_key
        for service_key, declaration in services.items()
        if isinstance(declaration, dict) and declaration.get("scope") == "public"
    ]
    primary_service = (web_candidates or push_candidates or [next(iter(services))])[0]

    container_names = {}
    images = {}
    version_env = {}
    image_auth_registry = None
    used_names = set()
    for service_key, declaration in services.items():
        suffix = _container_name_suffix(service_key)
        name = instance_id if service_key == primary_service else f"{instance_id}-{suffix}"
        if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", name):
            raise ValueError(f"Invalid container DNS label for service {service_key!r}: {name!r}")
        if name in used_names:
            raise ValueError(f"Duplicate container name after normalization: {name!r}")
        used_names.add(name)
        container_names[service_key] = name

        image = _planned_image(service_key, declaration, compose_services[service_key], version, env)
        if image is not None:
            images[service_key] = image
        image_rule = declaration.get("image")
        if isinstance(image_rule, dict) and image_rule.get("pullAuth") is True:
            resolved_image = image or compose_services[service_key].get("image")
            if isinstance(resolved_image, str) and resolved_image:
                image_auth_registry = image_auth_registry or _image_registry(resolved_image)
        if "versionEnv" in declaration:
            env_name = declaration["versionEnv"]
            if not isinstance(env_name, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", env_name):
                raise ValueError(f"Invalid version environment variable for service {service_key!r}")
            version_env[env_name] = version

    topology = {
        "primary_service": primary_service,
        "container_names": container_names,
        "images": images,
        "version_env": version_env,
    }
    if image_auth_registry is not None:
        topology["requires_image_auth"] = True
        topology["image_auth_registry"] = image_auth_registry
    return topology


_EMPTY_VOLUME = object()


class _ServiceComposeDumper(yaml.SafeDumper):
    def increase_indent(self, flow=False, indentless=False):
        return super().increase_indent(flow, indentless=False)

    def represent_data(self, data):
        if data is _EMPTY_VOLUME:
            return self.represent_scalar("tag:yaml.org,2002:null", "")
        return super().represent_data(data)


def format_service_compose(compose: dict) -> str:
    if isinstance(compose.get("volumes"), dict):
        compose = {
            **compose,
            "volumes": {name: _EMPTY_VOLUME if value is None else value for name, value in compose["volumes"].items()},
        }
    text = yaml.dump(compose, Dumper=_ServiceComposeDumper, sort_keys=False, width=4096)
    return format_compose_text(text)


def add_compose_port_mapping(
    content: str, service_name: str, mapping: str, port_conflicts: Callable[[dict], bool]
) -> str | None:
    compose = load_compose_document(content)
    services = compose.get("services") if isinstance(compose, dict) else None
    service = services.get(service_name) if isinstance(services, dict) else None
    if not isinstance(service, dict) or port_conflicts(service):
        return None
    entry = DoubleQuotedScalarString(mapping)
    if service.get("ports") is None:
        service["ports"] = [entry]
    else:
        service["ports"].append(entry)
    return format_compose_document(compose)


def render_service_topology(compose: dict, topology: dict, published_ports: dict) -> dict:
    runtime = copy.deepcopy(compose)
    for service_key, service in runtime["services"].items():
        if service_key in topology["images"]:
            service["image"] = topology["images"][service_key]
        service.pop("container_name", None)
        container_name = topology["container_names"][service_key]
        service.pop("ports", None)
        if published_ports.get(service_key):
            service["ports"] = published_ports[service_key]
        ordered_service = {}
        for key, value in service.items():
            ordered_service[key] = value
            if key == "image":
                ordered_service["container_name"] = container_name
        ordered_service.setdefault("container_name", container_name)
        runtime["services"][service_key] = ordered_service
    return runtime


_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_SERVICE_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
_BINDING_TOKEN = re.compile(r"\$+\{[^{}]*\}|\{([^{}]*)\}|[{}]")
_DATABASE_FIELDS = {"host", "port", "database", "user", "password", "url"}


def _objects(value: object, field: str) -> list[dict]:
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise ValueError(f"Invalid {field} declaration")
    return value


def _name(value: object, field: str, pattern: re.Pattern = _ENV_NAME) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ValueError(f"Invalid {field} name")
    return value


def _database_source(
    entry: object, field: str, template_names: frozenset[str], *, generate=False, allow_missing=False
) -> dict:
    if not isinstance(entry, dict) or entry.get("source") not in ("env", "literal"):
        raise ValueError(f"Invalid {field} source")
    if entry["source"] == "literal":
        if not isinstance(entry.get("value"), str):
            raise ValueError(f"Invalid {field} literal")
        source = {"source": "literal", "field": field}
        if not field.endswith(".password"):
            source["value"] = entry["value"]
        return source
    name = _name(entry.get("value"), field)
    if not generate and name not in template_names:
        if allow_missing:
            return {"source": "missing", "name": name}
        raise ValueError(f"Missing template variable {name} for {field}")
    return {"source": "secret" if generate else "env", "name": name}


def _database_defaults(rules: dict, field: str) -> list:
    def source(value):
        if not isinstance(value, str):
            raise ValueError("Invalid database dictionary source")
        reference = re.fullmatch(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", value)
        return {"source": "env", "value": reference[1]} if reference else {"source": "literal", "value": value}

    if field == "databases" and "databases" not in rules:
        return [source(value) for value in rules.get("name", [])]
    entries = rules.get(field, [])
    if field == "users":
        return [
            entry
            if isinstance(entry.get("user"), dict)
            else {
                **entry,
                "user": source(entry.get("user")),
                "password": source(entry.get("password")),
            }
            for entry in _objects(entries, "database dictionary users")
        ]
    if not isinstance(entries, list):
        raise ValueError(f"Invalid database dictionary {field}")
    return entries


def _database_inputs(
    services: dict, database_types: dict, external_drivers: dict, template_names: frozenset[str]
) -> tuple[dict, set[str], dict]:
    if external_drivers.keys() - services.keys():
        raise ValueError("External database selection references an unknown service")
    databases: dict[str, dict[str, Any]] = {}
    passwords: dict[str, dict[str, Any]] = {}
    removed: set[str] = set()
    for key, service in sorted(services.items()):
        providers = _objects(service.get("providers", []), f"{key}.providers")
        by_type = {}
        for provider in providers:
            mode = provider.get("type")
            if mode not in ("internal", "external") or mode in by_type:
                raise ValueError(f"Invalid {key}.providers type")
            by_type[mode] = provider

        if key in external_drivers:
            driver = external_drivers[key]
            allowed = by_type.get("external", {}).get("drivers", [])
            if not isinstance(driver, str) or not isinstance(allowed, list) or driver not in allowed:
                raise ValueError(f"Unsupported external database driver for {key}")
            mode = "external"
        elif "internal" in by_type:
            driver = by_type["internal"].get("driver")
            mode = "internal"
        else:
            continue

        rules = database_types.get(driver) if isinstance(driver, str) else None
        if not isinstance(rules, dict):
            raise ValueError(f"Missing database dictionary entry for {key}")
        port = rules.get("port")
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError(f"Invalid database port for {key}")
        plan = databases[key] = {"type": mode, "driver": driver, "port": port, "url": rules.get("url")}
        if mode == "external":
            plan["connection"] = {"source": "external_form", "service": key}
            if "internal" in by_type:
                removed.add(key)
            continue

        def sources(field):
            owner = "service" if field in service else "dictionary"
            entries = service[field] if owner == "service" else _database_defaults(rules, field)
            return owner, _objects(entries, f"{key}.{field}")

        database_owner, database_entries = sources("databases")
        user_owner, user_entries = sources("users")
        database_refs = [
            _database_source(entry, f"{key}.databases[{index}]", template_names, allow_missing=True)
            for index, entry in enumerate(database_entries)
        ]
        accounts, application = [], []
        for index, entry in enumerate(user_entries):
            field = f"{key}.users[{index}]"
            usage = entry.get("usage", [])
            if (
                not isinstance(usage, list)
                or any(not isinstance(item, str) or not item.strip() for item in usage)
                or len({item.strip() for item in usage}) != len(usage)
            ):
                raise ValueError(f"Invalid {field}.usage declaration")
            usage = [item.strip() for item in usage]
            username = _database_source(entry.get("user"), f"{field}.user", template_names, allow_missing=True)
            raw_password = entry.get("password")
            password = (
                {"source": "missing"}
                if raw_password is None or username["source"] == "missing"
                else _database_source(raw_password, f"{field}.password", template_names, generate=True)
            )
            if password["source"] == "secret":
                name = password["name"]
                passwords.setdefault(name, {"generator": "password"})
            accounts.append({"user": username, "password": password, "usage": list(usage)})
            if "application" in usage:
                application.append(index)
        account = application[0] if len(application) == 1 else (0 if len(accounts) == 1 else None)
        plan.update(
            {
                "database_owner": database_owner,
                "databases": database_refs,
                "user_owner": user_owner,
                "users": accounts,
                "connection": {"source": "internal", "service": key, "account": account},
            }
        )
    return databases, removed, passwords


def _claim(writers: dict, name: str, source: str) -> None:
    if name in writers:
        raise ValueError(f"Conflicting writes to {name}: {writers[name]} and {source}")
    writers[name] = source


def _binding_references(value: object, name: str, service_key: str, services: dict, removed: set[str]) -> list[str]:
    if not isinstance(value, str):
        raise ValueError(f"Invalid binding value for {name}")
    references = []
    for token in _BINDING_TOKEN.finditer(value):
        reference = token[1]
        if token[0].startswith("$"):
            continue
        if reference in _DATABASE_FIELDS or reference == "instanceId":
            references.append(reference)
        elif reference and reference.startswith("service."):
            target = reference.removeprefix("service.")
            if target not in services or target in removed:
                raise ValueError(f"Unavailable service reference in {service_key} binding {name}")
            references.append(reference)
        else:
            raise ValueError(f"Unknown placeholder in {service_key} binding {name}")
    return references


def _is_generated_password_binding(name: str, value: object, service_key: str, databases: dict) -> bool:
    if not isinstance(value, str) or value.strip() != "{password}":
        return False
    database = databases.get(service_key)
    if not isinstance(database, dict) or database.get("type") != "internal":
        return False
    account_index = database.get("connection", {}).get("account")
    if account_index is None and len(database.get("users") or []) == 1:
        account_index = 0
    users = database.get("users") or []
    if not isinstance(account_index, int) or not 0 <= account_index < len(users):
        return False
    password = users[account_index].get("password")
    return isinstance(password, dict) and password.get("source") == "secret" and password.get("name") == name


def _parameter_and_binding_inputs(
    services: dict, databases: dict, removed: set[str], submitted: dict, writers: dict
) -> tuple[dict, dict]:
    parameters, bindings = {}, {}
    for key, service in sorted(services.items()):
        if key not in removed:
            for entry in _objects(service.get("parameters", []), f"{key}.parameters"):
                name = _name(entry.get("name"), "parameter")
                required = entry.get("required")
                if not isinstance(required, bool):
                    raise ValueError(f"Invalid required flag for {name}")
                _claim(writers, name, "parameter")
                provided = name in submitted
                value = submitted.get(name, "")
                if not isinstance(value, str) or (required and not value.strip()):
                    raise ValueError(f"Invalid or missing parameter {name}")
                parameters[name] = {"service": key, "required": required, "provided": provided}

        for index, entry in enumerate(_objects(service.get("bindings", []), f"{key}.bindings")):
            name = _name(entry.get("name"), "binding")
            references = _binding_references(entry.get("value"), name, key, services, removed)
            db_references = _DATABASE_FIELDS.intersection(references)
            if db_references and key not in databases:
                if any(provider.get("type") == "external" for provider in service.get("providers", [])):
                    continue
                raise ValueError(f"Missing database provider for binding {name}")
            if db_references and databases[key]["type"] == "internal":
                database = databases[key]
                if (
                    db_references.intersection({"user", "password", "url"})
                    and database["users"]
                    and database["connection"]["account"] is None
                ):
                    raise ValueError(f"Ambiguous application account for binding {name}")
                if (
                    db_references.intersection({"user", "password"})
                    and database["connection"]["account"] is None
                    or db_references.intersection({"database", "url"})
                    and (not database["databases"] or database["databases"][0].get("source") == "missing")
                ):
                    raise ValueError(f"Missing database connection attribute for binding {name}")
                account = database["connection"]["account"]
                if account is not None and db_references.intersection({"user", "password", "url"}):
                    selected = database["users"][account]
                    if (
                        selected.get("user", {}).get("source") == "missing"
                        or db_references.intersection({"password", "url"})
                        and selected.get("password", {}).get("source") == "missing"
                    ):
                        raise ValueError(f"Missing database connection attribute for binding {name}")
            if _is_generated_password_binding(name, entry.get("value"), key, databases):
                continue
            _claim(writers, name, "binding")
            bindings[name] = {"service": key, "index": index, "references": references}

    if submitted.keys() - parameters.keys():
        raise ValueError("Undeclared installation parameter")
    return parameters, bindings


def _secret_task(name: str, entry: dict, rules: dict) -> dict:
    generator = _name(entry.get("generator"), f"{name} generator")
    rule = rules.get(generator)
    if not isinstance(rule, dict):
        raise ValueError(f"Unknown secret rule for {name}")
    kind = rule.get("type")
    task = {"generator": generator, "type": kind}
    allowed = {"name", "generator"}
    if kind == "random" and rule.get("charset") == "alphanumeric":
        allowed.update(("length", "prefix"))
        task.update(charset="alphanumeric", length=entry.get("length", rule.get("length")))
        size = task["length"]
    elif kind == "random_bytes" and rule.get("encoding") in ("hex", "base64", "base64url"):
        allowed.update(("bytes", "prefix"))
        task.update(encoding=rule["encoding"], bytes=entry.get("bytes", rule.get("bytes")))
        if "padding" in rule:
            if not isinstance(rule["padding"], bool):
                raise ValueError(f"Invalid secret padding for {name}")
            task["padding"] = rule["padding"]
        size = task["bytes"]
        if generator == "fernet" and (size != 32 or task["encoding"] != "base64url" or "prefix" in entry):
            raise ValueError(f"Invalid Fernet rule for {name}")
    elif (kind, rule.get("algorithm")) in (("jwt", "HS256"), ("hash", "sha256")):
        allowed.add("from")
        task.update(algorithm=rule["algorithm"], source=_name(entry.get("from"), f"{name} source"))
        size = 1
    else:
        raise ValueError(f"Unsupported secret algorithm for {name}")
    if generator == "fernet" and kind != "random_bytes":
        raise ValueError(f"Invalid Fernet rule for {name}")
    if entry.keys() - allowed or type(size) is not int or size < 1:
        raise ValueError(f"Incompatible secret options for {name}")
    if "prefix" in entry and not isinstance(entry["prefix"], str):
        raise ValueError(f"Invalid secret prefix for {name}")
    return task


def _secret_inputs(
    services: dict,
    removed: set[str],
    rules: dict,
    implicit: dict,
    writers: dict,
    template_names: frozenset[str],
    parameters: dict,
) -> dict:
    tasks = {}
    for key, service in sorted(services.items()):
        if key in removed:
            continue
        for index, entry in enumerate(_objects(service.get("secrets", []), f"{key}.secrets")):
            name = _name(entry.get("name"), "secret")
            if writers.get(name) == "database password":
                del writers[name]
            _claim(writers, name, "explicit secret")
            task = _secret_task(name, entry, rules)
            if task["type"] == "jwt" and name not in template_names:
                raise ValueError(f"Missing JWT template variable {name}")
            task["declaration"] = {"service": key, "index": index}
            tasks[name] = task

    for name in sorted(implicit.keys() - tasks.keys()):
        task = _secret_task(name, implicit[name], rules)
        if task["type"] != "random":
            raise ValueError(f"Invalid database password rule for {name}")
        tasks[name] = task

    order: TopologicalSorter[str] = TopologicalSorter()
    for name, task in sorted(tasks.items()):
        source = task.get("source")
        if source in tasks:
            order.add(name, source)
        elif (
            source is None
            or (source in parameters and parameters[source]["provided"])
            or (source in template_names and writers.get(source) in (None, "parameter"))
        ):
            order.add(name)
        else:
            raise ValueError(f"Missing secret dependency {source} for {name}")
    try:
        return {name: tasks[name] for name in order.static_order()}
    except CycleError as exc:
        raise ValueError(f"Cyclic secret dependency: {', '.join(exc.args[1])}") from None


def plan_service_install_inputs(
    variables: dict,
    database_types: dict,
    secret_rules: dict,
    *,
    template_names: frozenset[str],
    parameters: dict[str, str],
    external_drivers: dict[str, str],
) -> dict:
    """Compile value-free installation inputs from a single services package snapshot."""
    services = variables.get("services")
    if not isinstance(services, dict) or not services:
        raise ValueError("A services package is required")
    services = {
        key: declaration
        for key, declaration in services.items()
        if not (isinstance(declaration, dict) and "profile" in declaration)
    }
    if not services:
        raise ValueError("A services package is required")
    for key, declaration in services.items():
        _name(key, "service", _SERVICE_KEY)
        if not isinstance(declaration, dict):
            raise ValueError(f"Unsupported service declaration for {key}")
    databases, removed, passwords = _database_inputs(services, database_types, external_drivers, template_names)
    writers = dict.fromkeys(passwords, "database password")
    parameter_plan, bindings = _parameter_and_binding_inputs(services, databases, removed, parameters, writers)
    secrets = _secret_inputs(services, removed, secret_rules, passwords, writers, template_names, parameter_plan)
    return {
        "databases": databases,
        "remove_services": sorted(removed),
        "secrets": secrets,
        "secret_order": list(secrets),
        "parameters": parameter_plan,
        "bindings": bindings,
    }


def service_url_binding(request: appInstall, host_port: int | None) -> str:
    if not request.domain_names or not request.domain_names[0].strip():
        raise CustomException(400, "Invalid Request", "An address is required for this services package.")
    host = request.domain_names[0].strip()
    try:
        address = ipaddress.ip_address(host.removeprefix("[").removesuffix("]"))
    except ValueError:
        address = None
    if address is not None and address.version == 6 and not host.startswith("["):
        host = f"[{host}]"
    if not request.proxy_enabled and host_port not in (None, SERVICE_HTTP_PORT):
        host = f"{host}:{host_port}"
    return urlunsplit(("http", host, "", "", ""))


def _direct_service_url(host: str, port: int, scheme: str) -> str:
    host = host.strip().removeprefix("[").removesuffix("]")
    try:
        address = ipaddress.ip_address(host)
        authority = f"[{address}]" if address.version == 6 else str(address)
    except ValueError:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*", host):
            raise ValueError("Invalid direct host") from None
        authority = host
    if port != (443 if scheme in {"https", "wss"} else 80):
        authority = f"{authority}:{port}"
    return urlunsplit((scheme, authority, "", "", ""))


def _declared_service_plan(
    template: Path,
    variables: dict,
    compose: dict,
    *,
    dist: str,
    version: str,
    app_id: str,
    settings: dict,
    external_drivers: dict | None = None,
) -> tuple[dict, dict, dict, dict]:
    variables, compose = without_profile_services(variables, compose)
    env = {key: value or "" for key, value in dotenv_values(service_template_env_path(template), interpolate=False).items()}
    topology = plan_service_package(
        variables,
        compose,
        dist=dist,
        version=version,
        instance_id=app_id,
        package_paths=frozenset(path.relative_to(template).as_posix() for path in template.glob("versions/*/*.yml")),
        env=env,
    )
    port_settings = _install_port_settings(variables, env)
    service_env = {key: _inline_environment(service) for key, service in compose["services"].items()}
    drivers = json.loads(Path(__file__).with_name("database-types.json").read_text(encoding="utf-8"))
    inputs = plan_service_install_inputs(
        variables,
        drivers,
        load_service_secret_rules(),
        template_names=frozenset(env).union(*(values.keys() for values in service_env.values())),
        parameters={key: value for key, value in settings.items() if key not in port_settings},
        external_drivers=external_drivers or {},
    )
    return topology, port_settings, env, inputs


def _inline_environment(service: dict) -> dict:
    environment = service.get("environment") or {}
    if isinstance(environment, list):
        return dict(item.split("=", 1) if "=" in item else (item, None) for item in environment)
    if not isinstance(environment, dict):
        raise ValueError("Invalid Compose service environment")
    return environment


def _database_binding_url(template: object, values: dict) -> str:
    if not isinstance(template, str) or not template:
        raise ValueError("Missing database connection URL template")
    for legacy, name in (
        ("users[*].user", "user"),
        ("users[*].password", "password"),
        ("host", "host"),
        ("port", "port"),
        ("name", "database"),
    ):
        template = template.replace("${" + legacy + "}", "{" + name + "}")
    host = str(values["host"])
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    url_values = {
        "host": host,
        "port": str(values["port"]),
        **{name: quote(str(values.get(name, "")), safe="") for name in ("user", "password", "database")},
    }
    return re.sub(r"\{([^{}]+)\}", lambda match: url_values[match[1]], template)


def _declared_environment(
    variables: dict,
    topology: dict,
    env: dict,
    inputs: dict,
    settings: dict,
    app_id: str,
    compose: dict,
    external_connections: dict[str, dict],
) -> dict:
    updates = {**topology["version_env"], **{key: settings[key] for key in inputs["parameters"] if key in settings}}
    for name, task in inputs["secrets"].items():
        declaration = task.get("declaration")
        defaults = env
        if declaration:
            inline = _inline_environment(compose["services"][declaration["service"]])
            defaults = env | {
                key: str(value) for key, value in inline.items() if value is not None and not str(value).startswith("$")
            }
        if task["type"] in ("hash", "jwt"):
            source = task["source"]
            source_value = updates.get(source, defaults.get(source))
            if source_value is None:
                raise ValueError(f"Missing secret dependency for {name}")
            if task["type"] == "jwt":
                updates[name] = _sign_jwt(name, defaults.get(name, ""), source, source_value)
            else:
                updates[name] = hashlib.sha256(source_value.encode()).hexdigest()
            continue
        prefix = (
            variables["services"][declaration["service"]]["secrets"][declaration["index"]].get("prefix", "")
            if declaration
            else ""
        )
        if task["type"] == "random_bytes":
            raw = secrets.token_bytes(task["bytes"])
            if task["encoding"] == "hex":
                value = raw.hex()
            else:
                encode = base64.urlsafe_b64encode if task["encoding"] == "base64url" else base64.b64encode
                value = encode(raw).decode("ascii")
                if task.get("padding", True) is False:
                    value = value.rstrip("=")
        else:
            value = "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(task["length"]))
        updates[name] = prefix + value
    base = {"instanceId": app_id, **{f"service.{key}": name for key, name in topology["container_names"].items()}}
    for name, binding in inputs["bindings"].items():
        service_key = binding["service"]
        service = variables["services"][service_key]
        values = dict(base)
        database = inputs["databases"].get(service_key)
        references = set(binding["references"])
        if database and database["type"] == "external":
            connection = external_connections.get(service_key, {})
            values.update(connection, database=connection.get("name", ""))
        elif database:
            local_env = dict(env)
            for key, raw in _inline_environment(compose["services"][service_key]).items():
                if raw is not None:
                    local_env[key] = re.sub(
                        r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", lambda match: updates.get(match[1], env.get(match[1], "")), str(raw)
                    )
            values.update(host=topology["container_names"][service_key], port=str(database["port"]))
            if references.intersection({"database", "url"}) and database["databases"]:
                source = database["databases"][0]
                values["database"] = (
                    source.get("value") if source["source"] == "literal" else (local_env | updates).get(source.get("name"), "")
                )
            if (
                references.intersection({"user", "password", "url"})
                and (account := database["connection"]["account"]) is not None
            ):
                for field in ("user", "password"):
                    if field == "user" and not references.intersection({"user", "url"}):
                        continue
                    if field == "password" and not references.intersection({"password", "url"}):
                        continue
                    source = database["users"][account][field]
                    if source["source"] == "missing":
                        values[field] = ""
                    elif source["source"] == "literal":
                        if "value" in source:
                            values[field] = source["value"]
                        elif database["user_owner"] == "service":
                            values[field] = service["users"][account][field]["value"]
                        else:
                            raise ValueError("Unsupported literal database dictionary account")
                    else:
                        values[field] = updates.get(source["name"], local_env.get(source["name"], ""))
        value = service["bindings"][binding["index"]]["value"]
        if "url" in binding["references"]:
            values["url"] = _database_binding_url(database["url"], values)
        updates[name] = _BINDING_TOKEN.sub(lambda match: values[match[1]] if match[1] else match[0], value)
    return updates


def _external_selection_field(selection: object, field: str, default: object = None) -> object:
    if isinstance(selection, dict):
        return selection.get(field, default)
    return getattr(selection, field, default)


def _external_selection_values(selection: object) -> tuple[str, dict[str, str]]:
    driver = str(_external_selection_field(selection, "driver") or "").strip().lower()
    host = str(_external_selection_field(selection, "host") or "").strip()
    user = str(_external_selection_field(selection, "user") or "").strip()
    password = str(_external_selection_field(selection, "password") or "")
    database = _external_selection_field(selection, "database")
    database_name = str(database).strip() if database is not None else ""
    raw_port = _external_selection_field(selection, "port")
    if not driver or not host or not user or not password:
        raise ValueError("External database connection information is required")
    if "://" in host or any(character.isspace() for character in host):
        raise ValueError("External database host is invalid")
    if not isinstance(raw_port, (int, str)):
        raise ValueError("External database port is invalid")
    try:
        port = int(raw_port)
    except (TypeError, ValueError) as exc:
        raise ValueError("External database port is invalid") from exc
    if not 1 <= port <= 65535:
        raise ValueError("External database port is invalid")
    return driver, {
        "host": host,
        "port": str(port),
        "name": database_name,
        "user": user,
        "password": password,
    }


def _service_binding_references(declaration: dict, service_key: str) -> set[str]:
    references: set[str] = set()
    for binding in _service_objects(declaration, "bindings", service_key):
        value = binding.get("value")
        if isinstance(value, str):
            references.update(
                match[1] for match in _BINDING_TOKEN.finditer(value) if match[1] and not match[0].startswith("$")
            )
    return references


def _prune_removed_service_resources(rendered: dict, removed_definitions: dict[str, dict]) -> None:
    """Remove named volumes and networks used only by a pruned database service."""
    if not removed_definitions:
        return

    def service_volumes(service: dict) -> set[str]:
        names: set[str] = set()
        for entry in service.get("volumes") or []:
            if isinstance(entry, str):
                source = entry.split(":", 1)[0].strip()
                if source and not source.startswith((".", "/", "~", "$")):
                    names.add(source)
            elif isinstance(entry, dict) and entry.get("type", "volume") == "volume":
                volume_source = entry.get("source")
                if isinstance(volume_source, str) and volume_source.strip():
                    names.add(volume_source.strip())
        return names

    def service_networks(service: dict) -> set[str]:
        networks = service.get("networks")
        if isinstance(networks, dict):
            return set(networks)
        if isinstance(networks, list):
            return {item for item in networks if isinstance(item, str)}
        return set()

    removed_volumes: set[str] = set()
    removed_networks: set[str] = set()
    for service in removed_definitions.values():
        removed_volumes.update(service_volumes(service))
        removed_networks.update(service_networks(service))
    remaining_services = rendered.get("services") or {}
    used_volumes: set[str] = set()
    used_networks: set[str] = set()
    for service in remaining_services.values():
        if isinstance(service, dict):
            used_volumes.update(service_volumes(service))
            used_networks.update(service_networks(service))
    volumes = rendered.get("volumes")
    if isinstance(volumes, dict):
        for name in removed_volumes - used_volumes:
            volumes.pop(name, None)
        if not volumes:
            rendered.pop("volumes", None)
    networks = rendered.get("networks")
    if isinstance(networks, dict):
        for name in removed_networks - used_networks - {"default"}:
            networks.pop(name, None)
        if not networks:
            rendered.pop("networks", None)


def _prepare_declared_service(
    template: Path, variables: dict, compose: dict, request: appInstall, app_id: str, runtime: dict | None
) -> dict:
    if request.profile not in (None, EXTERNAL_DATABASE_PROFILE):
        raise ValueError("Installation profiles are not supported by the declared service runtime")
    if request.profile == EXTERNAL_DATABASE_PROFILE and getattr(request, "external_databases", None):
        raise ValueError("Choose either the external database profile or V3 external database selections")
    settings = dict(request.settings or {})
    external_drivers: dict[str, str] = {}
    external_connections: dict[str, dict] = {}
    external_databases = getattr(request, "external_databases", None)
    if external_databases:
        app_name = str(variables.get("name") or Path(template).name)
        if not v3_external_database_allowed(app_name):
            raise ValueError("External database installation is not enabled for this application")
        for service_key, selection in external_databases.items():
            declaration = variables.get("services", {}).get(service_key)
            if not isinstance(declaration, dict):
                raise ValueError(f"Unknown external database service {service_key}")
            provider = next(
                (item for item in _service_objects(declaration, "providers", service_key) if item.get("type") == "external"),
                None,
            )
            driver, connection = _external_selection_values(selection)
            allowed_drivers = provider.get("drivers") if isinstance(provider, dict) else None
            if not isinstance(allowed_drivers, list) or driver not in allowed_drivers:
                raise ValueError(f"Unsupported external database driver for {service_key}")
            if connection["name"] == "" and {"database", "url"} & _service_binding_references(declaration, service_key):
                raise ValueError(f"External database name is required for {service_key}")
            external_drivers[service_key] = driver
            external_connections[service_key] = connection
        settings = {key: value for key, value in settings.items() if key not in EXTERNAL_DATABASE_CONNECTION_SETTING_KEYS}
    elif request.profile == EXTERNAL_DATABASE_PROFILE:
        driver = get_external_database_type(template)
        candidates = [
            key
            for key, declaration in variables["services"].items()
            if any(
                provider.get("type") == "external" and driver in provider.get("drivers", [])
                for provider in _service_objects(declaration, "providers", key)
            )
        ]
        if len(candidates) != 1:
            raise ValueError("The external database request must select a unique provider")
        external_drivers[candidates[0]] = driver
        external_connections[candidates[0]] = external_database_datasource_values(settings)
        settings = {key: value for key, value in settings.items() if key not in EXTERNAL_DATABASE_CONNECTION_SETTING_KEYS}
    topology, port_settings, env, inputs = _declared_service_plan(
        template,
        variables,
        compose,
        dist=request.edition.dist,
        version=request.edition.version,
        app_id=app_id,
        settings=settings,
        external_drivers=external_drivers,
    )
    registry_auth = getattr(request, "registry_auth", None)
    auth_username = (
        (registry_auth.get("username") if isinstance(registry_auth, dict) else getattr(registry_auth, "username", ""))
        if registry_auth
        else ""
    )
    auth_password = (
        (registry_auth.get("password") if isinstance(registry_auth, dict) else getattr(registry_auth, "password", ""))
        if registry_auth
        else ""
    )
    if topology.get("requires_image_auth") and not (str(auth_username or "").strip() and str(auth_password or "")):
        raise CustomException(
            400,
            "Registry Credentials Required",
            "This application image requires a registry username and password.",
            code="REGISTRY_CREDENTIALS_REQUIRED",
        )
    removed = set(inputs["remove_services"])
    rows = {
        f"{row['service']}:{row['container_port']}/{row['protocol']}": (setting, row) for setting, row in port_settings.items()
    }
    web_rows = [row for _, row in rows.values() if _is_web_install_port(row)]
    web_port_keys: list[tuple[str, int, str]] = []
    groups = {group.id: group for group in request.port_groups or []}
    if len(groups) != len(request.port_groups or []) or groups.keys() - rows.keys():
        raise ValueError("Unknown or duplicate port group")
    if request.port_groups is None and request.proxy_enabled and request.domain_names:
        candidates = [group_id for group_id, (_, row) in rows.items() if _is_web_install_port(row)]
        if len(candidates) == 1:
            group_id = candidates[0]
            raw_port = settings.get(rows[group_id][0])
            groups[group_id] = InstallPortGroup(
                id=group_id, mapped_port=raw_port, domains=request.domain_names, primary_domain=request.domain_names[0]
            )
    published: dict[str, list[str]] = {}
    used_domains: set[str] = set()
    routes, route_schemes, route_primaries, port_urls, mapped_ports, occupied = (
        [],
        {},
        {},
        {},
        {},
        set(),
    )
    tls_routes = set()
    port_env_updates: dict[str, str] = {}
    direct_host = request.direct_host
    if not direct_host and not request.proxy_enabled:
        direct_host = request.domain_names[0] if request.domain_names else None
    for group_id, (setting, row) in rows.items():
        group = groups.get(group_id)
        service_key, port, protocol = row["service"], row["container_port"], row["protocol"]
        raw_port = settings.get(setting, group.mapped_port if group else None)
        if service_key in removed:
            if raw_port is not None or (group and (group.mapped_port is not None or group.domains)):
                raise ValueError("Cannot expose a replaced database service")
            continue
        port_variable = row.get("port_variable")
        url = ""
        scheme = next((endpoint["scheme"] for endpoint in row["endpoints"] if endpoint.get("scheme") in URL_SCHEMES), None)
        if raw_port is not None:
            if not re.fullmatch(r"[0-9]{1,5}", str(raw_port)) or not 1 <= int(raw_port) <= 65535:
                raise ValueError("Invalid host port")
            host_port = int(raw_port)
            if port_variable:
                port = host_port
                port_env_updates[port_variable] = str(host_port)
            if (host_port, protocol) in occupied or (group and group.mapped_port != host_port):
                raise ValueError("Duplicate or inconsistent host port")
            occupied.add((host_port, protocol))
            mapped_ports[(service_key, port, protocol)] = str(host_port)
            if row.get("requireDomain") or (row.get("requireHttps") and scheme not in {"https", "wss"}):
                raise ValueError("This service port does not allow direct publication")
            if direct_host:
                url = _direct_service_url(direct_host, host_port, scheme or "http")
            address = urlsplit(url).hostname
            bind = "[::1]:" if address == "::1" else "127.0.0.1:" if address == "127.0.0.1" else ""
            published.setdefault(service_key, []).append(f"{bind}{host_port}:{port}/{protocol}")
        if group and group.domains:
            if (
                not request.proxy_enabled
                or row["scope"] != "public"
                or protocol != "tcp"
                or not scheme
                or group.primary_domain not in group.domains
                or len(set(group.domains)) != len(group.domains)
                or used_domains.intersection(group.domains)
            ):
                raise ValueError("Invalid proxy port group")
            used_domains.update(group.domains)
            secure = row.get("requireHttps") is True
            external_scheme = ("wss" if secure else "ws") if scheme in {"ws", "wss"} else ("https" if secure else "http")
            url = f"{external_scheme}://{group.primary_domain}"
            target = topology["container_names"][service_key]
            routes.append((service_key, group.domains, target, port))
            route_schemes[(target, port)] = "https" if scheme in {"https", "wss"} else "http"
            route_primaries[(target, port)] = group.primary_domain
            if secure:
                tls_routes.add((target, port))
        port_urls[(service_key, port, protocol)] = url
        if _is_web_install_port(row):
            web_port_keys.append((service_key, port, protocol))
    if request.proxy_enabled and (not routes or used_domains != set(request.domain_names or [])):
        raise ValueError("Each proxy domain must belong to exactly one declared HTTP port")
    rendered = render_service_topology(compose, topology, published)
    removed_definitions = {
        service_key: rendered["services"].pop(service_key)
        for service_key in list(removed)
        if service_key in rendered["services"]
    }
    for service in rendered["services"].values():
        dependencies = service.get("depends_on")
        if removed and dependencies:
            remaining = (
                {key: value for key, value in dependencies.items() if key not in removed}
                if isinstance(dependencies, dict)
                else [key for key in dependencies if key not in removed]
            )
            if remaining:
                service["depends_on"] = remaining
            else:
                service.pop("depends_on")
    _prune_removed_service_resources(rendered, removed_definitions)
    updates = _declared_environment(variables, topology, env, inputs, settings, app_id, compose, external_connections)
    updates.update(port_env_updates)
    binding_names = set(updates)
    for service_key, declaration in variables["services"].items():
        if service_key in removed:
            continue
        for port in declaration.get("ports", []):
            port_value = port["port"]
            if isinstance(port_value, str):
                match = re.fullmatch(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", port_value.strip())
                if match and match.group(1) in port_env_updates:
                    port_value = int(port_env_updates[match.group(1)])
            identity = (service_key, port_value, port.get("protocol", "tcp"))
            url = port_urls.get(identity, "")
            has_domain = (
                any(route_service == service_key and route_port == port_value for route_service, _, _, route_port in routes)
                and identity[2] == "tcp"
            )
            if port.get("requireDomain") is True and not has_domain:
                raise CustomException(
                    400,
                    "Domain Required",
                    "A domain is required for this service port.",
                    code="DOMAIN_REQUIRED",
                )
            if port.get("requireDomain") is False and has_domain:
                raise ValueError("This service port does not support domain binding")
            endpoints = port.get("endpoints", [])
            web_port = any(endpoint.get("scheme") in URL_SCHEMES for endpoint in endpoints)
            parsed_url = urlsplit(url)
            matching_scheme = has_domain or any(endpoint.get("scheme") == parsed_url.scheme for endpoint in endpoints)
            values = {
                "url": url if web_port and matching_scheme else "",
                "host": (parsed_url.netloc if web_port else parsed_url.hostname) or "",
                "port": mapped_ports.get(identity, ""),
            }
            for binding in _service_objects(port, "bindings", service_key):
                name = _name(binding.get("name"), "port binding")
                value = binding.get("value")
                if not isinstance(value, str) or name in binding_names:
                    raise ValueError("Unsupported or duplicate port binding")
                binding_names.add(name)
                tokens = [match[1] for match in _BINDING_TOKEN.finditer(value) if not match[0].startswith("$")]
                if any(token not in values for token in tokens):
                    raise ValueError("Unsupported or duplicate port binding")
                if all(values[token] for token in tokens):
                    updates[name] = _BINDING_TOKEN.sub(lambda match: values[match[1]] if match[1] else match[0], value)
    inline_secrets = set()
    project_secrets = set(env)
    for service in rendered["services"].values():
        inline = _inline_environment(service)
        overrides = {}
        for name in inline.keys() & updates.keys():
            if name not in inputs["secrets"]:
                overrides[name] = f"${{{name}}}"
            elif re.match(rf"^\$(?:{name}$|\{{{name}(?:\}}|:?[-+?]))", str(inline[name])):
                project_secrets.add(name)
            else:
                overrides[name] = updates[name].replace("$", "$$")
                inline_secrets.add(name)
        if overrides:
            service["environment"] = inline | overrides
    for name in inline_secrets - project_secrets:
        updates.pop(name)
    rendered.setdefault("networks", {})["default"] = {"name": "websoft9", "external": True}
    if runtime is not None:
        runtime.update(
            environment=updates,
            environment_interpolation=[
                name for name, value in updates.items() if isinstance(value, str) and has_compose_env_reference(value)
            ],
            routes=routes,
            route_schemes=route_schemes,
            route_primary_domains=route_primaries,
            tls_routes=tls_routes,
            requires_image_auth=bool(topology.get("requires_image_auth")),
            image_auth_registry=topology.get("image_auth_registry"),
        )
        if len(web_rows) == 1 and len(web_port_keys) == 1:
            row = web_rows[0]
            key = web_port_keys[0]
            if url := port_urls[key]:
                runtime["service_access"] = {
                    "service": key[0],
                    "forward_host": topology["container_names"][key[0]],
                    "container_port": key[1],
                    "protocol": key[2],
                    "base_url": url,
                    "proxied": any(route[0] == key[0] and route[-1] == key[1] for route in routes),
                    "endpoints": [
                        {"roles": endpoint.get("roles", []), "path": endpoint["path"]}
                        for endpoint in row["endpoints"]
                        if str(endpoint.get("path", "")).startswith("/")
                    ],
                }
    return rendered


def _declares_edition(variables: dict, dist: str, version: str) -> bool:
    return any(
        isinstance(edition, dict)
        and edition.get("dist") == dist
        and isinstance(edition.get("version"), list)
        and version in edition["version"]
        for edition in variables.get("edition", [])
    )


def version_directory(variables: dict, version: str) -> str:
    """Resolve the shared ``versions/<directory>`` used by a declared version."""
    entries = variables.get("versionDirs")
    if entries is None:
        return version
    if not isinstance(entries, list):
        raise ValueError("Invalid versionDirs declaration")
    mapping: dict[str, str] = {}
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {"directory", "versions"}:
            raise ValueError("Invalid versionDirs declaration")
        directory = entry.get("directory")
        versions = entry.get("versions")
        if (
            not isinstance(directory, str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", directory)
            or not isinstance(versions, list)
        ):
            raise ValueError("Invalid versionDirs declaration")
        for item in versions:
            if not isinstance(item, str) or not item or item in mapping:
                raise ValueError("Invalid versionDirs declaration")
            mapping[item] = directory
    for target_directory in mapping.values():
        if target_directory in mapping:
            raise ValueError("Invalid versionDirs declaration")
    return mapping.get(version, version)


def resolve_service_package(directory: Path, dist: str, version: str) -> tuple[Path, dict] | None:
    try:
        variables = json.loads((directory / "variables.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    if not isinstance(variables, dict):
        raise ValueError("Invalid package declaration")
    template = directory
    if "services" not in variables:
        if "access" in variables:
            raise ValueError("The transitional access format is not supported")
        if (directory / "docker-compose.yml").is_file() or "edition" not in variables:
            return None
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", dist) or not _declares_edition(variables, dist, version):
            raise ValueError(f"Unsupported edition: {dist}/{version}")
        template = directory / dist
        child = json.loads((template / "variables.json").read_text(encoding="utf-8"))
        if not isinstance(child, dict) or child.get("name") != variables.get("name") or "services" not in child:
            raise ValueError("Invalid distribution package")
        variables = child
    return _resolve_declared_version(template, variables, dist, version)


def _resolve_declared_version(template: Path, variables: dict, dist: str, version: str) -> tuple[Path, dict]:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", version) or not _declares_edition(variables, dist, version):
        raise ValueError(f"Unsupported edition: {dist}/{version}")
    overrides = variables.get("versionServices", {})
    if not isinstance(overrides, dict):
        raise ValueError("Invalid versionServices declaration")
    version_dir = template / "versions" / version_directory(variables, version)
    if version in overrides:
        if not (version_dir / "docker-compose.yml").is_file() or not (version_dir / ".env").is_file():
            raise ValueError(f"Incomplete version template: {version}")
        variables = {**variables, "services": overrides[version]}
    if any((version_dir / name).is_file() for name in ("docker-compose.yml", "compose.override.yml", ".env")):
        template = version_dir
    return template, variables


def service_template_env_path(template: Path) -> Path:
    env_path = template / ".env"
    return template.parent.parent / ".env" if template.parent.name == "versions" and not env_path.is_file() else env_path


def _merge_service_compose(base: dict, override: dict) -> dict:
    return {
        **base,
        **{
            key: _merge_service_compose(base[key], value)
            if isinstance(value, dict) and isinstance(base.get(key), dict)
            else value
            for key, value in override.items()
        },
    }


def read_service_compose(template: Path) -> dict:
    compose_path = template / "docker-compose.yml"
    if compose_path.is_file() or template.parent.name != "versions":
        compose = yaml.safe_load(compose_path.read_text(encoding="utf-8"))
    else:
        compose = yaml.safe_load((template.parent.parent / "docker-compose.yml").read_text(encoding="utf-8"))
        override_path = template / "compose.override.yml"
        if override_path.is_file():
            override = yaml.safe_load(override_path.read_text(encoding="utf-8"))
            if not isinstance(compose, dict) or not isinstance(override, dict):
                raise ValueError("Invalid Compose version override")
            compose = _merge_service_compose(compose, override)
    if not isinstance(compose, dict):
        raise ValueError("Invalid Compose document")
    return compose


def copy_service_template(template: Path, variables: dict, version: str, destination: Path) -> None:
    base = template.parent.parent if template.parent.name == "versions" else template
    if base != template and version not in variables.get("versionServices", {}):
        shutil.copytree(
            base,
            destination,
            dirs_exist_ok=True,
            ignore=lambda directory, names: {"versions"} if Path(directory) == base else set(),
        )
    shutil.copytree(
        template,
        destination,
        dirs_exist_ok=True,
        ignore=lambda directory, names: {"versions"} if Path(directory) == template else set(),
    )
    effective = dict(variables)
    effective.pop("versionServices", None)
    effective.pop("versionDirs", None)
    (destination / "variables.json").write_text(json.dumps(effective), encoding="utf-8")


def prepare_service_package(directory: str, request: appInstall, app_id: str, *, runtime: dict | None = None) -> dict | None:
    try:
        resolved = resolve_service_package(Path(directory), request.edition.dist, request.edition.version)
        if resolved is None:
            return None
        template, variables = resolved
        if request.app_name != variables.get("name"):
            raise ValueError("Package name does not match installation request")
        compose = read_service_compose(template)
        variables, compose = without_profile_services(variables, compose)
        rendered = _prepare_declared_service(template, variables, compose, request, app_id, runtime)
        if runtime is not None:
            runtime["template_path"] = template
            runtime["variables"] = variables
        return rendered
    except (ValueError, KeyError, TypeError, OSError, yaml.YAMLError) as exc:
        raise CustomException(
            409,
            "Install Not Available",
            "Unsupported services package or installation settings.",
            code="PACKAGE_UNSUPPORTED",
        ) from exc


def service_purpose(declaration: dict) -> str | None:
    purpose = declaration.get("purpose")
    if isinstance(purpose, str) and purpose.strip():
        return purpose.strip()
    providers = declaration.get("providers")
    if isinstance(providers, list) and any(
        isinstance(provider, dict) and isinstance(provider.get("driver"), str) and provider["driver"].strip()
        for provider in providers
    ):
        return "database"
    return None


def service_install_inventory(variables: dict) -> list[dict]:
    services = variables.get("services")
    if not isinstance(services, dict):
        return []
    drivers = json.loads(Path(__file__).with_name("database-types.json").read_text(encoding="utf-8"))
    inventory = []
    for name, declaration in services.items():
        if isinstance(declaration, dict) and "profile" in declaration:
            continue
        if not isinstance(declaration, dict) or declaration.get("scope") not in ("public", "internal", "none"):
            raise ValueError("Invalid service declaration")
        ports = _service_objects(declaration, "ports", name)
        if not ports:
            database_ports = dict.fromkeys(
                drivers.get(provider.get("driver"), {}).get("port")
                for provider in _service_objects(declaration, "providers", name)
                if provider.get("type") == "internal" and isinstance(provider.get("driver"), str)
            )
            ports = [{"port": number} for number in database_ports] or [{}]
        purpose = service_purpose(declaration)
        for port in ports:
            inventory.append(
                {
                    "service": name,
                    "scope": declaration["scope"],
                    "container_port": port.get("port"),
                    "protocol": port.get("protocol", "tcp"),
                    "public": port.get("public", False),
                    **({"purpose": purpose} if purpose else {}),
                    **({"usage": port["usage"]} if isinstance(port.get("usage"), str) else {}),
                    **{key: port[key] for key in ("requireDomain", "requireHttps") if key in port},
                    "endpoints": [
                        {key: endpoint[key] for key in ("roles", "scheme", "path") if key in endpoint}
                        for endpoint in _service_objects(port, "endpoints", name)
                    ],
                }
            )
    return inventory


def _is_web_install_port(row: dict) -> bool:
    return (
        row["scope"] == "public"
        and row["protocol"] == "tcp"
        and any(endpoint.get("scheme") in URL_SCHEMES for endpoint in row["endpoints"])
    )


def _resolve_install_port(value: object, env: dict[str, str] | None = None) -> int | None:
    if type(value) is int:
        return value if 1 <= value <= 65535 else None
    if not isinstance(value, str):
        return None
    match = re.fullmatch(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", value.strip())
    if match is None:
        return None
    raw = str((env or {}).get(match.group(1), "")).strip()
    if re.fullmatch(r"[0-9]{1,5}", raw):
        number = int(raw)
        if 1 <= number <= 65535:
            return number
    return None


def _install_port_settings(variables: dict, env: dict[str, str] | None = None) -> dict[str, dict]:
    inventory = service_install_inventory(variables)
    single_web = sum(_is_web_install_port(row) for row in inventory) == 1
    settings = {}
    for row in inventory:
        raw_port = row["container_port"]
        port = _resolve_install_port(raw_port, env)
        if row["scope"] == "none" or port is None or not 1 <= port <= 65535 or row["protocol"] not in ("tcp", "udp"):
            continue
        port_variable = None
        if isinstance(raw_port, str):
            match = re.fullmatch(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", raw_port.strip())
            port_variable = match.group(1) if match else None
        resolved_row = {**row, "container_port": port, **({"port_variable": port_variable} if port_variable else {})}
        name, protocol = row["service"], row["protocol"]
        if single_web and _is_web_install_port(resolved_row):
            setting = "W9_HTTP_PORT_SET"
        else:
            setting = f"W9_{name}_{port}_{protocol}_PORT_SET"
        settings[setting] = resolved_row
    return settings


def service_external_database_options(variables: dict) -> list[dict]:
    """Expose V3 external database choices only for the enabled application allowlist."""
    app_name = str(variables.get("name") or "").strip()
    if not v3_external_database_allowed(app_name):
        return []
    services = variables.get("services")
    if not isinstance(services, dict):
        return []
    try:
        database_types = json.loads(Path(__file__).with_name("database-types.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        database_types = {}
    options: list[dict] = []
    for service_key, declaration in services.items():
        if not isinstance(declaration, dict):
            continue
        providers = _service_objects(declaration, "providers", service_key)
        external = next((item for item in providers if item.get("type") == "external"), None)
        if external is None:
            continue
        raw_drivers = external.get("drivers")
        drivers = []
        if isinstance(raw_drivers, list):
            for raw_driver in raw_drivers:
                if not isinstance(raw_driver, str) or not raw_driver.strip():
                    continue
                driver = raw_driver.strip().lower()
                port = database_types.get(driver, {}).get("port") if isinstance(database_types.get(driver), dict) else None
                drivers.append({"driver": driver, **({"default_port": port} if type(port) is int else {})})
        if not drivers:
            continue
        internal = next((item for item in providers if item.get("type") == "internal"), None)
        option: dict = {
            "service": service_key,
            "internal_driver": internal.get("driver") if isinstance(internal, dict) else None,
            "external_only": internal is None,
            "drivers": drivers,
            "database_required": bool({"database", "url"} & _service_binding_references(declaration, service_key)),
        }
        note = declaration.get("note")
        if isinstance(note, str) and note.strip():
            option["note"] = note.strip()
        options.append(option)
    return options


def _service_install_entry(
    variables: dict,
    directory: Path,
    *,
    dist: str,
    version: str,
) -> tuple[dict | None, str | None]:
    try:
        compose = read_service_compose(directory)
        variables, compose = without_profile_services(variables, compose)
        inventory = service_install_inventory(variables)
        topology, port_settings, _, _ = _declared_service_plan(
            directory,
            variables,
            compose,
            dist=dist,
            version=version,
            app_id="preview",
            settings={},
        )
        primary = topology["primary_service"]
        first_port = next((row for row in port_settings.values() if row["service"] == primary), None)
        preview = service_preview_fields(variables)
        entry = {
            "declared": True,
            "service": primary,
            "container_port": first_port["container_port"] if first_port else None,
            "protocol": first_port["protocol"] if first_port else None,
            "role": (first_port["endpoints"][0].get("roles") or ["web"])[0]
            if first_port and first_port["endpoints"]
            else None,
            "ports": [{**row, "setting": setting} for setting, row in port_settings.items()],
            "inventory": inventory,
            "default_scheme": preview.get("default_scheme") or "http",
            "requires_image_auth": bool(topology.get("requires_image_auth")),
        }
        if topology.get("image_auth_registry"):
            entry["image_auth_registry"] = topology["image_auth_registry"]
        database_options = service_external_database_options(variables)
        if database_options:
            entry["database_options"] = database_options
        return entry, None
    except (ValueError, KeyError, TypeError, OSError, StopIteration, yaml.YAMLError) as exc:
        message = str(exc)
        logger.warning(f"App Store package {directory.name} ({dist}/{version}) cannot be installed: {message}")
        return None, "unsupported_package"


def service_install_fields(variables: dict, directory: Path, *, dist: str | None = None, version: str | None = None) -> dict:
    if "services" not in variables:
        return {}
    if dist is None or version is None:
        edition = next(
            (item for item in variables.get("edition", []) if item.get("dist") == "community" and item.get("version")),
            None,
        )
        if edition is None:
            return {"service_install": None}
        dist, version = edition["dist"], edition["version"][0]
    try:
        template, effective = _resolve_declared_version(directory, variables, dist, version)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        logger.warning(f"App Store package {directory.name} ({dist}/{version}) cannot be installed: {exc}")
        return {"service_install": None}
    entry, _ = _service_install_entry(effective, template, dist=dist, version=version)
    return {"service_install": entry}


def service_catalog_fields(variables: dict, directory: Path) -> dict:
    if "services" not in variables and (directory / "docker-compose.yml").is_file():
        return {}
    versions: dict[str, dict[str, dict | None]] = {}
    previews = []
    errors: dict[str, dict[str, str]] = {}
    for edition in variables.get("edition", []):
        dist = edition["dist"]
        for version in edition["version"]:
            try:
                resolved = resolve_service_package(directory, dist, version)
                if resolved is None:
                    raise ValueError("Missing service package declaration")
                template, effective = resolved
            except (ValueError, KeyError, TypeError, OSError) as exc:
                logger.warning(f"App Store package {directory.name} ({dist}/{version}) cannot be resolved: {exc}")
                versions.setdefault(dist, {})[version] = None
                errors.setdefault(dist, {})[version] = "unsupported_package"
                continue
            with suppress(ValueError, OSError, yaml.YAMLError):
                effective, _ = without_profile_services(effective, read_service_compose(template))
            previews.append(service_preview_fields(effective))
            entry, error = _service_install_entry(effective, template, dist=dist, version=version)
            versions.setdefault(dist, {})[version] = entry
            if error:
                errors.setdefault(dist, {})[version] = error
    if not versions:
        return {}
    result = {
        "service_install_versions": versions,
        "package_revision": service_package_revision(directory),
        "is_web_app": any(preview.get("is_web_app") for preview in previews),
        "default_scheme": next(
            (preview.get("default_scheme") for preview in previews if preview.get("is_web_app")),
            previews[0].get("default_scheme") if previews else "http",
        )
        or "http",
    }
    if errors:
        result["service_install_errors"] = errors
    return result


def service_package_revision(directory: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(directory.rglob("*")):
        if path.is_file():
            digest.update(path.relative_to(directory).as_posix().encode("utf-8"))
            digest.update(b"\0")
            with path.open("rb") as source:
                digest.update(hashlib.file_digest(source, "sha256").digest())
    return digest.hexdigest()


def service_preview_fields(variables: dict) -> dict:
    if "services" not in variables:
        return {}
    services = variables["services"]
    if not isinstance(services, dict) or not services or LEGACY_FIELDS.intersection(variables):
        raise ValueError("Invalid services package declaration")

    default_scheme = None
    for service in services.values():
        if isinstance(service, dict) and "profile" in service:
            continue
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
