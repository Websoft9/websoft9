import asyncio
import base64
import io
import json
import posixpath
import re
import shlex
import tarfile
from contextlib import suppress
from datetime import datetime, timezone
from ipaddress import ip_address
from typing import Any, Literal, Optional, TypedDict
from urllib.parse import urlsplit

import yaml
from dotenv import dotenv_values

from src.core.exception import CustomException
from src.core.logger import logger
from src.schemas.appAccess import (
    AppAccessCandidate,
    AppAccessOverviewResponse,
    AppAccessProfile,
    AppCliCommand,
    AppCredentialDescriptor,
    AppCredentialResult,
    AppServiceAccessEntry,
    AppServiceAccessGroup,
)
from src.services.access_port_update import PortChange, list_published_ports, rewrite_group_ports
from src.services.app_database_manager import AppDatabaseManager
from src.services.app_manager import AppManger
from src.services.gitea_manager import GiteaManager
from src.services.installed_app_state import (
    InstalledAppSnapshot,
    is_declared_template,
    load_installed_app_snapshot,
    read_installed_env,
)
from src.services.port_claims import expand_port_claim
from src.services.portainer_manager import PortainerManager
from src.services.proxy_manager import ProxyManager
from src.services.service_package import add_compose_port_mapping, public_endpoint_ports, service_purpose

ACCESS_PROFILE_PATH = "src/.websoft9/access-profile.json"
MAX_CREDENTIAL_FILE_BYTES = 65536
MAX_CREDENTIAL_LOG_BYTES = 2 * 1024 * 1024
MAX_CREDENTIAL_LOG_LINES = 500
MAX_CLI_OUTPUT_BYTES = 128 * 1024
ACCESS_ROLE_PATTERN = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
DATABASE_DRIVER_PORTS = {
    "mysql": 3306,
    "mariadb": 3306,
    "postgres": 5432,
    "postgresql": 5432,
    "mongodb": 27017,
    "redis": 6379,
}
DATA_SERVICE_PURPOSES = {
    "relational-database",
    "document-database",
    "graph-database",
    "vector-database",
    "time-series-database",
    "analytical-database",
    "multi-model-database",
    "in-memory-data-store",
    "event-streaming",
    "message-broker",
    "search",
}


def _primary_domain_from_host(host: dict | None) -> str | None:
    if not isinstance(host, dict):
        return None
    meta = host.get("meta")
    if isinstance(meta, str):
        try:
            meta = json.loads(meta)
        except (TypeError, ValueError):
            meta = None
    if not isinstance(meta, dict):
        return None
    namespace = meta.get("websoft9")
    if not isinstance(namespace, dict):
        return None
    domain = namespace.get("primary_domain")
    if not isinstance(domain, str) or not domain.strip():
        return None
    domain = domain.strip()
    return domain if domain in (host.get("domain_names") or []) else None


def _access_roles(endpoint: Any) -> list[str]:
    """Return the declared roles of one endpoint as safe, de-duplicated tokens."""
    if not isinstance(endpoint, dict) or not isinstance(endpoint.get("roles"), list):
        return []
    return list(
        dict.fromkeys(role for role in endpoint["roles"] if isinstance(role, str) and ACCESS_ROLE_PATTERN.fullmatch(role))
    )


class _ServiceProxySettings(TypedDict):
    domain_names: list[str]
    forward_host: str
    forward_port: int
    forward_scheme: str
    certificate_id: int | None
    ssl_forced: bool


