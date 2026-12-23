"""Rewrite published ports of installed service groups inside a Compose file.

Service package installs write literal host ports into ``docker-compose.yml``. The
console lets an operator open, move, or close those host ports after installation,
so the backend has to update the repository file and redeploy the stack. Editing
the YAML with ``ruamel.yaml`` keeps comments and the surrounding layout intact.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Optional

from ruamel.yaml import YAML
from ruamel.yaml.scalarstring import DoubleQuotedScalarString

from src.services.compose_format import format_compose_document, load_compose_document

PORT_PROTOCOLS = ("tcp", "udp")
_COMPOSE_MAPPING = re.compile(r"(?:.*:)?([0-9]+):([0-9]+)(?:/(tcp|udp))?$")


@dataclass(frozen=True)
class PortChange:
    service: str
    container_port: int
    protocol: str
    mapped_port: Optional[int]
    container_port_after: Optional[int] = None


def _protocol_of(entry) -> str:
    if isinstance(entry, dict):
        return str(entry.get("protocol") or "tcp").strip().lower() or "tcp"
    return "tcp"


def _target_of(entry) -> Optional[tuple[int, str]]:
    """Return ``(container_port, protocol)`` for one Compose port entry."""
    if isinstance(entry, dict):
        target = str(entry.get("target") or "").strip()
        if not target.isdigit():
            return None
        protocol = str(entry.get("protocol") or "tcp").strip().lower() or "tcp"
        return int(target), protocol
    text = str(entry).strip()
    if not text:
        return None
    protocol = "tcp"
    body = text
    if "/" in text:
        body, _, raw_protocol = text.rpartition("/")
        protocol = raw_protocol.strip().lower() or "tcp"
    # A published mapping is `[host_ip:]host_port:container_port`; the container
    # port is last.
    container = body.rsplit(":", 1)[-1].strip()
    if not container.isdigit():
        return None
    return int(container), protocol


def _published_port_of(entry) -> Optional[int]:
    """Return the host port of a simple published mapping, or ``None``."""
    if isinstance(entry, dict):
        published = str(entry.get("published") or "").strip()
        if published.isdigit():
            port = int(published)
            return port if 1 <= port <= 65535 else None
        return None
    text = str(entry).strip()
    if not text or "/" in text:
        text = text.rpartition("/")[0] if "/" in text else text
    match = _COMPOSE_MAPPING.fullmatch(text.strip())
    if not match:
        return None
    port = int(match.group(1))
    return port if 1 <= port <= 65535 else None


def rewrite_group_ports(compose_text: str, changes: Iterable[PortChange]) -> str:
    """Return ``compose_text`` with every requested group port updated.

    ``mapped_port=None`` removes only that group's mapping, so a service that
    publishes several access groups keeps the others untouched.
    """
    normalized: dict[str, list[PortChange]] = {}
    seen: set[tuple[str, int, str]] = set()
    for change in changes:
        protocol = (change.protocol or "tcp").strip().lower() or "tcp"
        if protocol not in PORT_PROTOCOLS:
            raise ValueError(f"Unsupported protocol {change.protocol!r}")
        if type(change.container_port) is not int or not 1 <= change.container_port <= 65535:
            raise ValueError(f"Invalid container port {change.container_port!r}")
        if change.mapped_port is not None and (type(change.mapped_port) is not int or not 1 <= change.mapped_port <= 65535):
            raise ValueError(f"Invalid host port {change.mapped_port!r}")
        identity = (change.service, change.container_port, protocol)
        if identity in seen:
            raise ValueError(f"Duplicate port group {change.service}:{change.container_port}/{protocol}")
        seen.add(identity)
        normalized.setdefault(change.service, []).append(
            PortChange(change.service, change.container_port, protocol, change.mapped_port, change.container_port_after)
        )

    document = load_compose_document(compose_text) or {}
    services = document.get("services") if hasattr(document, "get") else None
    if not isinstance(services, dict):
        raise ValueError("docker-compose.yml does not declare services")

    for service, service_changes in normalized.items():
        if service not in services:
            raise ValueError(f"Service {service} is not declared in docker-compose.yml")
        definition = services[service]
        if not hasattr(definition, "get"):
            raise ValueError(f"Service {service} has no valid definition")
        targets = {(change.container_port, change.protocol) for change in service_changes}
        additions = [
            DoubleQuotedScalarString(
                f"{change.mapped_port}:{change.container_port_after or change.container_port}/{change.protocol}"
            )
            for change in service_changes
            if change.mapped_port is not None
        ]
        existing_ports = definition.get("ports")
        if isinstance(existing_ports, list):
            for index in range(len(existing_ports) - 1, -1, -1):
                if _target_of(existing_ports[index]) in targets:
                    del existing_ports[index]
            existing_ports.extend(additions)
            if not existing_ports and "ports" in definition:
                del definition["ports"]
        elif additions:
            definition["ports"] = additions
        elif "ports" in definition:
            del definition["ports"]

    return format_compose_document(document)


def list_published_ports(compose_text: str) -> list[dict]:
    """List every simple published mapping in a Compose file.

    Each item carries ``service``, ``container_port``, ``protocol`` and
    ``host_port``. Long syntax and ranges that cannot be interpreted safely are
    skipped instead of guessed.
    """
    document = YAML(typ="safe").load(compose_text) or {}
    services = document.get("services") if isinstance(document, dict) else None
    if not isinstance(services, dict):
        return []
    published = []
    for service, definition in services.items():
        if not isinstance(definition, dict):
            continue
        for entry in definition.get("ports") or []:
            target = _target_of(entry)
            host_port = _published_port_of(entry)
            if not target or host_port is None:
                continue
            container_port, protocol = target
            if protocol not in PORT_PROTOCOLS:
                continue
            published.append(
                {
                    "service": service,
                    "container_port": container_port,
                    "protocol": protocol,
                    "host_port": host_port,
                }
            )
    return published
