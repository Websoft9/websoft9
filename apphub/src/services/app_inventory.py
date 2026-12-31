from __future__ import annotations

from typing import Any

STATUS_NAME_BY_CODE = {
    0: "unknown",
    1: "active",
    2: "inactive",
    3: "installing",
    4: "error",
    6: "cancelled",
}


def resolve_app_type(app: Any) -> str:
    if bool(getattr(app, "is_compose_app", False)):
        return "compose"
    if bool(getattr(app, "app_official", False)) or bool(getattr(app, "app_name", None)):
        return "store"
    return "external"


def resolve_app_status(app: Any) -> dict[str, Any]:
    raw_status = getattr(app, "status", None)
    code = int(raw_status) if isinstance(raw_status, int) else 0
    return {
        "code": code,
        "name": STATUS_NAME_BY_CODE.get(code, "unknown"),
    }


def summarize_ports(raw_ports: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_ports, list):
        return []
    ports: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()
    for item in raw_ports:
        if not isinstance(item, dict):
            continue
        private_port = item.get("PrivatePort")
        if not isinstance(private_port, int):
            continue
        public_port = item.get("PublicPort")
        protocol = str(item.get("Type") or item.get("Protocol") or "tcp").lower()
        ip = str(item.get("IP") or "").strip()
        key = (private_port, public_port if isinstance(public_port, int) else None, protocol, ip)
        if key in seen:
            continue
        seen.add(key)
        port: dict[str, Any] = {"private_port": private_port, "protocol": protocol}
        if isinstance(public_port, int):
            port["public_port"] = public_port
        if ip:
            port["ip"] = ip
        ports.append(port)
    return ports


def resolve_published_ports(app: Any) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    seen: set[tuple[int, int, str]] = set()
    for container in getattr(app, "containers", None) or []:
        if not isinstance(container, dict):
            continue
        for port in summarize_ports(container.get("Ports")):
            public_port = port.get("public_port")
            private_port = port.get("private_port")
            if not isinstance(public_port, int) or not isinstance(private_port, int):
                continue
            if port.get("ip") in {"127.0.0.1", "::1"}:
                continue
            key = (private_port, public_port, str(port.get("protocol") or "tcp"))
            if key in seen:
                continue
            seen.add(key)
            result.append(
                {
                    "private_port": private_port,
                    "public_port": public_port,
                    "protocol": key[2],
                }
            )
    return result


def summarize_container(container: dict[str, Any]) -> dict[str, Any]:
    names = container.get("Names")
    raw_name = names[0] if isinstance(names, list) and names else container.get("Name") or ""
    state_obj = container.get("State")
    if isinstance(state_obj, dict):
        state = str(state_obj.get("Status") or "").strip() or None
        health = str((state_obj.get("Health") or {}).get("Status") or "").strip() or None
        exit_code = state_obj.get("ExitCode")
        oom_killed = state_obj.get("OOMKilled")
    else:
        state = str(state_obj or "").strip() or None
        status_text = str(container.get("Status") or "")
        health = (
            "healthy"
            if "(healthy)" in status_text.lower()
            else ("unhealthy" if "(unhealthy)" in status_text.lower() else None)
        )
        exit_code = None
        oom_killed = None
    return {
        "id": container.get("Id") or container.get("ID"),
        "name": str(raw_name).lstrip("/") or None,
        "image": container.get("Image"),
        "state": state,
        "status": container.get("Status"),
        "health": health,
        "exit_code": exit_code,
        "oom_killed": oom_killed,
        "ports": summarize_ports(container.get("Ports")),
    }


def summarize_volume(volume: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": volume.get("Name") or volume.get("name"),
        "driver": volume.get("Driver") or volume.get("driver"),
    }


def summarize_domain(domain: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": domain.get("id"),
        "domain_names": domain.get("domain_names") or [],
        "forward_scheme": domain.get("forward_scheme"),
        "forward_host": domain.get("forward_host"),
        "forward_port": domain.get("forward_port"),
        "certificate_id": domain.get("certificate_id"),
        "ssl_forced": domain.get("ssl_forced"),
    }


def resolve_runtime_status(app: Any) -> str:
    status_name = resolve_app_status(app).get("name") or "unknown"
    if status_name != "active":
        return status_name
    containers = getattr(app, "containers", None) or []
    states: list[str] = []
    for container in containers:
        if not isinstance(container, dict):
            continue
        state_obj = container.get("State")
        if isinstance(state_obj, dict):
            state_obj = state_obj.get("Status")
        state = str(state_obj or container.get("state") or "").strip().lower()
        if state:
            states.append(state)
    if any(state in {"running", "healthy"} for state in states):
        return "active"
    if states and all(state in {"exited", "stopped", "created"} for state in states):
        return "inactive"
    return status_name


def serialize_app_item(app: Any) -> dict[str, Any]:
    return {
        "app_id": getattr(app, "app_id", None),
        "endpoint_id": getattr(app, "endpointId", None),
        "type": resolve_app_type(app),
        "status": resolve_app_status(app),
        "runtime_status": resolve_runtime_status(app),
        "published_ports": resolve_published_ports(app),
        "app_name": getattr(app, "app_name", None),
        "app_dist": getattr(app, "app_dist", None),
        "version": getattr(app, "app_version", None),
        "proxy_enabled": bool(getattr(app, "proxy_enabled", False)),
        "tracking_id": getattr(app, "tracking_id", None),
        "phase": getattr(app, "phase", None),
        "cancel_requested": bool(getattr(app, "cancel_requested", False)),
        "error": getattr(app, "error", None),
    }


def serialize_app_detail(app: Any) -> dict[str, Any]:
    containers = getattr(app, "containers", None) or []
    volumes = getattr(app, "volumes", None) or []
    domains = getattr(app, "domain_names", None) or []
    env = getattr(app, "env", None) or {}
    return {
        "app": serialize_app_item(app),
        "containers": [summarize_container(item) for item in containers if isinstance(item, dict)],
        "volumes": [summarize_volume(item) for item in volumes if isinstance(item, dict)],
        "domains": [summarize_domain(item) for item in domains if isinstance(item, dict)],
        "env_keys": sorted(str(key) for key in env) if isinstance(env, dict) else [],
        "logs": getattr(app, "logs", None) or [],
    }


__all__ = [
    "STATUS_NAME_BY_CODE",
    "resolve_app_type",
    "resolve_app_status",
    "summarize_ports",
    "resolve_published_ports",
    "summarize_container",
    "summarize_volume",
    "summarize_domain",
    "resolve_runtime_status",
    "serialize_app_item",
    "serialize_app_detail",
]