class AppAccessManager:
    _active_template_snapshot: InstalledAppSnapshot | None = None

    def _read_template(self, app_id: str) -> dict:
        snapshot = self._active_template_snapshot
        if snapshot is not None and snapshot.app_id == app_id:
            return snapshot.template
        try:
            raw = GiteaManager().get_file_raw_from_repo(app_id, "variables.json")
            template = json.loads(raw) if raw else {}
            return template if isinstance(template, dict) else {}
        except Exception:
            return {}

    def _read_nginx_proxy_config(self, app_id: str) -> str:
        try:
            content = GiteaManager().get_file_raw_from_repo(app_id, "src/nginx-proxy.conf")
        except Exception as exc:
            logger.warning(f"Unable to read nginx proxy config for {app_id}: {exc}")
            return ""
        return content if isinstance(content, str) else ""

    def get_access_overview(
        self, app_id: str, endpoint_id: int | None = None, *, public_host: str | None = None
    ) -> AppAccessOverviewResponse:
        snapshot = load_installed_app_snapshot(app_id, repository_factory=GiteaManager)
        manager = AppManger()
        proxy_manager = None
        proxy_hosts_all = None
        try:
            proxy_manager = ProxyManager()
            proxy_hosts_all = proxy_manager.get_proxy_hosts() or []
        except Exception:
            proxy_manager = None
            proxy_hosts_all = []
        app = manager.get_app_by_id(
            app_id,
            endpoint_id,
            include_volumes=False,
            snapshot=snapshot,
            proxy_hosts=proxy_hosts_all,
        )
        self._active_template_snapshot = snapshot
        try:
            template = self._read_template(app_id)
        finally:
            self._active_template_snapshot = None
        profile = self._resolve_profile(app_id, app, template, snapshot)
        candidates = self._build_candidates(app.containers or [])
        declared_services = template.get("services")
        declarations = declared_services if isinstance(declared_services, dict) else {}
        file_env = read_installed_env(app_id, snapshot)
        env = {**file_env, **(getattr(app, "env", None) or {})}
        database_like_keys = self._database_like_port_keys(template, env)
        services = AppDatabaseManager()._compose_services(app_id, snapshot) if declarations else {}
        runtime_services = self._services_from_containers(app.containers or [])
        targets: dict[str, str | None] = {}
        for name in declarations:
            targets[name] = runtime_services.get(name, {}).get("container_name") or (services.get(name) or {}).get(
                "container_name"
            )
        for name, info in runtime_services.items():
            targets.setdefault(name, info.get("container_name"))
        for name, info in services.items():
            if isinstance(info, dict):
                targets.setdefault(name, info.get("container_name"))
        web_targets = set()
        for name, declaration in declarations.items():
            target = targets.get(name)
            if not target or not isinstance(declaration, dict):
                continue
            for port in declaration.get("ports") or []:
                if not isinstance(port, dict):
                    continue
                endpoints = [
                    endpoint
                    for endpoint in port.get("endpoints") or []
                    if isinstance(endpoint, dict) and isinstance(endpoint.get("scheme"), str) and endpoint["scheme"].strip()
                ]
                if port.get("protocol", "tcp") == "tcp" and any(
                    endpoint.get("scheme") in ("http", "https", "ws", "wss") for endpoint in endpoints
                ):
                    web_targets.add(target)
        # A database-only instance has no proxy target, so asking Nginx Proxy Manager for
        # certificates only adds latency to the panel.
        proxy_hosts = (
            self._get_proxy_hosts(app_id, profile, web_targets, proxy_manager, proxy_hosts_all)
            if web_targets
            else self._get_proxy_hosts(app_id, profile, None, proxy_manager, proxy_hosts_all)
            if profile.enabled
            else []
        )
        certificates = (
            proxy_manager.get_all_certificates() or []
            if proxy_manager is not None and (profile.enabled or web_targets)
            else []
        )
        has_inner_certificate = any(
            isinstance(cert, dict) and cert.get("nice_name") == "websoft9-inner" for cert in certificates
        )
        if (
            profile.enabled
            and proxy_manager is not None
            and not has_inner_certificate
            and hasattr(proxy_manager, "ensure_inner_certificate")
        ):
            try:
                inner_cert = proxy_manager.ensure_inner_certificate()
                if isinstance(inner_cert, dict) and inner_cert.get("id"):
                    certificates = [*certificates, inner_cert]
            except Exception:
                pass
        credential_rules, _ = self._credential_rules(app_id, app, template)
        login_help = self._login_help(app_id, template)
        cli_commands = self._cli_commands(app_id, app, template)
        service_groups: list[AppServiceAccessGroup] = []
        compose_loaded = bool(services)
        if declarations:
            for name, declaration in declarations.items():
                if not isinstance(declaration, dict):
                    continue
                if compose_loaded and name not in services and name not in runtime_services:
                    continue
                target = targets.get(name)
                declared_ports = declaration.get("ports")
                ports = declared_ports if isinstance(declared_ports, list) else []
                added = False
                for port in ports:
                    if not isinstance(port, dict):
                        continue
                    protocol = port.get("protocol", "tcp")
                    if protocol not in ("tcp", "udp"):
                        continue
                    number = self._resolve_declared_port(port.get("port"), env)
                    if number is None:
                        continue
                    endpoints = [
                        endpoint
                        for endpoint in port.get("endpoints") or []
                        if isinstance(endpoint, dict)
                        and isinstance(endpoint.get("scheme"), str)
                        and endpoint["scheme"].strip()
                    ]
                    key = (name, number, protocol)
                    service_groups.append(
                        self._declared_port_group(
                            name,
                            {**port, "port": number},
                            endpoints,
                            services.get(name),
                            target,
                            app.containers or [],
                            proxy_hosts=proxy_hosts,
                            public_host=public_host,
                            env=env,
                            database_like=key in database_like_keys,
                        )
                    )
                    added = True
                if not added:
                    number, protocol = self._supplementary_port(declaration)
                    running_service = any(
                        (container.get("Labels") or {}).get("com.docker.compose.service") == name
                        for container in (app.containers or [])
                    )
                    if (
                        isinstance(number, int)
                        and protocol in ("tcp", "udp")
                        and self._internal_database_driver(declaration)
                        and (services.get(name) is not None or running_service)
                    ):
                        service_groups.append(
                            self._declared_port_group(
                                name,
                                {"port": number, "protocol": protocol},
                                [],
                                services.get(name),
                                target,
                                app.containers or [],
                                proxy_hosts=proxy_hosts,
                                public_host=public_host,
                                env=env,
                                database_like=False,
                            )
                        )
        elif services:
            service_groups.extend(self._supplementary_service_groups(services, set(), candidates, declarations))

        purposes, usages = self._declared_access_descriptions(declarations, env)
        for group in service_groups:
            if group.container_port is not None:
                group.usage = usages.get(
                    (group.service, group.container_port, group.protocol)
                ) or self._internal_database_driver(declarations.get(group.service))
            group.database_like = (group.service, group.container_port, group.protocol) in database_like_keys

        return AppAccessOverviewResponse(
            app_id=app_id,
            app_dist=app.app_dist,
            requires_definition=bool(app.app_dist == "compose" and profile.source == "unknown"),
            profile=profile,
            candidates=candidates,
            proxy_hosts=[ProxyManager.to_proxy_host_response(host) for host in proxy_hosts],
            service_entries=[entry for group in service_groups for entry in group.entries],
            service_groups=service_groups,
            service_purposes=purposes,
            certificates=certificates,
            credentials=[
                AppCredentialDescriptor(
                    field=field,
                    source=rule["source"],
                    kind=rule.get("kind", "login"),
                    note=rule.get("note") if isinstance(rule.get("note"), str) else None,
                    roles=list(rule.get("roles") or []),
                )
                for field, rule in credential_rules.items()
            ],
            cli_commands=[AppCliCommand(**command) for command in cli_commands],
            credential_login_help=login_help,
        )

    @staticmethod
    def _resolve_declared_port(number: Any, env: dict) -> int | None:
        if isinstance(number, str):
            value = str(env.get(number[2:-1], ""))
            return int(value) if re.fullmatch(r"[0-9]{1,5}", value) and 1 <= int(value) <= 65535 else None
        return number if type(number) is int else None

    @classmethod
    def _declared_access_descriptions(cls, declarations: dict, env: dict) -> tuple[dict, dict]:
        purposes, usages = {}, {}
        for name, declaration in declarations.items():
            if not isinstance(declaration, dict):
                continue
            if purpose := service_purpose(declaration):
                purposes[name] = purpose
            for port in declaration.get("ports") or []:
                if not isinstance(port, dict) or not isinstance(port.get("usage"), str):
                    continue
                number = cls._resolve_declared_port(port.get("port"), env)
                if number is not None:
                    usages[name, number, port.get("protocol", "tcp")] = port["usage"]
        return purposes, usages

    @staticmethod
    def _services_from_containers(containers: list[dict[str, Any]]) -> dict[str, dict]:
        """Rebuild the relevant compose service map from running container labels."""
        services: dict[str, dict] = {}
        for container in containers:
            service = (container.get("Labels") or {}).get("com.docker.compose.service")
            name = (container.get("Names") or [""])[0].lstrip("/")
            if isinstance(service, str) and service and name:
                services[service] = {"container_name": name}
        return services

    @classmethod
    def _declared_domain_capability(
        cls,
        declaration: dict,
        endpoints: list[dict],
        port: int | None,
        protocol: str,
        target: str | None,
        containers: list[dict[str, Any]],
    ) -> tuple[bool, Optional[Literal["http", "https"]]]:
        container = next((item for item in containers if target and cls._get_container_name(item) == target), {})
        networks = (container.get("NetworkSettings") or {}).get("Networks") or {}
        on_platform_network = "websoft9" in networks if container else True
        web_endpoints = [
            endpoint
            for endpoint in endpoints
            if isinstance(endpoint, dict) and endpoint.get("scheme") in ("http", "https", "ws", "wss")
        ]
        can_bind_domain = bool(
            protocol == "tcp"
            and web_endpoints
            and port
            and on_platform_network
            and declaration.get("requireDomain") is not False
            and not declaration.get("requireHttps")
        )
        domain_scheme: Literal["http", "https"] | None = (
            ("https" if web_endpoints[0].get("scheme") in ("https", "wss") else "http") if can_bind_domain else None
        )
        return can_bind_domain, domain_scheme

    @classmethod
    def _apply_declared_domain_fields(
        cls,
        group: AppServiceAccessGroup,
        declaration: dict,
        endpoints: list[dict],
        target: str | None,
        containers: list[dict[str, Any]],
    ) -> None:
        can_bind_domain, domain_scheme = cls._declared_domain_capability(
            declaration,
            endpoints,
            group.container_port,
            group.protocol,
            target,
            containers,
        )
        group.domain_scheme = domain_scheme
        group.domain_updates_environment = bool(declaration.get("bindings"))
        group.can_set_primary_domain = can_bind_domain
        if isinstance(declaration.get("usage"), str):
            group.usage = declaration["usage"]

    @staticmethod
    def _database_like_port_keys(template: dict, env: dict) -> set[tuple[str, int, str]]:
        declared_services = template.get("services")
        declarations = declared_services if isinstance(declared_services, dict) else {}
        grouped: dict[tuple[str, int, str], list[dict]] = {}
        for name, port, endpoints in public_endpoint_ports(template):
            number = AppAccessManager._resolve_declared_port(port["port"], env)
            if number is None:
                continue
            key = (name, number, port.get("protocol", "tcp"))
            grouped.setdefault(key, []).extend(endpoints)
        if len(grouped) != 1:
            return set()
        key, endpoints = next(iter(grouped.items()))
        if len(endpoints) != 1:
            return set()
        if len({role for endpoint in endpoints for role in _access_roles(endpoint)}) != 1:
            return set()
        declaration = declarations.get(key[0])
        if not isinstance(declaration, dict):
            return set()
        purpose = declaration.get("purpose")
        return {key} if isinstance(purpose, str) and purpose in DATA_SERVICE_PURPOSES else set()

    @classmethod
    def _declared_port_group(
        cls,
        name: str,
        declaration: dict,
        endpoints: list[dict],
        service: Any,
        target: str | None,
        containers: list[dict[str, Any]],
        *,
        proxy_hosts: list[dict] | None = None,
        public_host: str | None = None,
        env: dict | None = None,
        database_like: bool = False,
    ) -> AppServiceAccessGroup:
        port, protocol = declaration["port"], declaration.get("protocol", "tcp")
        container = next((item for item in containers if target and cls._get_container_name(item) == target), {})
        running = container.get("State") == "running"
        mapped_port = next(
            (
                mapping["PublicPort"]
                for mapping in (container.get("Ports") or [])
                if running
                if mapping.get("PrivatePort") == port
                and mapping.get("Type", "tcp") == protocol
                and isinstance(mapping.get("PublicPort"), int)
            ),
            None,
        )
        networks = (container.get("NetworkSettings") or {}).get("Networks") or {}
        on_platform_network = "websoft9" in networks if container else True
        configured_port = cls._configured_service_port(service, port, protocol)
        direct_port = mapped_port if mapped_port is not None else configured_port if not running else None
        web_endpoints = [endpoint for endpoint in endpoints if endpoint.get("scheme") in ("http", "https", "ws", "wss")]
        can_bind_domain, domain_scheme = cls._declared_domain_capability(
            declaration,
            endpoints,
            port,
            protocol,
            target,
            containers,
        )
        hosts = (
            [
                host
                for host in proxy_hosts or []
                if host.get("forward_host") == target and host.get("forward_port") == port and host.get("domain_names")
            ]
            if web_endpoints and protocol == "tcp" and target and port
            else []
        )
        hosts.sort(key=lambda host: int(host.get("proxy_id") or host.get("id") or 0))
        domain_hosts = [(domain, host) for host in hosts if host.get("enabled", True) for domain in host["domain_names"]]
        primary_domain, primary_host = None, None
        for host in hosts:
            if not host.get("enabled", True):
                continue
            marked = _primary_domain_from_host(host)
            if marked:
                primary_domain, primary_host = marked, host
                break
        if primary_domain is None:
            for domain, host in domain_hosts:
                scheme = "https" if host.get("certificate_id") or host.get("certificate") else "http"
                if any(
                    (env or {}).get(binding.get("name"))
                    == expression.replace("{url}", f"{scheme}://{domain}").replace("{host}", domain)
                    for binding in declaration.get("bindings", [])
                    if isinstance(binding, dict)
                    and isinstance(expression := binding.get("value"), str)
                    and ("{url}" in expression or "{host}" in expression)
                ):
                    primary_domain, primary_host = domain, host
                    break
        if primary_domain is None and len(domain_hosts) == 1:
            primary_domain, primary_host = domain_hosts[0]
        entries = cls._declared_service_entries(
            declaration,
            endpoints,
            protocol=protocol,
            direct_port=direct_port,
            primary_domain=primary_domain,
            primary_host=primary_host,
            hosts=hosts,
            public_host=public_host,
        )
        return AppServiceAccessGroup(
            service=name,
            forward_host=target,
            container_port=port,
            protocol=protocol,
            mapped_port=mapped_port,
            usage=declaration.get("usage") if isinstance(declaration.get("usage"), str) else None,
            domain_scheme=domain_scheme,
            domain_updates_environment=bool(declaration.get("bindings")),
            can_set_primary_domain=can_bind_domain,
            configured_port=configured_port,
            external_address=(cls._external_address(public_host, direct_port) if database_like or not web_endpoints else None),
            internal_address=(
                f"{target}:{port}"
                if port is not None
                and on_platform_network
                and (database_like or not web_endpoints or running or configured_port is None)
                else None
            ),
            database_like=database_like,
            schemes=list(
                dict.fromkeys(
                    endpoint["scheme"]
                    for endpoint in endpoints
                    if isinstance(endpoint.get("scheme"), str) and endpoint["scheme"].strip()
                )
            ),
            roles=list(dict.fromkeys(role for endpoint in endpoints for role in _access_roles(endpoint))),
            entries=entries,
            bindings=[ProxyManager.to_proxy_host_response(host) for host in hosts],
            primary_domain=primary_domain,
        )

    @classmethod
    def _declared_service_entries(
        cls,
        declaration: dict,
        endpoints: list[dict],
        *,
        protocol: str,
        direct_port: int | None,
        primary_domain: str | None,
        primary_host: dict | None,
        hosts: list[dict],
        public_host: str | None,
    ) -> list[AppServiceAccessEntry]:
        web_endpoints = [endpoint for endpoint in endpoints if endpoint.get("scheme") in ("http", "https", "ws", "wss")]
        direct_ip = None
        if (
            primary_domain
            and direct_port is not None
            and not (declaration.get("requireDomain") or declaration.get("requireHttps"))
        ):
            with suppress(ValueError):
                direct_ip = ip_address(public_host or "")
        entries = []
        for endpoint in web_endpoints:
            scheme = endpoint["scheme"]
            if primary_domain:
                secure = bool((primary_host or {}).get("certificate_id") or (primary_host or {}).get("certificate"))
                if declaration.get("requireHttps") and not secure:
                    continue
                public_scheme = ("wss" if secure else "ws") if scheme in ("ws", "wss") else ("https" if secure else "http")
                base = f"{public_scheme}://{primary_domain}"
            else:
                if (
                    protocol != "tcp"
                    or direct_port is None
                    or not public_host
                    or declaration.get("requireDomain")
                    or (declaration.get("requireHttps") and scheme not in ("https", "wss"))
                ):
                    continue
                host = f"[{public_host}]" if ":" in public_host else public_host
                base = f"{endpoint['scheme']}://{host}:{direct_port}"
            endpoint_entries = cls._service_entries(
                {
                    "service_access": {
                        "base_url": base,
                        "proxied": bool(hosts),
                        "endpoints": [{"path": "/", **endpoint}],
                    }
                },
                hosts,
            )
            if direct_ip is not None:
                host = f"[{direct_ip}]" if direct_ip.version == 6 else str(direct_ip)
                direct_base = f"{endpoint['scheme']}://{host}:{direct_port}"
                for entry in endpoint_entries:
                    entry.direct_url = direct_base + endpoint.get("path", "/")
            entries.extend(endpoint_entries)
        return entries

    @staticmethod
    def _external_address(public_host: str | None, port: int | None) -> str | None:
        host = str(public_host or "").strip()
        if not host or port is None:
            return None
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        return f"{host}:{port}"

    @staticmethod
    def _configured_service_port(service: Any, port: int | None, protocol: str = "tcp") -> int | None:
        if not isinstance(service, dict) or port is None:
            return None
        for mapping in service.get("ports") or []:
            if (
                isinstance(mapping, dict)
                and mapping.get("protocol", "tcp") == protocol
                and str(mapping.get("target")) == str(port)
            ):
                published = str(mapping.get("published", ""))
                if published.isdecimal() and 1 <= int(published) <= 65535:
                    return int(published)
            if isinstance(mapping, str):
                match = re.fullmatch(r"(?:.*:)?([0-9]+):([0-9]+)(?:/(tcp|udp))?", mapping)
                if match and (match[3] or "tcp") == protocol and int(match[2]) == port and 1 <= int(match[1]) <= 65535:
                    return int(match[1])
        return None

    @staticmethod
    def _supplementary_service_groups(
        services: dict, excluded_services: set[str], candidates: list[AppAccessCandidate], declarations: dict | None = None
    ) -> list[AppServiceAccessGroup]:
        groups = []
        declared_services = declarations if isinstance(declarations, dict) else {}
        for name in declared_services or services:
            service = services.get(name)
            declaration = declared_services.get(name)
            if name in excluded_services or not isinstance(service, dict):
                continue
            target = service.get("container_name")
            port, protocol = AppAccessManager._supplementary_port(declaration)
            if port is None:
                port = next((candidate.forward_port for candidate in candidates if candidate.container_name == target), None)
            if port is None:
                continue
            mapped_port = next(
                (
                    int(published)
                    for candidate in candidates
                    if candidate.container_name == target and candidate.forward_port == port
                    for mapping in candidate.published_ports
                    for published, _, private in [mapping.partition(":")]
                    if private == str(port)
                ),
                None,
            )
            groups.append(
                AppServiceAccessGroup(
                    service=name,
                    container_port=port,
                    protocol=protocol,
                    mapped_port=mapped_port,
                    configured_port=AppAccessManager._configured_service_port(service, port, protocol),
                    roles=[],
                    entries=[],
                    bindings=[],
                )
            )
        return groups

    @staticmethod
    def _supplementary_port(declared: Any) -> tuple[int | None, str]:
        """Read the port a supplementary service declares, falling back to its database driver default."""
        declaration = declared if isinstance(declared, dict) else {}
        ports = [
            port for port in declaration.get("ports") or [] if isinstance(port, dict) and isinstance(port.get("port"), int)
        ]
        if ports:
            protocol = ports[0].get("protocol", "tcp")
            return ports[0]["port"], protocol if protocol in {"tcp", "udp"} else "tcp"
        driver = AppAccessManager._internal_database_driver(declaration)
        return DATABASE_DRIVER_PORTS.get(driver) if driver is not None else None, "tcp"

    @staticmethod
    def _internal_database_driver(declared: Any) -> str | None:
        providers = declared.get("providers") if isinstance(declared, dict) else None
        return (
            next(
                (
                    provider["driver"]
                    for provider in providers
                    if isinstance(provider, dict)
                    and provider.get("type") == "internal"
                    and isinstance(provider.get("driver"), str)
                ),
                None,
            )
            if isinstance(providers, list)
            else None
        )

    @staticmethod
    def _service_entries(metadata: dict, proxy_hosts: list[dict]) -> list[AppServiceAccessEntry]:
        access = metadata.get("service_access")
        if not isinstance(access, dict):
            return []
        base = access.get("base_url", "")
        parsed = urlsplit(base)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return []
        if access.get("proxied"):
            domains = [(domain, host.get("certificate_id")) for host in proxy_hosts for domain in host.get("domain_names", [])]
            if not domains:
                return []
            domain, certificate = next((item for item in domains if item[0] == parsed.hostname), domains[0])
            base = f"{'https' if certificate else 'http'}://{domain}"
        return [
            AppServiceAccessEntry(role=role, url=f"{base.rstrip('/')}{endpoint['path']}")
            for endpoint in access.get("endpoints", [])
            if isinstance(endpoint, dict) and isinstance(endpoint.get("path"), str) and endpoint["path"].startswith("/")
            for role in _access_roles(endpoint)
        ]

    def _cli_command_rules(self, app_id: str, app: Any, template: dict | None = None) -> list[dict]:
        rules = []
        try:
            template = template if template is not None else self._read_template(app_id)
            declared = template.get("cli_commands", []) if isinstance(template, dict) else []
            if isinstance(declared, list):
                for rule in declared:
                    command = rule.get("command") if isinstance(rule, dict) else None
                    argv = rule.get("argv") if isinstance(rule, dict) else None
                    command_id = rule.get("id") if isinstance(rule, dict) else None
                    if (
                        isinstance(command_id, str)
                        and re.fullmatch(r"[a-z0-9-]{1,48}", command_id)
                        and isinstance(command, str)
                        and len(command) <= 256
                        and isinstance(argv, list)
                        and 1 <= len(argv) <= 32
                        and all(isinstance(part, str) and part and "\x00" not in part and len(part) <= 256 for part in argv)
                        and shlex.join(argv) == command
                    ):
                        action = rule.get("action", "read")
                        field = rule.get("field", "token")
                        if action in {"read", "generate", "set"} and field in {"password", "token"}:
                            rules.append(
                                {
                                    "id": command_id,
                                    "command": command,
                                    "argv": argv,
                                    "action": action,
                                    "field": field,
                                    "service": rule.get("service"),
                                }
                            )
        except Exception:
            pass
        return rules

    def _cli_commands(self, app_id: str, app: Any, template: dict | None = None) -> list[dict]:
        return [
            {
                "id": rule["id"],
                "command": rule["command"],
                "field": rule.get("field", "token"),
                "action": rule.get("action", "read"),
            }
            for rule in self._cli_command_rules(app_id, app, template)
        ]

    @staticmethod
    def _plain_cli_output(output: str) -> str:
        output = re.sub(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]|\x1b[@-_]", "", output)
        return output.replace("\r\n", "\n").replace("\r", "\n")

    def _login_help(self, app_id: str, template: dict | None = None) -> Optional[str]:
        template = template if template is not None else self._read_template(app_id)
        help_data = template.get("help") if isinstance(template, dict) else None
        text = help_data.get("login") if isinstance(help_data, dict) else None
        return text if isinstance(text, str) and text.strip() else None

    @staticmethod
    def _credential_containers(app_id: str, app: Any, rule: dict) -> list[dict]:
        service = rule.get("service")
        if service is not None:
            if not isinstance(service, str) or not service.strip():
                return []
            return [
                container
                for container in (app.containers or [])
                if (container.get("Labels") or {}).get("com.docker.compose.service") == service
            ]
        return [container for container in (app.containers or []) if f"/{app_id}" in container.get("Names", [])]

    def execute_cli_command(self, app_id: str, command: str, endpoint_id: int | None = None) -> dict:
        app = AppManger().get_app_by_id(app_id, endpoint_id)
        rule = next((item for item in self._cli_command_rules(app_id, app) if item["command"] == command), None)
        if rule is None:
            raise CustomException(400, "Invalid Request", "CLI command is not allowed")
        containers = self._credential_containers(app_id, app, rule)
        resolved_endpoint = getattr(app, "endpointId", None)
        if (
            len(containers) != 1
            or not containers[0].get("Id")
            or resolved_endpoint is None
            or (endpoint_id is not None and resolved_endpoint != endpoint_id)
        ):
            return {"command": command, "status": "error", "error_code": "container_unavailable"}
        try:
            output = PortainerManager().portainer.run_container_command(
                resolved_endpoint, containers[0]["Id"], rule["argv"], MAX_CLI_OUTPUT_BYTES, timeout=30
            )
            return {"command": command, "status": "ready", "output": self._plain_cli_output(output)}
        except TimeoutError:
            return {"command": command, "status": "error", "error_code": "command_timeout"}
        except OverflowError:
            return {"command": command, "status": "error", "error_code": "output_too_large"}
        except Exception:
            return {"command": command, "status": "error", "error_code": "command_failed"}

    @staticmethod
    def _extract_runtime_credential_rules(credentials_data: dict) -> dict[str, dict]:
        rules: dict[str, dict] = {}
        initial_block = credentials_data.get("initial")
        if isinstance(initial_block, dict):
            for field, rule in initial_block.items():
                if (
                    field in {"username", "password", "token"}
                    and isinstance(rule, dict)
                    and rule.get("source") in {"container-file", "container-log"}
                ):
                    rules[field] = {**rule, "kind": "initial"}
        for field, rule in credentials_data.items():
            if (
                field in {"username", "password", "token"}
                and field not in rules
                and isinstance(rule, dict)
                and rule.get("source") in {"container-file", "container-log"}
            ):
                rules[field] = {**rule, "kind": "login"}
        return rules

    @staticmethod
    def _is_native_mysql(template: dict | None) -> bool:
        return bool(
            template
            and template.get("name") == "mysql"
            and isinstance(template.get("services"), dict)
            and AppDatabaseManager._extract_declaration(template)[1] == "v2"
        )

    @staticmethod
    def _endpoint_credential_rules(template: dict) -> dict[str, dict]:
        rules: dict[str, dict] = {}
        services = template.get("services")
        for service, declaration in services.items() if isinstance(services, dict) else ():
            if not isinstance(declaration, dict):
                continue
            for port in declaration.get("ports") or []:
                for endpoint in (port.get("endpoints") or []) if isinstance(port, dict) else ():
                    if not isinstance(endpoint, dict):
                        continue
                    for credential in endpoint.get("credentials") or []:
                        if not isinstance(credential, dict):
                            continue
                        kind = "initial" if credential.get("type") == "initial" else "login"
                        note = credential.get("note") if isinstance(credential.get("note"), str) else None
                        for field in ("username", "password", "token"):
                            value = credential.get(field)
                            if not isinstance(value, dict):
                                continue
                            source = value.get("source")
                            content = value.get("value")
                            if source == "log":
                                lines = value.get("lines")
                                if isinstance(content, str) and content:
                                    rule = {
                                        "source": "container-log",
                                        "match": "regex",
                                        "pattern": content,
                                        "service": service,
                                        "capture": True,
                                    }
                                elif type(lines) is int and 1 <= lines <= MAX_CREDENTIAL_LOG_LINES:
                                    rule = {"source": "container-log", "match": "lines", "lines": lines, "service": service}
                                else:
                                    continue
                            elif not isinstance(content, str) or not content:
                                continue
                            elif source == "literal":
                                rule = {"source": "instance-config", "literal": content}
                            elif source == "env" and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", content):
                                rule = {"source": "instance-config", "env": content, "service": service}
                            elif source == "file" and content.startswith("/"):
                                rule = {"source": "container-file", "path": content, "service": service}
                            else:
                                continue
                            rule.update(kind=kind, note=note, roles=_access_roles(endpoint))
                            key = f"setup-{field}" if kind == "initial" else field
                            index, base = 2, key
                            while key in rules and rules[key] != rule:
                                key = f"{base}-{index}"
                                index += 1
                            rules[key] = rule
        return rules

    def _credential_rules(self, app_id: str, app: Any, template: dict | None = None) -> tuple[dict, Optional[str]]:
        template = template if template is not None else self._read_template(app_id)
        app_name = getattr(app, "app_name", None) or (template.get("name") if isinstance(template, dict) else None)
        if isinstance(template, dict) and (rules := self._endpoint_credential_rules(template)):
            return rules, None
        if app_name == "mysql" and isinstance(template, dict) and self._is_native_mysql(template):
            return {
                "username": {"source": "instance-config", "literal": "root", "kind": "login"},
                "password": {"source": "instance-config", "env": "MYSQL_ROOT_PASSWORD", "kind": "login"},
            }, None
        if not isinstance(template, dict) or not isinstance(template.get("credentials"), dict):
            return {}, None
        rules = self._extract_runtime_credential_rules(template["credentials"])
        help_data = template.get("help")
        login_help = help_data.get("login") if rules and isinstance(help_data, dict) else None
        return rules, login_help if isinstance(login_help, str) and login_help.strip() else None

    def resolve_credential(self, app_id: str, field: str, endpoint_id: int | None = None) -> AppCredentialResult:
        rules, _ = self._credential_rules(app_id, None)
        rule = rules.get(field)
        if rule is None:
            raise CustomException(404, "Not Found", "Credential rule not available")
        source = rule["source"]

        def result(
            status: Literal["ready", "unavailable", "error"],
            error_code: str | None = None,
            content: str | None = None,
        ) -> AppCredentialResult:
            return AppCredentialResult(field=field, source=source, status=status, error_code=error_code, content=content)

        if source == "instance-config":
            content = rule.get("literal")
            if "env" in rule:
                manager = AppDatabaseManager()
                env = manager._project_env(app_id)
                if service := rule.get("service"):
                    env = env | manager._compose_env(app_id, manager._compose_services(app_id), service, env)
                content = env.get(rule["env"])
            return result("ready", content=content) if content else result("unavailable", "credential_unavailable")

        app = AppManger().get_app_by_id(app_id, endpoint_id)
        containers = self._credential_containers(app_id, app, rule)
        if len(containers) != 1 or not containers[0].get("Id"):
            return result("unavailable", "container_unavailable")
        resolved_endpoint = getattr(app, "endpointId", None)
        if resolved_endpoint is None or (endpoint_id is not None and resolved_endpoint != endpoint_id):
            return result("error", "container_unavailable")
        try:
            api = PortainerManager().portainer
            container_id = containers[0]["Id"]
            if source == "container-file":
                path = rule.get("path")
                if (
                    not isinstance(path, str)
                    or not path.startswith("/")
                    or "\x00" in path
                    or ".." in path.split("/")
                    or rule.get("format", "text") != "text"
                ):
                    return result("error", "invalid_rule")
                archive = api.read_container_output(
                    resolved_endpoint, container_id, "archive", {"path": path}, MAX_CREDENTIAL_FILE_BYTES + 32768
                )
                if archive is None:
                    return result("unavailable", "credential_unavailable")
                with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as bundle:
                    members = bundle.getmembers()
                    if len(members) != 1 or not members[0].isfile() or members[0].name != posixpath.basename(path):
                        return result("error", "read_failed")
                    if members[0].size > MAX_CREDENTIAL_FILE_BYTES:
                        return result("error", "output_too_large")
                    stream = bundle.extractfile(members[0])
                    if stream is None:
                        return result("error", "read_failed")
                    content = stream.read(MAX_CREDENTIAL_FILE_BYTES + 1).decode("utf-8").strip()
            elif rule.get("match") == "lines":
                lines = rule.get("lines")
                if type(lines) is not int or not 1 <= lines <= MAX_CREDENTIAL_LOG_LINES:
                    return result("error", "invalid_rule")
                started_at = None
                if hasattr(api, "get_container_started_at"):
                    try:
                        started_at = api.get_container_started_at(resolved_endpoint, container_id)
                    except Exception:
                        started_at = None
                params = {"stdout": "true", "stderr": "true", "follow": "false", "tail": "all"}
                if since := self._container_log_since(started_at):
                    params["since"] = since
                raw, truncated = api.read_container_logs_bounded(
                    resolved_endpoint,
                    container_id,
                    params,
                    max_bytes=MAX_CREDENTIAL_LOG_BYTES,
                    timeout_seconds=15,
                )
                if raw is None:
                    return result("unavailable", "credential_unavailable")
                entries = self.decode_container_log_entries(raw, allow_partial_frame=truncated)
                content = "\n".join(entry["text"] for entry in entries[:lines])
            else:
                pattern = rule.get("pattern")
                if rule.get("match") != "regex" or not isinstance(pattern, str) or not pattern or len(pattern) > 1024:
                    return result("error", "invalid_rule")
                compiled = re.compile(pattern)
                raw = api.read_container_output(
                    resolved_endpoint,
                    container_id,
                    "logs",
                    {"stdout": "true", "stderr": "true", "follow": "false", "tail": "all"},
                    MAX_CREDENTIAL_LOG_BYTES,
                )
                if raw is None:
                    return result("unavailable", "credential_unavailable")
                content = self._decode_container_logs(raw)
                matched = compiled.search(content)
                if not matched:
                    return result("unavailable", "credential_unavailable")
                if rule.get("capture"):
                    if compiled.groups != 1:
                        return result("error", "invalid_rule")
                    content = matched.group(1)
            return result("ready", content=content) if content else result("unavailable", "credential_unavailable")
        except OverflowError:
            return result("error", "output_too_large")
        except re.error:
            return result("error", "invalid_rule")
        except Exception:
            return result("error", "read_failed")

    @staticmethod
    def _container_log_since(started_at: Any) -> Optional[str]:
        if not isinstance(started_at, str) or not started_at.strip():
            return None
        try:
            parsed = datetime.fromisoformat(started_at.replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        timestamp = parsed.timestamp()
        return f"{timestamp:.6f}" if timestamp > 0 else None

    @staticmethod
    def _decode_container_logs(raw: bytes) -> str:
        if len(raw) < 8 or raw[0] not in (0, 1, 2) or raw[1:4] != b"\x00\x00\x00":
            return raw.decode("utf-8", errors="replace")
        chunks = []
        offset = 0
        while offset < len(raw):
            header = raw[offset : offset + 8]
            if len(header) != 8 or header[0] not in (0, 1, 2) or header[1:4] != b"\x00\x00\x00":
                raise ValueError("Invalid Docker log frame")
            size = int.from_bytes(header[4:8], "big")
            offset += 8
            if size > len(raw) - offset:
                raise ValueError("Incomplete Docker log frame")
            chunks.append(raw[offset : offset + size])
            offset += size
        return b"".join(chunks).decode("utf-8", errors="replace")

    @staticmethod
    def decode_container_log_entries(raw: bytes, *, allow_partial_frame: bool = False) -> list[dict[str, str]]:
        if not raw:
            return []
        stream_names = {1: "stdout", 2: "stderr", 0: "stdout"}
        if len(raw) < 8 or raw[0] not in (0, 1, 2) or raw[1:4] != b"\x00\x00\x00":
            text = raw.decode("utf-8", errors="replace")
            return [{"stream": "unknown", "text": line} for line in text.splitlines() if line.strip() != ""]
        entries: list[dict[str, str]] = []
        offset = 0
        while offset < len(raw):
            header = raw[offset : offset + 8]
            if len(header) < 8:
                if allow_partial_frame:
                    break
                raise ValueError("Invalid Docker log frame")
            if header[0] not in (0, 1, 2) or header[1:4] != b"\x00\x00\x00":
                if allow_partial_frame and entries:
                    break
                text = raw[offset:].decode("utf-8", errors="replace")
                entries.extend({"stream": "unknown", "text": line} for line in text.splitlines() if line.strip() != "")
                break
            stream_name = stream_names.get(header[0], "unknown")
            size = int.from_bytes(header[4:8], "big")
            offset += 8
            available = len(raw) - offset
            if size > available:
                if not allow_partial_frame:
                    raise ValueError("Incomplete Docker log frame")
                payload = raw[offset:]
                offset = len(raw)
            else:
                payload = raw[offset : offset + size]
                offset += size
            decoded = payload.decode("utf-8", errors="replace")
            for line in decoded.splitlines():
                if line.strip() != "":
                    entries.append({"stream": stream_name, "text": line})
        return entries

    def update_profile(
        self,
        app_id: str,
        enabled: bool,
        forward_host: Optional[str],
        forward_port: Optional[int],
        forward_scheme: str,
        endpoint_id: int | None = None,
    ) -> AppAccessProfile:
        app = AppManger().get_app_by_id(app_id, endpoint_id)
        template = self._read_template(app_id)
        if is_declared_template(template) or not template:
            return self._resolve_profile(app_id, app, template)
        builtin_profile = self._resolve_builtin_profile(app_id, app, template)
        if builtin_profile is not None:
            return builtin_profile

        if enabled and (not forward_host or not forward_port):
            raise CustomException(
                400, "Invalid Request", "forward_host and forward_port are required when enabling web access"
            )

        profile_payload = {
            "enabled": bool(enabled),
            "forward_host": forward_host.strip() if isinstance(forward_host, str) and forward_host.strip() else None,
            "forward_port": int(forward_port) if forward_port else None,
            "forward_scheme": "https" if forward_scheme == "https" else "http",
        }
        self._write_profile(app_id, profile_payload)
        return self._resolve_profile(app_id, app)

    @staticmethod
    def _set_primary_domain_marker(proxy_manager, group, proxy_id: int, domain: str) -> None:
        previous = next(
            (binding for binding in group.bindings if binding.enabled and group.primary_domain in binding.domain_names), None
        )
        if previous is not None and previous.proxy_id != proxy_id:
            try:
                proxy_manager.clear_primary_domain(previous.proxy_id)
            except Exception as exc:
                logger.warning(f"Could not clear previous primary domain meta: {exc}")
        proxy_manager.set_primary_domain(proxy_id, domain)

    def save_domain_binding(
        self,
        app_id: str,
        domain_names: list[str],
        certificate_id: Optional[int],
        ssl_forced: bool = False,
        proxy_id: Optional[int] = None,
        endpoint_id: int | None = None,
        *,
        service: str | None = None,
        container_port: int | None = None,
    ) -> dict:
        app_manager = AppManger()
        app = app_manager.get_app_by_id(app_id, endpoint_id)
        profile = self._resolve_profile(app_id, app)
        if service is not None or container_port is not None:
            overview = self.get_access_overview(app_id, endpoint_id)
            group = next(
                (
                    group
                    for group in overview.service_groups
                    if group.service == service and group.container_port == container_port and group.domain_scheme
                ),
                None,
            )
            if group is None or group.container_port is None or not group.forward_host or not group.domain_scheme:
                raise CustomException(400, "Invalid Request", "This service port does not support domain binding")
            domains = list(dict.fromkeys(item.strip() for item in domain_names if item.strip()))
            previous = next((binding for binding in group.bindings if binding.proxy_id == proxy_id), None)
            if proxy_id is not None and previous is None:
                raise CustomException(404, "Invalid Request", "Proxy binding does not belong to this service port")
            proxy_manager = ProxyManager()
            proxy_manager.check_proxy_host_exists(domains, exclude_proxy_id=proxy_id)
            settings: _ServiceProxySettings = {
                "domain_names": domains,
                "forward_host": group.forward_host,
                "forward_port": group.container_port,
                "forward_scheme": group.domain_scheme,
                "certificate_id": certificate_id,
                "ssl_forced": ssl_forced,
            }
            result = (
                proxy_manager.create_proxy_by_app(
                    **settings,
                    advanced_config=self._read_nginx_proxy_config(app_id),
                )
                if proxy_id is None
                else proxy_manager.update_proxy_host_settings(proxy_id=proxy_id, **settings)
            )
            primary_changed = not group.primary_domain or bool(previous and group.primary_domain in previous.domain_names)
            primary = group.primary_domain if group.primary_domain in domains else domains[0]
            previous_primary = next(
                (binding for binding in group.bindings if binding.enabled and group.primary_domain in binding.domain_names),
                None,
            )
            env_write = None
            try:
                if group.domain_updates_environment and primary_changed:
                    env_write = self._write_declared_domain_environment(
                        app_id,
                        app,
                        group,
                        primary,
                        certificate_id,
                    )
                if primary_changed:
                    self._set_primary_domain_marker(proxy_manager, group, result["id"], primary)
                if env_write is not None:
                    self._redeploy_after_domain_change(app_manager, app_id, endpoint_id)
            except Exception:
                repository = GiteaManager()
                if primary_changed:
                    try:
                        if previous_primary is not None and group.primary_domain:
                            proxy_manager.set_primary_domain(previous_primary.proxy_id, group.primary_domain)
                        elif previous is None:
                            proxy_manager.clear_primary_domain(result["id"])
                    except Exception:
                        logger.error(f"Could not restore primary domain metadata for {app_id}")
                if env_write is not None:
                    before, after = env_write
                    try:
                        repository.write_repo_text_file(
                            app_id,
                            ".env",
                            before["content"],
                            sha=after["sha"],
                        )
                    except Exception:
                        logger.error(f"Could not restore .env after domain update for {app_id}")
                if previous is None:
                    proxy_manager.remove_proxy_host_by_id(result["id"])
                else:
                    restore_settings: _ServiceProxySettings = {
                        **settings,
                        "domain_names": previous.domain_names,
                        "certificate_id": previous.certificate_id,
                        "ssl_forced": previous.ssl_forced,
                    }
                    proxy_manager.update_proxy_host_settings(proxy_id=previous.proxy_id, **restore_settings)
                raise
            service_response: dict = ProxyManager.to_proxy_host_response(result)
            return service_response
        if not profile.enabled or not profile.forward_host or not profile.forward_port:
            raise CustomException(400, "Invalid Request", "Define the app access target before binding domains")

        domains = list(dict.fromkeys([item.strip() for item in domain_names if item.strip()]))
        proxy_hosts = self._get_proxy_hosts(app_id, profile)
        if proxy_id is not None:
            current_host = next((host for host in proxy_hosts if host.get("id") == proxy_id), None)
            if current_host is None:
                raise CustomException(404, "Invalid Request", f"Proxy ID:{proxy_id} Not Found")
        elif len(proxy_hosts) == 1 and set(domains) & set(proxy_hosts[0].get("domain_names") or []):
            current_host = proxy_hosts[0]
        else:
            current_host = None

        builtin_profile = self._resolve_builtin_profile(app_id, app)
        native_wordpress = getattr(app, "has_service_access", False) and getattr(app, "app_name", None) == "wordpress"
        using_builtin = builtin_profile is not None and profile.locked and not native_wordpress

        try:
            ProxyManager().check_proxy_host_exists(domains, exclude_proxy_id=current_host.get("id") if current_host else None)
        except CustomException as exc:
            if exc.status_code != 500 or not using_builtin or type(app_manager).__name__ == "AppManger":
                raise

        require_https = bool(getattr(profile, "require_https", False) or getattr(profile, "default_scheme", "http") == "https")
        if require_https:
            ssl_forced = True
            if certificate_id is None:
                try:
                    proxy_manager_instance = ProxyManager()
                    if hasattr(proxy_manager_instance, "ensure_inner_certificate"):
                        inner_cert = proxy_manager_instance.ensure_inner_certificate()
                        if isinstance(inner_cert, dict) and inner_cert.get("id"):
                            certificate_id = int(inner_cert["id"])
                except Exception:
                    pass

        if using_builtin:
            if current_host:
                current_proxy_id = current_host.get("id")
                if not isinstance(current_proxy_id, int):
                    raise CustomException(404, "Not Found", "The proxy host has no usable id")
                response: dict[str, Any] = ProxyManager.to_proxy_host_response(
                    app_manager.update_proxy_by_app(current_proxy_id, domains, endpoint_id, certificate_id, ssl_forced)
                )
                return response
            created_response: dict[str, Any] = ProxyManager.to_proxy_host_response(
                app_manager.create_proxy_by_app(app_id, domains, endpoint_id, certificate_id, ssl_forced)
            )
            return created_response

        proxy_manager = ProxyManager()
        if current_host:
            current_proxy_id = current_host.get("id")
            if not isinstance(current_proxy_id, int):
                raise CustomException(404, "Not Found", "The proxy host has no usable id")
            updated = proxy_manager.update_proxy_host_settings(
                proxy_id=current_proxy_id,
                domain_names=domains,
                forward_host=profile.forward_host,
                forward_port=profile.forward_port,
                forward_scheme=profile.forward_scheme,
                certificate_id=certificate_id,
                ssl_forced=ssl_forced,
            )
            if native_wordpress:
                try:
                    self._sync_wordpress_domain_url(app_manager, app_id, app, profile, endpoint_id)
                except Exception:
                    proxy_manager.update_proxy_host_settings(
                        proxy_id=current_proxy_id,
                        domain_names=current_host["domain_names"],
                        forward_host=profile.forward_host,
                        forward_port=profile.forward_port,
                        forward_scheme=profile.forward_scheme,
                        certificate_id=current_host.get("certificate_id"),
                        ssl_forced=bool(current_host.get("ssl_forced")),
                    )
                    raise
            updated_response: dict[str, Any] = ProxyManager.to_proxy_host_response(updated)
            return updated_response

        created = proxy_manager.create_proxy_by_app(
            domain_names=domains,
            forward_host=profile.forward_host,
            forward_port=profile.forward_port,
            forward_scheme=profile.forward_scheme,
            certificate_id=certificate_id,
            ssl_forced=ssl_forced,
            advanced_config=self._read_nginx_proxy_config(app_id),
        )
        if native_wordpress:
            try:
                self._sync_wordpress_domain_url(app_manager, app_id, app, profile, endpoint_id)
            except Exception:
                proxy_manager.remove_proxy_host_by_id(created["id"])
                raise
        created_host: dict[str, Any] = ProxyManager.to_proxy_host_response(created)
        return created_host

    def update_group_ports(
        self,
        app_id: str,
        changes: list[dict[str, Any]],
        endpoint_id: int | None = None,
        *,
        client_host: str = "",
    ) -> dict[str, Any]:
        """Open, move, or close the host ports of installed service groups.

        The installed package owns ``variables.json`` while the instance owns
        ``docker-compose.yml``. Editing only the compose ports keeps the rest of
        the rendered stack and the repository history intact. All supplied
        changes are validated as one batch, so swapping two ports in a single
        save works and a conflict against another application blocks the whole
        write.
        """
        manager = AppManger()
        app = manager.get_app_by_id(app_id, endpoint_id, include_volumes=False)
        repository = GiteaManager()
        template = self._read_template(app_id)
        declarations = template.get("services")
        if not isinstance(declarations, dict) or not declarations:
            raise CustomException(400, "Invalid Request", "This app does not declare editable service ports")

        env_file = None
        try:
            env_file = repository.read_repo_text_file(app_id, ".env")
        except CustomException as exc:
            if exc.status_code != 404:
                raise
        env_values = (
            {
                key: "" if value is None else str(value)
                for key, value in dotenv_values(stream=io.StringIO(env_file["content"]), interpolate=False).items()
            }
            if env_file is not None
            else {key: str(value) for key, value in (getattr(app, "env", None) or {}).items()}
        )
        declared = self._editable_port_declarations(template, env_values)
        normalized: list[dict[str, Any]] = []
        seen: set[tuple[str, int, str]] = set()
        for item in changes:
            service = str(item.get("service") or "").strip()
            container_port = item.get("container_port")
            protocol = str(item.get("protocol") or "tcp").strip().lower()
            mapped_port = item.get("mapped_port")
            if (
                not service
                or type(container_port) is not int
                or not 1 <= container_port <= 65535
                or protocol not in ("tcp", "udp")
            ):
                raise CustomException(400, "Invalid Request", "Invalid service port group")
            if mapped_port is not None and (type(mapped_port) is not int or not 1 <= mapped_port <= 65535):
                raise CustomException(400, "Invalid Request", "Invalid host port")
            identity = (service, container_port, protocol)
            if identity in seen:
                raise CustomException(400, "Invalid Request", "Duplicate service port group in request")
            seen.add(identity)
            declaration = declared.get(identity)
            if declaration is None:
                raise CustomException(
                    400,
                    "Invalid Request",
                    f"Service port {service}:{container_port}/{protocol} is not declared by this app",
                )
            if mapped_port is not None and declaration.get("requireDomain") is True:
                raise CustomException(400, "Invalid Request", "This service port does not allow direct publication")
            normalized.append(
                {
                    "service": service,
                    "container_port": container_port,
                    "protocol": protocol,
                    "mapped_port": mapped_port,
                }
            )

        compose_path = "docker-compose.yml"
        compose_file = repository.read_repo_text_file(app_id, compose_path)
        try:
            parsed_compose = yaml.safe_load(compose_file["content"]) or {}
        except yaml.YAMLError:
            parsed_compose = {}
        services = parsed_compose.get("services") if isinstance(parsed_compose, dict) else {}
        if not isinstance(services, dict):
            services = {}

        effective: list[dict[str, Any]] = []
        for change in normalized:
            current = self._configured_service_port(
                services.get(change["service"]), change["container_port"], change["protocol"]
            )
            if current == change["mapped_port"]:
                continue
            effective.append(change)
        if not effective:
            return {"status": "unchanged", "updated": [], "redeployed": False}

        from src.services.port_allocator import collect_port_binding_sources, read_port_range

        minimum, maximum = read_port_range()
        for change in effective:
            mapped_port = change["mapped_port"]
            if mapped_port is not None and not minimum <= mapped_port <= maximum:
                raise CustomException(
                    400,
                    "Invalid Request",
                    f"Port {mapped_port} is outside the allowed range {minimum}-{maximum}",
                )

        port_changes: list[PortChange] = []
        port_env_updates: dict[str, str] = {}
        for change in effective:
            declaration = declared.get((change["service"], change["container_port"], change["protocol"]), {})
            variable = declaration.get("_port_variable") if isinstance(declaration, dict) else None
            container_port_after = None
            if isinstance(variable, str) and change["mapped_port"] is not None:
                container_port_after = change["mapped_port"]
                port_env_updates[variable] = str(change["mapped_port"])
            port_changes.append(
                PortChange(
                    change["service"],
                    change["container_port"],
                    change["protocol"],
                    change["mapped_port"],
                    container_port_after,
                )
            )
        try:
            updated_compose = rewrite_group_ports(
                compose_file["content"],
                port_changes,
            )
        except ValueError as exc:
            raise CustomException(400, "Invalid Request", str(exc)) from exc

        published_claims: dict[tuple[int, str], tuple[str, int, str]] = {}
        for mapping in list_published_ports(updated_compose):
            claim = (mapping["host_port"], mapping["protocol"])
            if claim in published_claims:
                raise CustomException(
                    409,
                    "Port Conflict",
                    f"Port {claim[0]}/{claim[1]} is published more than once in this app",
                )
            published_claims[claim] = (mapping["service"], mapping["container_port"], mapping["protocol"])

        own_claims = set()
        for container in getattr(app, "containers", None) or []:
            for entry in container.get("Ports") or []:
                if not isinstance(entry, dict):
                    continue
                public_port = entry.get("PublicPort")
                if isinstance(public_port, int):
                    protocol = entry.get("Type") or entry.get("Protocol") or "tcp"
                    own_claims.update(expand_port_claim(f"{public_port}/{protocol}"))
        for mapping in list_published_ports(compose_file["content"]):
            own_claims.update(expand_port_claim(f"{mapping['host_port']}/{mapping['protocol']}"))
        sources = collect_port_binding_sources()
        for change in effective:
            mapped_port = change["mapped_port"]
            if mapped_port is None:
                continue
            for claim in expand_port_claim(f"{mapped_port}/{change['protocol']}"):
                source = sources.get(claim)
                if source and claim not in own_claims:
                    raise CustomException(
                        409,
                        "Port In Use",
                        f"Port {mapped_port}/{change['protocol']} is already used by another app",
                    )

        public_host = urlsplit(f"//{client_host}").hostname if client_host else None
        overview = self.get_access_overview(app_id, endpoint_id, public_host=public_host)
        groups_by_identity = {
            (group.service, group.container_port, group.protocol): group for group in overview.service_groups
        }

        env_updates: dict[str, str] = dict(port_env_updates)
        if env_file is not None:
            for change in effective:
                identity = (change["service"], change["container_port"], change["protocol"])
                declaration = declared.get(identity, {})
                group = groups_by_identity.get(identity)
                updates = self._declared_port_binding_updates(
                    declaration,
                    change["mapped_port"],
                    group=group,
                    env=env_values,
                    public_host=public_host,
                )
                for name, value in updates.items():
                    if name in env_updates and env_updates[name] != value:
                        raise CustomException(409, "Conflict", f"Conflicting environment binding {name}")
                    env_updates[name] = value
        changed_env = {name: value for name, value in env_updates.items() if env_values.get(name) != value}
        if changed_env and env_file is None:
            raise CustomException(409, "Conflict", "The application environment file is required for this port change.")

        compose_update = None
        env_update = None
        redeploy_attempted = False
        try:
            compose_update = repository.write_repo_text_file(app_id, compose_path, updated_compose, sha=compose_file["sha"])
            if changed_env and env_file is not None:
                env_update = repository.update_env_variables(app_id, changed_env, expected_sha=env_file["sha"])
            redeploy_attempted = True
            self._redeploy_group_ports(manager, app_id, endpoint_id)
        except Exception:
            for file_path, original, update in (
                (".env", env_file, env_update),
                (compose_path, compose_file, compose_update),
            ):
                if original is None or not update or not update.get("sha"):
                    continue
                try:
                    repository.write_repo_text_file(app_id, file_path, original["content"], sha=update["sha"])
                except Exception:
                    logger.error(f"Could not restore {file_path} after port update for {app_id}")
            if redeploy_attempted and compose_update:
                try:
                    self._redeploy_group_ports(manager, app_id, endpoint_id)
                except Exception:
                    logger.error(f"Could not redeploy the original port configuration for {app_id}")
            raise

        return {
            "status": "redeployed",
            "updated": [
                {
                    "service": change["service"],
                    "container_port": change["container_port"],
                    "protocol": change["protocol"],
                    "mapped_port": change["mapped_port"],
                }
                for change in effective
            ],
            "redeployed": True,
        }

    @classmethod
    def _editable_port_declarations(cls, template: dict, env: dict) -> dict[tuple[str, int, str], dict]:
        declarations = template.get("services")
        if not isinstance(declarations, dict):
            return {}
        result: dict[tuple[str, int, str], dict] = {}
        for service, declaration in declarations.items():
            if not isinstance(declaration, dict):
                continue
            found = False
            ports = declaration.get("ports")
            if isinstance(ports, list):
                for port in ports:
                    if not isinstance(port, dict):
                        continue
                    number = cls._resolve_declared_port(port.get("port"), env)
                    protocol = port.get("protocol", "tcp")
                    if not isinstance(number, int) or protocol not in ("tcp", "udp"):
                        continue
                    stored = dict(port)
                    if isinstance(port.get("port"), str):
                        match = re.fullmatch(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", str(port.get("port")).strip())
                        if match:
                            stored["_port_variable"] = match.group(1)
                    result[(service, number, protocol)] = stored
                    found = True
            if found:
                continue
            number, protocol = cls._supplementary_port(declaration)
            if isinstance(number, int) and protocol in ("tcp", "udp") and cls._internal_database_driver(declaration):
                result[(service, number, protocol)] = {}
        return result

    @staticmethod
    def _existing_binding_url(port: dict, env: dict) -> str:
        for binding in port.get("bindings") or []:
            if not isinstance(binding, dict):
                continue
            name, expression = binding.get("name"), binding.get("value")
            if isinstance(name, str) and isinstance(expression, str) and "{url}" in expression:
                value = env.get(name)
                if isinstance(value, str) and value.strip():
                    parsed = urlsplit(value.strip())
                    if parsed.scheme in ("http", "https", "ws", "wss") and parsed.hostname:
                        return value.strip()
        return ""

    def _port_access_url(
        self,
        declaration: dict,
        mapped_port: int | None,
        *,
        group: Any,
        env: dict,
        public_host: str | None,
        fallback_url: str = "",
    ) -> str:
        proxied = bool(group is not None and getattr(group, "primary_domain", None) and getattr(group, "bindings", None))
        if proxied:
            primary = next(
                (binding for binding in group.bindings if group.primary_domain in (binding.domain_names or [])),
                group.bindings[0],
            )
            scheme = "https" if getattr(primary, "certificate_id", None) else "http"
            return f"{scheme}://{group.primary_domain}"
        if mapped_port is None:
            return ""
        scheme = "http"
        endpoints = declaration.get("endpoints") if isinstance(declaration, dict) else None
        for endpoint in endpoints or []:
            if isinstance(endpoint, dict) and endpoint.get("scheme") in ("http", "https"):
                scheme = endpoint["scheme"]
                break
        host = public_host
        existing = fallback_url or self._existing_binding_url(declaration, env)
        if existing:
            parsed = urlsplit(existing)
            if parsed.hostname:
                host = parsed.hostname
                if parsed.scheme in ("http", "https", "ws", "wss"):
                    scheme = parsed.scheme
        if not host:
            return ""
        host_text = f"[{host}]" if ":" in host and not host.startswith("[") else host
        return f"{scheme}://{host_text}:{mapped_port}"

    def _declared_port_binding_updates(
        self,
        declaration: dict,
        mapped_port: int | None,
        *,
        group: Any,
        env: dict,
        public_host: str | None,
    ) -> dict[str, str]:
        bindings = declaration.get("bindings") if isinstance(declaration, dict) else None
        if not isinstance(bindings, list) or not bindings:
            return {}
        proxied = bool(group is not None and getattr(group, "primary_domain", None) and getattr(group, "bindings", None))
        endpoints = declaration.get("endpoints") if isinstance(declaration, dict) else None
        web_port = any(
            isinstance(endpoint, dict) and endpoint.get("scheme") in ("http", "https", "ws", "wss")
            for endpoint in (endpoints or [])
        )
        url = self._port_access_url(declaration, mapped_port, group=group, env=env, public_host=public_host)
        address = urlsplit(url) if url else None
        host_value = address.hostname if address and address.hostname else ""
        values = {
            "url": url if web_port else "",
            "host": host_value,
            "port": str(mapped_port) if mapped_port is not None else "",
        }
        updates: dict[str, str] = {}
        for binding in bindings:
            if not isinstance(binding, dict):
                raise CustomException(409, "Invalid Request", "Invalid installed port binding")
            name, expression = binding.get("name"), binding.get("value")
            if (
                not isinstance(name, str)
                or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name)
                or not isinstance(expression, str)
            ):
                raise CustomException(409, "Invalid Request", "Invalid installed port binding")
            tokens = list(re.finditer(r"\$+\{[^{}]*\}|\{([^{}]*)\}|[{}]", expression))
            required = [token[1] for token in tokens if not token[0].startswith("$") and token[1] is not None]
            if any(token not in values for token in required):
                raise CustomException(409, "Invalid Request", "Unknown installed port binding placeholder")
            if mapped_port is None:
                if not proxied:
                    if any(token in {"url", "host", "port"} for token in required):
                        updates[name] = ""
                    continue
                if "port" in required:
                    if all(values[token] for token in required if token != "port"):
                        updates[name] = re.sub(
                            r"\$+\{[^{}]*\}|\{([^{}]*)\}",
                            lambda token: values[token[1]] if token[1] is not None else token[0],
                            expression,
                        )
                    continue
            if all(values[token] for token in required):
                updates[name] = re.sub(
                    r"\$+\{[^{}]*\}|\{([^{}]*)\}",
                    lambda token: values[token[1]] if token[1] is not None else token[0],
                    expression,
                )
        return updates

    def _redeploy_group_ports(self, manager: AppManger, app_id: str, endpoint_id: int | None) -> None:
        asyncio.run(manager.redeploy_app(app_id, False, endpoint_id))

    def _redeploy_after_domain_change(self, manager: AppManger, app_id: str, endpoint_id: int | None) -> None:
        asyncio.run(manager.redeploy_app(app_id, False, endpoint_id))

    def _write_declared_domain_environment(self, app_id, app, group, domain, certificate_id, *, direct_url=None, clear=False):
        port = next(
            (
                port
                for name, port, _ in public_endpoint_ports(self._read_template(app_id))
                if name == group.service
                and port.get("protocol", "tcp") == group.protocol
                and self._resolve_declared_port(port["port"], getattr(app, "env", None) or {}) == group.container_port
            ),
            None,
        )
        if port is None:
            raise CustomException(409, "Invalid Request", "The installed port declaration is missing")
        values = {
            "url": f"{'https' if certificate_id else 'http'}://{domain}",
            "host": domain,
            "port": str(group.configured_port or group.mapped_port or ""),
        }
        if direct_url:
            address = urlsplit(direct_url)
            values = {"url": f"{address.scheme}://{address.netloc}", "host": address.hostname, "port": str(address.port)}
        updates = {}
        for binding in port.get("bindings", []):
            name, expression = binding.get("name"), binding.get("value")
            if (
                not isinstance(name, str)
                or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name)
                or not isinstance(expression, str)
            ):
                raise CustomException(409, "Invalid Request", "Invalid installed port binding")
            tokens = list(re.finditer(r"\$+\{[^{}]*\}|\{([^{}]*)\}|[{}]", expression))
            if any(token[1] not in values for token in tokens if not token[0].startswith("$")):
                raise CustomException(409, "Invalid Request", "Unknown installed port binding placeholder")
            if clear and any(token[1] in {"url", "host"} for token in tokens):
                updates[name] = ""
            elif not clear and all(values[token[1]] for token in tokens if token[1] is not None):
                updates[name] = re.sub(
                    r"\$+\{[^{}]*\}|\{([^{}]*)\}",
                    lambda token: values[token[1]] if token[1] is not None else token[0],
                    expression,
                )
        if updates:
            repository = GiteaManager()
            env_file = repository.read_repo_text_file(app_id, ".env")
            saved = dotenv_values(stream=io.StringIO(env_file["content"]), interpolate=False)
            changed = {name: value for name, value in updates.items() if saved.get(name) != value}
            if changed:
                result = repository.update_env_variables(app_id, changed, expected_sha=env_file["sha"])
                return env_file, result
        return None

    def update_root_url(
        self,
        app_id: str,
        domain_name: str,
        endpoint_id: int | None = None,
        *,
        service: str | None = None,
        container_port: int | None = None,
    ) -> dict[str, Any]:
        manager = AppManger()
        if service is None and container_port is None:
            return manager.update_app_root_url(app_id, domain_name, endpoint_id)
        overview = self.get_access_overview(app_id, endpoint_id)
        group = next(
            (
                group
                for group in overview.service_groups
                if group.service == service and group.container_port == container_port and group.can_set_primary_domain
            ),
            None,
        )
        if group is None:
            raise CustomException(409, "Conflict", "The domain is not bound to this service port.")
        binding = next(
            (binding for binding in group.bindings if binding.enabled and domain_name in binding.domain_names), None
        )
        if binding is None:
            raise CustomException(409, "Conflict", "The domain is not bound to this service port.")
        if group.primary_domain == domain_name:
            return {"root_url": domain_name, "updated": False}

        env_write = None
        previous_primary = next(
            (item for item in group.bindings if item.enabled and group.primary_domain in item.domain_names), None
        )
        proxy_manager = ProxyManager()
        try:
            self._set_primary_domain_marker(proxy_manager, group, binding.proxy_id, domain_name)
            if group.domain_updates_environment:
                app = manager.get_app_by_id(app_id, endpoint_id)
                env_write = self._write_declared_domain_environment(app_id, app, group, domain_name, binding.certificate_id)
            if env_write is not None:
                self._redeploy_after_domain_change(manager, app_id, endpoint_id)
        except Exception:
            repository = GiteaManager()
            try:
                if previous_primary is not None and group.primary_domain:
                    proxy_manager.set_primary_domain(previous_primary.proxy_id, group.primary_domain)
            except Exception:
                logger.error(f"Could not restore primary domain metadata for {app_id}")
            if env_write is not None:
                before, after = env_write
                try:
                    repository.write_repo_text_file(app_id, ".env", before["content"], sha=after["sha"])
                except Exception:
                    logger.error(f"Could not restore .env after Root URL update for {app_id}")
            raise
        return {"root_url": domain_name, "updated": True}

    def delete_domain_binding(
        self,
        app_id: str,
        proxy_id: int,
        client_host: str,
        endpoint_id: int | None = None,
        *,
        fallback: str = "existing",
        replacement_domain: str | None = None,
    ) -> bool:
        if replacement_domain and fallback != "existing":
            raise CustomException(400, "Invalid Request", "Choose either a replacement domain or a fallback option.")
        app_manager = AppManger()
        app = app_manager.get_app_by_id(app_id, endpoint_id)
        profile = self._resolve_profile(app_id, app)
        proxy_hosts = self._get_proxy_hosts(app_id, profile)
        current_host = next((host for host in proxy_hosts if host.get("id") == proxy_id), None)
        configured_port = None
        public_host = urlsplit(f"//{client_host}").hostname if client_host else None
        if current_host is None or getattr(app, "has_service_access", False) or fallback == "publish" or replacement_domain:
            overview = self.get_access_overview(app_id, endpoint_id, public_host=public_host)
            bound_group = next(
                (
                    group
                    for group in overview.service_groups
                    if any(binding.proxy_id == proxy_id for binding in group.bindings)
                ),
                None,
            )
            configured_port = bound_group.configured_port if bound_group else None
            group = next(
                (
                    group
                    for group in overview.service_groups
                    if (
                        group.can_set_primary_domain
                        or group.domain_updates_environment
                        or ((current_host is None or fallback == "publish") and group.domain_scheme)
                    )
                    and any(binding.proxy_id == proxy_id for binding in group.bindings)
                ),
                None,
            )
            if group is not None:
                if fallback == "publish":
                    self._publish_declared_fallback(app_manager, app_id, app, group, proxy_id, endpoint_id, client_host)
                    return False
                return self._delete_declared_domain_binding(
                    app_id,
                    app,
                    group,
                    proxy_id,
                    allow_internal=fallback == "internal",
                    replacement_domain=replacement_domain,
                    manager=app_manager,
                    endpoint_id=endpoint_id,
                    public_host=public_host,
                )
        if current_host is None:
            raise CustomException(404, "Invalid Request", f"Proxy ID:{proxy_id} Not Found")

        if getattr(app, "has_service_access", False) and getattr(app, "app_name", None) == "wordpress":
            remaining = [host for host in proxy_hosts if host.get("id") != proxy_id]
            if fallback == "publish":
                self._publish_wordpress_fallback(
                    app_manager, app_id, app, profile, endpoint_id, client_host, current_host, remaining
                )
                return False
            from src.services.installed_app_state import read_installed_env

            previous_url = read_installed_env(app_id).get("WP_HOME", "")
            if replacement_domain and urlsplit(previous_url).hostname not in (current_host.get("domain_names") or []):
                raise CustomException(409, "Conflict", "The current Root URL has changed. Refresh and try again.")
            self._sync_wordpress_domain_url(
                app_manager,
                app_id,
                app,
                profile,
                endpoint_id,
                remaining,
                require_replacement=fallback != "internal",
                replacement_domain=replacement_domain,
                configured_port=configured_port,
                public_host=public_host,
            )
            try:
                ProxyManager().remove_proxy_host_by_id(proxy_id)
            except Exception:
                if previous_url:
                    app_manager._write_wordpress_service_url(app_id, previous_url, True, endpoint_id)
                else:
                    self._sync_wordpress_domain_url(app_manager, app_id, app, profile, endpoint_id, proxy_hosts)
                raise
            return False

        if replacement_domain:
            raise CustomException(409, "Conflict", "This binding does not support a replacement Root URL.")
        if fallback == "publish":
            raise CustomException(409, "Conflict", "Automatic port publishing is not supported for this service.")
        if current_host.get("forward_host") == app_id:
            AppManger().remove_proxy_by_id(proxy_id, client_host)
            return False

        ProxyManager().remove_proxy_host_by_id(proxy_id)
        return False

    def _publish_declared_fallback(self, manager, app_id, app, group, proxy_id, endpoint_id, client_host):
        from src.services.port_allocator import suggest_ports

        if (
            endpoint_id is not None
            or len(group.bindings) != 1
            or group.protocol != "tcp"
            or not group.domain_scheme
            or not group.container_port
            or group.configured_port
            or group.mapped_port
        ):
            raise CustomException(
                409, "Conflict", "A recommended port can only replace the last domain on an unpublished local service."
            )
        hostname = urlsplit(f"//{client_host}").hostname
        if not hostname or hostname in group.bindings[0].domain_names or not re.fullmatch(r"[a-zA-Z0-9.:-]+", hostname):
            raise CustomException(
                409, "Conflict", "Open the console using a different server address before publishing a port."
            )
        repository = GiteaManager()
        path = "docker-compose.yml"
        original = repository.read_repo_text_file(app_id, path)
        port = suggest_ports([group.service], [["tcp"]])[0]["port"]
        if port is None:
            raise CustomException(409, "Conflict", "No free port is available in the configured range.")
        updated_compose = add_compose_port_mapping(
            original["content"],
            group.service,
            f"{port}:{group.container_port}/tcp",
            lambda service: bool(self._configured_service_port(service, group.container_port)),
        )
        if updated_compose is None:
            raise CustomException(409, "Conflict", "The installed port configuration has changed.")
        update = repository.write_repo_text_file(app_id, path, updated_compose, sha=original["sha"])
        address = f"[{hostname}]" if ":" in hostname else hostname
        direct_url = f"{group.domain_scheme}://{address}:{port}"
        env_write = None
        try:
            if group.domain_updates_environment:
                env_write = self._write_declared_domain_environment(
                    app_id,
                    app,
                    group,
                    None,
                    None,
                    direct_url=direct_url,
                )
            asyncio.run(manager.redeploy_app(app_id, False, endpoint_id))
            ProxyManager().remove_proxy_host_by_id(proxy_id)
        except Exception:
            try:
                repository.write_repo_text_file(app_id, path, original["content"], sha=update["sha"])
                if env_write:
                    env_original, env_update = env_write
                    repository.write_repo_text_file(app_id, ".env", env_original["content"], sha=env_update["sha"])
                asyncio.run(manager.redeploy_app(app_id, False, endpoint_id))
            except Exception:
                logger.error(f"Could not restore the access configuration for {app_id}")
            raise

    def _publish_wordpress_fallback(self, manager, app_id, app, profile, endpoint_id, client_host, current_host, remaining):
        from src.services.port_allocator import suggest_ports

        if remaining or endpoint_id is not None or not client_host:
            raise CustomException(409, "Conflict", "A recommended port can only replace the last domain on the local server.")
        hostname = urlsplit(f"//{client_host}").hostname
        if (
            not hostname
            or hostname in (current_host.get("domain_names") or [])
            or not re.fullmatch(r"[a-zA-Z0-9.:-]+", hostname)
        ):
            raise CustomException(
                409, "Conflict", "Open the console using a different server address before publishing a port."
            )
        overview = self.get_access_overview(app_id, endpoint_id, public_host=hostname)
        group = next(
            (
                item
                for item in overview.service_groups
                if any(binding.proxy_id == current_host.get("id") for binding in item.bindings)
            ),
            None,
        )
        if (
            group is None
            or group.service != "wordpress"
            or not group.container_port
            or current_host.get("forward_host") != group.forward_host
            or str(current_host.get("forward_port")) != str(group.container_port)
            or group.mapped_port
            or group.configured_port
        ):
            raise CustomException(409, "Conflict", "WordPress already has a port mapping or the Web port is unavailable.")
        port = suggest_ports([group.service], [["tcp"]])[0]["port"]
        if port is None:
            raise CustomException(409, "Conflict", "No free port is available in the configured range.")
        address = f"[{hostname}]" if ":" in hostname else hostname
        manager._write_wordpress_service_url(
            app_id,
            f"http://{address}:{port}",
            False,
            endpoint_id,
            publish_port=port,
            after_deploy=lambda: ProxyManager().remove_proxy_host_by_id(current_host["id"]),
        )

    @staticmethod
    def _direct_access_url(group, public_host: str | None) -> str | None:
        port = group.configured_port or group.mapped_port
        if not port or not public_host:
            return None
        if any(public_host in (binding.domain_names or []) for binding in group.bindings):
            return None
        scheme = group.domain_scheme or "http"
        if scheme not in ("http", "https"):
            scheme = "http"
        host = f"[{public_host}]" if ":" in public_host and not public_host.startswith("[") else public_host
        return f"{scheme}://{host}:{port}"

    def _delete_declared_domain_binding(
        self,
        app_id,
        app,
        group,
        proxy_id,
        *,
        allow_internal=False,
        replacement_domain=None,
        manager=None,
        endpoint_id=None,
        public_host: str | None = None,
    ) -> bool:
        write = None
        deleting_primary = (group.can_set_primary_domain or group.domain_updates_environment) and any(
            binding.proxy_id == proxy_id and group.primary_domain in binding.domain_names for binding in group.bindings
        )
        if replacement_domain and not deleting_primary:
            raise CustomException(409, "Conflict", "The current Root URL has changed. Refresh and try again.")
        remaining = next(
            (
                binding
                for binding in group.bindings
                if binding.proxy_id != proxy_id
                and binding.enabled
                and binding.domain_names
                and (not replacement_domain or replacement_domain in binding.domain_names)
            ),
            None,
        )
        if replacement_domain and remaining is None:
            raise CustomException(409, "Conflict", "The replacement domain is no longer available.")
        new_primary_proxy_id = None
        new_primary_domain = None
        if deleting_primary:
            if remaining is not None:
                primary_domain = replacement_domain or remaining.domain_names[0]
                new_primary_proxy_id, new_primary_domain = remaining.proxy_id, primary_domain
                if group.domain_updates_environment:
                    write = self._write_declared_domain_environment(
                        app_id,
                        app,
                        group,
                        primary_domain,
                        remaining.certificate_id,
                    )
            else:
                direct_url = next(
                    (entry.direct_url for entry in group.entries if entry.direct_url), None
                ) or self._direct_access_url(group, public_host)
                if direct_url is None and not (allow_internal or group.configured_port or group.mapped_port):
                    raise CustomException(
                        409,
                        "Conflict",
                        "Set up a replacement domain or a reachable published port before deleting this binding.",
                    )
                if group.domain_updates_environment:
                    write = self._write_declared_domain_environment(
                        app_id,
                        app,
                        group,
                        None,
                        None,
                        direct_url=direct_url,
                        clear=direct_url is None,
                    )
        redeploy_attempted = False
        proxy_manager = ProxyManager()
        try:
            if new_primary_proxy_id is not None and new_primary_domain:
                proxy_manager.set_primary_domain(new_primary_proxy_id, new_primary_domain)
            if write is not None and manager is not None:
                redeploy_attempted = True
                self._redeploy_after_domain_change(manager, app_id, endpoint_id)
            proxy_manager.remove_proxy_host_by_id(proxy_id)
        except Exception:
            if write is not None:
                try:
                    GiteaManager().write_repo_text_file(app_id, ".env", write[0]["content"], sha=write[1]["sha"])
                except Exception:
                    logger.error(f"Could not restore .env after domain deletion failed for {app_id}")
            if redeploy_attempted:
                try:
                    self._redeploy_after_domain_change(manager, app_id, endpoint_id)
                except Exception:
                    logger.error(f"Could not redeploy the original domain configuration for {app_id}")
            raise
        return False

    def _sync_wordpress_domain_url(
        self,
        manager,
        app_id,
        app,
        profile,
        endpoint_id,
        hosts=None,
        *,
        require_replacement=False,
        replacement_domain=None,
        configured_port=None,
        public_host: str | None = None,
    ) -> None:
        from src.services.installed_app_state import read_installed_env

        env = read_installed_env(app_id)
        hosts = self._get_proxy_hosts(app_id, profile) if hosts is None else hosts
        routes = [
            (domain, host.get("certificate_id"))
            for host in hosts
            if host.get("enabled", True)
            and host.get("forward_host") == profile.forward_host
            and host.get("forward_port") == profile.forward_port
            for domain in host.get("domain_names", [])
        ]
        current = urlsplit(env.get("WP_HOME", "")).hostname
        if replacement_domain:
            routes = [route for route in routes if route[0] == replacement_domain]
            if not routes:
                raise CustomException(409, "Conflict", "The replacement domain is no longer available.")
        if routes:
            domain, certificate = next((route for route in routes if route[0] == current), routes[0])
            manager._write_wordpress_service_url(app_id, f"{'https' if certificate else 'http'}://{domain}", True, endpoint_id)
        elif require_replacement:
            overview = self.get_access_overview(app_id, endpoint_id, public_host=public_host)
            group = next((item for item in overview.service_groups if item.service == "wordpress"), None)
            direct = next((entry.direct_url for entry in (group.entries if group else []) if entry.direct_url), None)
            if direct is None and group is not None:
                direct = self._direct_access_url(group, public_host) or ""
            if not direct:
                raise CustomException(
                    409,
                    "Conflict",
                    "Add another domain or configure a usable published site address before deleting the last WordPress domain.",
                )
            manager._write_wordpress_service_url(app_id, direct, False, endpoint_id)

    def issue_letsencrypt_certificate(
        self,
        app_id: str,
        email: str,
        domain_names: list[str],
        proxy_id: Optional[int],
        endpoint_id: int | None = None,
    ) -> dict:
        app = AppManger().get_app_by_id(app_id, endpoint_id)
        profile = self._resolve_profile(app_id, app)
        proxy_hosts = self._get_proxy_hosts(app_id, profile)
        proxy_hosts = self._include_declared_certificate_target(app_id, endpoint_id, proxy_id, proxy_hosts)
        target_proxy_id = self._resolve_certificate_target_proxy_id(app_id, proxy_id, proxy_hosts)
        require_https = bool(getattr(profile, "require_https", False) or getattr(profile, "default_scheme", "http") == "https")
        proxy_manager = ProxyManager()
        try:
            certificate: dict[str, Any] = proxy_manager.request_letsencrypt_certificate(
                email,
                domain_names,
                target_proxy_id,
                ssl_forced=True if require_https else None,
            )
            return certificate
        except Exception as exc:
            if require_https and target_proxy_id is not None and hasattr(proxy_manager, "ensure_inner_certificate"):
                inner_cert = proxy_manager.ensure_inner_certificate()
                if isinstance(inner_cert, dict) and inner_cert.get("id"):
                    proxy_manager.update_proxy_by_app(target_proxy_id, domain_names, inner_cert.get("id"), ssl_forced=True)
                    reason = exc.details if isinstance(exc, CustomException) else str(exc)
                    return {**inner_cert, "fallback": True, "fallback_reason": reason}
            raise

    def upload_custom_certificate(
        self,
        app_id: str,
        nice_name: str,
        certificate_pem: str,
        key_pem: str,
        proxy_id: Optional[int],
        domain_names: Optional[list[str]],
        endpoint_id: int | None = None,
    ) -> dict:
        app = AppManger().get_app_by_id(app_id, endpoint_id)
        profile = self._resolve_profile(app_id, app)
        proxy_hosts = self._get_proxy_hosts(app_id, profile)
        proxy_hosts = self._include_declared_certificate_target(app_id, endpoint_id, proxy_id, proxy_hosts)
        target_proxy_id = self._resolve_certificate_target_proxy_id(app_id, proxy_id, proxy_hosts)
        binding_domains = domain_names or []
        require_https = bool(getattr(profile, "require_https", False) or getattr(profile, "default_scheme", "http") == "https")
        uploaded: dict[str, Any] = ProxyManager().upload_custom_certificate(
            nice_name=nice_name,
            certificate_pem=certificate_pem,
            key_pem=key_pem,
            proxy_id=target_proxy_id,
            domain_names=binding_domains if binding_domains and target_proxy_id else None,
            ssl_forced=True if require_https else None,
        )
        return uploaded

    def _include_declared_certificate_target(self, app_id, endpoint_id, proxy_id, proxy_hosts):
        if proxy_id is not None and not any(host.get("id") == proxy_id for host in proxy_hosts):
            overview = self.get_access_overview(app_id, endpoint_id)
            if any(
                binding.proxy_id == proxy_id
                for group in overview.service_groups
                if group.domain_scheme
                for binding in group.bindings
            ):
                return [*proxy_hosts, {"id": proxy_id}]
        return proxy_hosts

    def _resolve_certificate_target_proxy_id(
        self,
        app_id: str,
        proxy_id: Optional[int],
        proxy_hosts: list[dict[str, Any]],
    ) -> Optional[int]:
        if proxy_id is not None:
            current_host = next((host for host in proxy_hosts if host.get("id") == proxy_id), None)
            if current_host is None:
                raise CustomException(404, "Invalid Request", f"Proxy ID:{proxy_id} Not Found")
            return proxy_id

        if len(proxy_hosts) == 1:
            return proxy_hosts[0].get("id")

        if len(proxy_hosts) > 1:
            raise CustomException(
                400,
                "Invalid Request",
                f"Multiple domain bindings exist for {app_id}; specify proxy_id to avoid overwriting another binding",
            )

        return None

    @staticmethod
    def _resolve_default_scheme(app: Any) -> Literal["http", "https"]:
        env = getattr(app, "env", None) or {}
        if env.get("W9_HTTPS_PORT") and not env.get("W9_HTTP_PORT"):
            return "https"
        return "http"

    def _resolve_declared_profile(
        self, app_id: str, app: Any, template: dict, snapshot: InstalledAppSnapshot | None = None
    ) -> AppAccessProfile:
        declared_services = template.get("services")
        declarations = declared_services if isinstance(declared_services, dict) else {}
        file_env = read_installed_env(app_id, snapshot)
        env = {**file_env, **(getattr(app, "env", None) or {})}
        for declaration in declarations.values():
            if not isinstance(declaration, dict) or declaration.get("scope") != "public":
                continue
            for port in declaration.get("ports") or []:
                if not isinstance(port, dict) or port.get("protocol", "tcp") != "tcp":
                    continue
                endpoints = [
                    item
                    for item in port.get("endpoints") or []
                    if isinstance(item, dict) and isinstance(item.get("scheme"), str)
                ]
                web_endpoint = next((item for item in endpoints if item.get("scheme") in {"http", "https", "ws", "wss"}), None)
                if web_endpoint is None:
                    continue
                number = self._resolve_declared_port(port.get("port"), env)
                if number is None:
                    continue
                scheme: Literal["http", "https"] = "https" if web_endpoint.get("scheme") in {"https", "wss"} else "http"
                require_https = bool(port.get("requireHttps") or scheme == "https")
                return AppAccessProfile(
                    enabled=True,
                    source="builtin",
                    locked=True,
                    forward_host=app_id,
                    forward_port=number,
                    forward_scheme=scheme,
                    default_scheme="https" if require_https else scheme,
                    require_https=require_https,
                )
        return AppAccessProfile(enabled=False, source="builtin", locked=True, default_scheme="http", require_https=False)

    def _resolve_compose_profile(self, app_id: str, app: Any) -> AppAccessProfile:
        try:
            hosts = ProxyManager().get_proxy_host_by_app(app_id) or []
        except Exception:
            hosts = []
        host = next((item for item in hosts if item.get("enabled", True)), None)
        if host is not None and isinstance(host.get("forward_port"), int):
            scheme: Literal["http", "https"] = "https" if host.get("forward_scheme") == "https" else "http"
            return AppAccessProfile(
                enabled=True,
                source="builtin",
                locked=True,
                forward_host=host.get("forward_host") or app_id,
                forward_port=host.get("forward_port"),
                forward_scheme=scheme,
                default_scheme=scheme,
                require_https=(scheme == "https"),
            )
        for container in getattr(app, "containers", None) or []:
            name = self._get_container_name(container)
            if not name:
                continue
            for entry in container.get("Ports") or []:
                if not isinstance(entry, dict):
                    continue
                private_port = entry.get("PrivatePort")
                if isinstance(private_port, int) and isinstance(entry.get("PublicPort"), int):
                    return AppAccessProfile(
                        enabled=True,
                        source="builtin",
                        locked=True,
                        forward_host=name,
                        forward_port=private_port,
                        forward_scheme="http",
                        default_scheme="http",
                        require_https=False,
                    )
        return AppAccessProfile(enabled=False, source="unknown", locked=False, default_scheme="http", require_https=False)

    def _resolve_profile(
        self, app_id: str, app: Any, template: dict | None = None, snapshot: InstalledAppSnapshot | None = None
    ) -> AppAccessProfile:
        template = template if template is not None else self._read_template(app_id)
        if is_declared_template(template):
            return self._resolve_declared_profile(app_id, app, template, snapshot)
        builtin = self._resolve_builtin_profile(app_id, app, template)
        if builtin is not None:
            return builtin

        if not template:
            return self._resolve_compose_profile(app_id, app)

        default_scheme = self._resolve_default_scheme(app)
        native_mysql = getattr(app, "app_name", None) == "mysql" and self._is_native_mysql(template)
        stored = None if native_mysql else self._read_profile(app_id)
        if stored is None:
            return AppAccessProfile(
                enabled=False,
                source="unknown",
                locked=False,
                default_scheme=default_scheme,
                require_https=(default_scheme == "https"),
            )

        forward_scheme: Literal["http", "https"] = "https" if stored.get("forward_scheme") == "https" else "http"
        effective_default_scheme: Literal["http", "https"] = (
            "https" if (default_scheme == "https" or forward_scheme == "https") else "http"
        )
        return AppAccessProfile(
            enabled=bool(stored.get("enabled")),
            source="profile",
            locked=False,
            forward_host=stored.get("forward_host"),
            forward_port=stored.get("forward_port"),
            forward_scheme=forward_scheme,
            default_scheme=effective_default_scheme,
            require_https=(effective_default_scheme == "https"),
        )

    def _resolve_builtin_profile(self, app_id: str, app: Any, template: dict | None = None) -> AppAccessProfile | None:
        env = app.env or {}
        http_port = env.get("W9_HTTP_PORT")
        https_port = env.get("W9_HTTPS_PORT")
        default_scheme = self._resolve_default_scheme(app)
        require_https = default_scheme == "https"
        if http_port:
            return AppAccessProfile(
                enabled=True,
                source="builtin",
                locked=True,
                forward_host=app_id,
                forward_port=int(http_port),
                forward_scheme="http",
                default_scheme=default_scheme,
                require_https=require_https,
            )
        if https_port:
            return AppAccessProfile(
                enabled=True,
                source="builtin",
                locked=True,
                forward_host=app_id,
                forward_port=int(https_port),
                forward_scheme="https",
                default_scheme="https",
                require_https=True,
            )
        return None

    def _build_candidates(self, containers: list[dict[str, Any]]) -> list[AppAccessCandidate]:
        candidates: list[AppAccessCandidate] = []
        seen: set[tuple[str, int]] = set()
        for container in containers:
            container_name = self._get_container_name(container)
            if not container_name:
                continue
            private_ports: list[int] = []
            published_ports: list[str] = []
            for port_entry in container.get("Ports") or []:
                if not isinstance(port_entry, dict):
                    continue
                private_port = port_entry.get("PrivatePort")
                public_port = port_entry.get("PublicPort")
                if isinstance(private_port, int):
                    private_ports.append(private_port)
                    if isinstance(public_port, int):
                        published_ports.append(f"{public_port}:{private_port}")
            for private_port in sorted(set(private_ports)):
                key = (container_name, private_port)
                if key in seen:
                    continue
                seen.add(key)
                candidates.append(
                    AppAccessCandidate(
                        container_name=container_name,
                        forward_host=container_name,
                        forward_port=private_port,
                        published_ports=published_ports,
                    )
                )
        return candidates

    def _get_proxy_hosts(
        self,
        app_id: str,
        profile: AppAccessProfile,
        targets: set[str] | None = None,
        proxy_manager: ProxyManager | None = None,
        proxy_hosts: list[dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        aliases = {app_id, *(targets or ())}
        if profile.forward_host:
            aliases.add(profile.forward_host)
        if proxy_hosts is None:
            proxy_hosts = (proxy_manager or ProxyManager()).get_proxy_hosts()
        return [host for host in proxy_hosts if host.get("forward_host") in aliases]

    def _read_profile(self, app_id: str) -> Optional[dict[str, Any]]:
        raw_content = GiteaManager().get_file_raw_from_repo(app_id, ACCESS_PROFILE_PATH)
        if raw_content is None:
            return None
        try:
            payload = json.loads(raw_content)
        except json.JSONDecodeError as exc:
            logger.error(f"Invalid access profile for app:{app_id}: {exc}")
            raise CustomException(500, "Invalid Request", "Stored access profile is invalid") from exc
        if not isinstance(payload, dict):
            raise CustomException(500, "Invalid Request", "Stored access profile is invalid")
        return payload

    def _write_profile(self, app_id: str, payload: dict[str, Any]) -> None:
        manager = GiteaManager()
        encoded_content = base64.b64encode(json.dumps(payload, ensure_ascii=True, indent=2).encode("utf-8")).decode("utf-8")
        existing = manager.get_file_content_from_repo(app_id, ACCESS_PROFILE_PATH)
        if existing is None:
            manager.create_file_in_repo(app_id, ACCESS_PROFILE_PATH, encoded_content)
            return
        manager.update_file_in_repo(app_id, ACCESS_PROFILE_PATH, encoded_content, existing["sha"])

    @staticmethod
    def _get_container_name(container: dict[str, Any]) -> str:
        names = container.get("Names")
        if isinstance(names, list) and names:
            primary_name = names[0]
            if isinstance(primary_name, str) and primary_name.strip():
                return primary_name.lstrip("/")
        name = container.get("Name") or container.get("name")
        if isinstance(name, str) and name.strip():
            return name.lstrip("/")
        return ""
