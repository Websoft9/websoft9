"""Host port suggestion and availability checks for app installation."""

from __future__ import annotations

import configparser
import re
from collections.abc import Collection

import docker

from src.core.logger import logger
from src.core.runtime_paths import resolve_apphub_config_path
from src.services.app_status import list_install_tasks_readonly
from src.services.port_claims import PORT_PROTOCOLS, PortBinding, expand_port_claim

DEFAULT_PORT_RANGE = (9001, 9099)
DEFAULT_PORT_RANGE_VALUE = "9001-9099"
_PORT_RANGE_PATTERN = re.compile(r"^\s*(\d{1,5})\s*-\s*(\d{1,5})\s*$")


def read_port_range() -> tuple[int, int]:
    """Read the configurable host port range from config.ini, falling back to the default."""
    try:
        config = configparser.ConfigParser()
        config.read(resolve_apphub_config_path("config.ini"), encoding="utf-8")
        raw_value = config.get("port_allocation", "range", fallback="")
        match = _PORT_RANGE_PATTERN.match(raw_value or "")
        if match:
            minimum, maximum = int(match.group(1)), int(match.group(2))
            if 1 <= minimum <= maximum <= 65535:
                return minimum, maximum
            logger.warning(f"Configured port range is out of bounds: {raw_value}")
    except Exception as exc:
        logger.warning(f"Could not read the configured port range: {exc}")

    return DEFAULT_PORT_RANGE


def _container_port_sources() -> dict[PortBinding, str]:
    """Host ports configured by any container, including stopped ones.

    Stopped applications keep their port bindings, so their ports must not be
    handed out to another application even while they are not running.
    """
    sources: dict[PortBinding, str] = {}
    try:
        client = docker.from_env()
        for container in client.containers.list(all=True):
            bindings = (container.attrs.get("HostConfig") or {}).get("PortBindings") or {}
            for binding, rules in bindings.items():
                protocol = binding.partition("/")[2]
                if not rules:
                    continue
                for rule in rules:
                    host_port = rule.get("HostPort")
                    for claim in expand_port_claim(f"{host_port}/{protocol}"):
                        sources[claim] = "container"
    except Exception as exc:
        logger.warning(f"Could not scan container port bindings: {exc}")
    return sources


def _installing_port_sources() -> dict[PortBinding, str]:
    """Ports reserved by applications that are currently being installed."""
    sources: dict[PortBinding, str] = {}
    try:
        for _, entry in list_install_tasks_readonly((3,)):
            for port in entry.get("reserved_ports") or set():
                for claim in expand_port_claim(port):
                    sources[claim] = "installing"
    except Exception as exc:
        logger.warning(f"Could not scan installing app ports: {exc}")
    return sources


def collect_port_binding_sources() -> dict[PortBinding, str]:
    """Return the host ports that are not available, mapped to the claiming source."""
    return {**_container_port_sources(), **_installing_port_sources()}


def collect_port_sources() -> dict[int, str]:
    sources = collect_port_binding_sources()
    by_port = {port: source for (port, _), source in sources.items()}
    by_port.update({port: source for (port, _), source in sources.items() if source == "installing"})
    return by_port


def suggest_ports(
    keys: list[str],
    protocols: list[list[str] | None] | None = None,
    exclude: Collection[int] = (),
) -> list[dict]:
    """Assign one free host port per install setting key, in the given order.

    Every port comes from the configured range: template defaults are ignored
    so install forms never suggest ports that fall outside the range. Ports
    already claimed (containers, installing apps), reserved by the caller, or
    assigned earlier in this batch are skipped. When the range is exhausted the
    suggested port is None so the UI can ask the operator for a manual value.
    """
    minimum, maximum = read_port_range()
    used = (
        set(collect_port_binding_sources())
        if protocols is not None
        else {(port, protocol) for port in collect_port_sources() for protocol in PORT_PROTOCOLS}
    )
    # Ports the dialog already holds are claims too: bumping into them by hand would hand out a
    # port that another row shows, and the next increment can land on a taken one.
    for port in exclude:
        if isinstance(port, int) and 1 <= port <= 65535:
            used.update((port, protocol) for protocol in PORT_PROTOCOLS)
    suggestions: list[dict] = []

    for index, key in enumerate(keys):
        requested = (protocols[index] if protocols is not None else None) or PORT_PROTOCOLS
        suggested: int | None = None
        for candidate in range(minimum, maximum + 1):
            claims = {(candidate, protocol) for protocol in requested}
            if claims.isdisjoint(used):
                suggested = candidate
                used.update(claims)
                break
        suggestions.append(
            {
                "key": key,
                "port": suggested,
            }
        )

    return suggestions


def check_ports(ports: list[int], protocol: str | None = None) -> list[dict]:
    """Check whether each host port is currently free."""
    sources = (
        collect_port_sources()
        if protocol is None
        else {
            port: source
            for (port, binding_protocol), source in collect_port_binding_sources().items()
            if binding_protocol == protocol
        }
    )
    results: list[dict] = []
    for port in ports:
        reason = sources.get(port)
        results.append(
            {
                "port": port,
                "available": reason is None,
                "reason": reason,
            }
        )
    return results
