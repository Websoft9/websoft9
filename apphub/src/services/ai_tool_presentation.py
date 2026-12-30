from __future__ import annotations

import json
from typing import Any, Optional

_FRIENDLY_STATES = {
    "active": "running",
    "inactive": "stopped",
    "error": "has a problem",
    "installing": "installing",
    "installed": "installed",
}
_FRIENDLY_HEALTH = {
    "healthy": "healthy",
    "warning": "needs attention",
    "unhealthy": "unhealthy",
}
_FRIENDLY_SERVICE_HEALTH = {
    "healthy": "healthy",
    "degraded": "needs attention",
    "unavailable": "unavailable",
}
_FRIENDLY_SERVICE_RUNTIME = {
    "running": "running",
    "starting": "starting",
    "stopped": "stopped",
    "unavailable": "unavailable",
}
_FRIENDLY_LOG_LEVELS = {
    "inf": "info",
    "info": "info",
    "wrn": "warning",
    "warning": "warning",
    "err": "error",
    "error": "error",
    "ftl": "fatal",
    "fatal": "fatal",
}


def _text(value: Any) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split())


def _status_name(value: Any) -> str:
    if isinstance(value, dict):
        return _text(value.get("name") or value.get("code"))
    return _text(value)


def _state(value: Any) -> str:
    raw = _status_name(value).lower()
    return _FRIENDLY_STATES.get(raw, raw)


def _app_label(app: dict[str, Any]) -> str:
    name = _text(app.get("app_name") or app.get("app_id") or "Application")
    version = _text(app.get("version"))
    return f"{name} {version}".strip()


def _app_identifier(app: dict[str, Any]) -> str:
    app_id = _text(app.get("app_id"))
    return f" ({app_id})" if app_id else ""


def _warning_notes(warnings: Any) -> list[str]:
    if not isinstance(warnings, list):
        return []
    notes = [_text(item) for item in warnings if _text(item)]
    return [f"- {note}" for note in notes[:10]]


def _format_overview(result: dict[str, Any]) -> Optional[str]:
    lines = ["Platform overview:"]
    product = result.get("product") if isinstance(result.get("product"), dict) else {}
    if product:
        version = _text(product.get("version"))
        edition = _text(product.get("edition_name"))
        if version or edition:
            suffix = f" ({edition} edition)" if edition else ""
            lines.append(f"- Product: Websoft9 {version}{suffix}".replace("  ", " ").strip())

    apps = result.get("apps") if isinstance(result.get("apps"), dict) else {}
    if apps:
        installed = apps.get("installed_count")
        parts: list[str] = []
        if apps.get("active_count") is not None:
            parts.append(f"{apps.get('active_count')} running")
        if apps.get("inactive_count") is not None:
            parts.append(f"{apps.get('inactive_count')} stopped")
        if apps.get("installing_count"):
            parts.append(f"{apps.get('installing_count')} installing")
        if apps.get("error_count"):
            parts.append(f"{apps.get('error_count')} with problems")
        if installed is not None:
            line = f"- Applications: {installed} installed"
            if parts:
                line += f" ({', '.join(parts)})"
            lines.append(line)

    services = result.get("services") if isinstance(result.get("services"), dict) else {}
    if services:
        healthy = services.get("healthy_count")
        total = services.get("total_count")
        if healthy is not None and total is not None:
            line = f"- Services: {healthy} of {total} healthy"
            if services.get("degraded_count"):
                line += f", {services.get('degraded_count')} degraded"
            if services.get("unavailable_count"):
                line += f", {services.get('unavailable_count')} unavailable"
            lines.append(line)

    runtime = result.get("runtime") if isinstance(result.get("runtime"), dict) else {}
    if runtime:
        state = _FRIENDLY_HEALTH.get(_text(runtime.get("health_state")).lower(), _text(runtime.get("health_state")))
        metrics: list[str] = []
        if runtime.get("cpu_percent") is not None:
            metrics.append(f"CPU {runtime.get('cpu_percent')}%")
        if runtime.get("memory_percent") is not None:
            metrics.append(f"memory {runtime.get('memory_percent')}%")
        if state or metrics:
            detail = ", ".join(metrics)
            lines.append(f"- Platform runtime: {state or 'available'}{f' ({detail})' if detail else ''}")

    host = result.get("host_runtime") if isinstance(result.get("host_runtime"), dict) else {}
    if host:
        state = _FRIENDLY_HEALTH.get(_text(host.get("health_state")).lower(), _text(host.get("health_state")))
        metrics = []
        if host.get("cpu_percent") is not None:
            metrics.append(f"CPU {host.get('cpu_percent')}%")
        if host.get("memory_percent") is not None:
            metrics.append(f"memory {host.get('memory_percent')}%")
        if host.get("disk_percent") is not None:
            metrics.append(f"disk {host.get('disk_percent')}%")
        if state or metrics:
            detail = ", ".join(metrics)
            lines.append(f"- Host machine: {state or 'available'}{f' ({detail})' if detail else ''}")

    alerts = result.get("alerts")
    if isinstance(alerts, list) and alerts:
        lines.append("- Alerts:")
        lines.extend(f"  - {_text(alert)}" for alert in alerts[:10] if _text(alert))
    elif len(lines) > 1:
        lines.append("- Alerts: none")
    return "\n".join(lines) if len(lines) > 1 else None


def _format_platform_services(result: dict[str, Any]) -> Optional[str]:
    services = result.get("services")
    if not isinstance(services, list):
        return None
    if not services:
        return "No bundled platform services were reported."
    lines = ["Platform services:"]
    for service in services[:20]:
        if not isinstance(service, dict):
            continue
        name = _text(service.get("label") or service.get("key") or "Service")
        key = _text(service.get("key"))
        label = f"{name} ({key})" if key and key != name else name
        runtime_raw = _text(service.get("runtime_state")).lower()
        health_raw = _text(service.get("health_state")).lower()
        runtime = _FRIENDLY_SERVICE_RUNTIME.get(runtime_raw, runtime_raw)
        health = _FRIENDLY_SERVICE_HEALTH.get(health_raw, health_raw)
        details: list[str] = []
        if runtime:
            details.append(runtime)
        if health:
            details.append(health)
        if health_raw and health_raw not in {"healthy", "ok"}:
            runtime_detail = _text(service.get("runtime_detail"))
            if runtime_detail and runtime_detail.lower() not in {runtime_raw, runtime, health_raw, health}:
                details.append(runtime_detail)
        issues: list[str] = []
        indicators = service.get("indicators")
        if isinstance(indicators, list):
            for indicator in indicators[:10]:
                if not isinstance(indicator, dict):
                    continue
                status = _text(indicator.get("status")).lower()
                if not status or status in {"ok", "healthy"}:
                    continue
                detail = _text(indicator.get("value") or indicator.get("detail") or status)
                if detail:
                    issues.append(detail)
        if issues:
            details.append(f"issue: {'; '.join(issues)}")
        line = f"- {label}: {'; '.join(details)}" if details else f"- {label}"
        lines.append(line)
    notes = _warning_notes(result.get("warnings"))
    if notes:
        lines.append("Additional notes:")
        lines.extend(notes)
    return "\n".join(lines)


def _format_platform_logs(result: dict[str, Any]) -> Optional[str]:
    entries = result.get("entries")
    if not isinstance(entries, list):
        return None
    unavailable = _text(result.get("unavailable_reason"))
    if unavailable:
        return f"{unavailable}."
    if not entries:
        return "No matching platform logs were found."
    source = _text(result.get("source")).lower()
    service_key = _text(result.get("service_key"))
    if source == "service":
        title = f"Recent logs for service {service_key}" if service_key else "Recent service logs"
    else:
        title = "Recent platform runtime logs"
    filter_parts: list[str] = []
    time_range = _text(result.get("time_range"))
    level_filter = _text(result.get("level"))
    keyword = _text(result.get("keyword"))
    if time_range:
        filter_parts.append(f"last {time_range}")
    if level_filter:
        filter_parts.append(level_filter)
    if keyword:
        filter_parts.append(f"keyword '{keyword}'")
    suffix = f" ({len(entries)} entries{', ' + ', '.join(filter_parts) if filter_parts else ''}):"
    lines = [f"{title}{suffix}"]
    for entry in entries[:50]:
        if not isinstance(entry, dict):
            continue
        timestamp = _text(entry.get("timestamp"))
        raw_level = _text(entry.get("level")).lower()
        level = _FRIENDLY_LOG_LEVELS.get(raw_level, raw_level)
        source_name = _text(entry.get("source"))
        message = _text(entry.get("message"))
        if not message:
            continue
        prefix = f"- {timestamp}" if timestamp else "-"
        if level:
            prefix += f" [{level}]"
        if source_name:
            prefix += f" {source_name}:"
        lines.append(f"{prefix} {message}".rstrip())
    if result.get("truncated"):
        lines.append("Log results were truncated.")
    notes = _warning_notes(result.get("warnings"))
    if notes:
        lines.append("Additional notes:")
        lines.extend(notes)
    return "\n".join(lines)


def _format_bytes(value: Any) -> str:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return ""
    if value < 1024:
        return f"{value} B"
    size = float(value)
    for unit in ("KB", "MB", "GB", "TB"):
        size /= 1024.0
        if size < 1024 or unit == "TB":
            return f"{size:.1f} {unit}" if size < 10 else f"{size:.0f} {unit}"
    return ""


def _format_volumes(result: dict[str, Any]) -> Optional[str]:
    items = result.get("items")
    if not isinstance(items, list):
        return None
    app_id = _text(result.get("app_id")) or "application"
    if not items:
        return f"No volumes were found for application {app_id}."
    lines = [f"Volumes for application {app_id} ({len(items)}):"]
    for item in items[:50]:
        if not isinstance(item, dict):
            continue
        name = _text(item.get("name") or "volume")
        details: list[str] = []
        driver = _text(item.get("driver"))
        if driver:
            details.append(driver)
        scope = _text(item.get("scope"))
        if scope and scope.lower() != driver.lower():
            details.append(scope)
        created_at = _text(item.get("created_at"))
        if created_at:
            details.append(f"created {created_at}")
        line = f"- {name}: {'; '.join(details)}" if details else f"- {name}"
        lines.append(line)
    notes = _warning_notes(result.get("warnings"))
    if notes:
        lines.append("Additional notes:")
        lines.extend(notes)
    return "\n".join(lines)


def _format_settings_summary(result: dict[str, Any]) -> Optional[str]:
    groups = result.get("groups")
    if not isinstance(groups, list):
        return None
    lines: list[str] = []
    for group in groups[:20]:
        if not isinstance(group, dict):
            continue
        group_id = _text(group.get("id"))
        items = [item for item in (group.get("items") or []) if isinstance(item, dict)]
        if not items:
            continue
        if group_id:
            lines.append(f"{group_id}:")
        else:
            lines.append("Settings:")
        for item in items[:50]:
            key = _text(item.get("key") or item.get("group") or "setting")
            value = _text(item.get("value"))
            lines.append(f"  - {key}: {value or 'not set'}")
    if not lines:
        return "No platform settings are available."
    notes = _warning_notes(result.get("warnings"))
    if notes:
        lines.append("Additional notes:")
        lines.extend(notes)
    return "\n".join(lines)


def _format_upgrade_status(result: dict[str, Any]) -> Optional[str]:
    state = _text(result.get("state"))
    current_version = _text(result.get("current_version"))
    target_version = _text(result.get("target_version"))
    channel = _text(result.get("channel"))
    if not any((state, current_version, target_version, channel)):
        return None
    lines = ["Platform upgrade status:"]
    if state:
        lines.append(f"- State: {state}")
    if current_version:
        version_line = f"- Current version: {current_version}"
        if target_version and target_version != current_version:
            version_line += f" (target {target_version})"
        lines.append(version_line)
    elif target_version:
        lines.append(f"- Target version: {target_version}")
    if channel:
        lines.append(f"- Channel: {channel}")
    phase = _text(result.get("phase"))
    if phase:
        lines.append(f"- Phase: {phase}")
    detail = _text(result.get("detail"))
    if detail:
        lines.append(f"- Detail: {detail}")
    reason = _text(result.get("reason"))
    if reason:
        lines.append(f"- Reason: {reason}")
    last_failure = _text(result.get("last_failure"))
    if last_failure:
        lines.append(f"- Last failure: {last_failure}")
    updated_at = _text(result.get("updated_at"))
    if updated_at:
        lines.append(f"- Updated: {updated_at}")
    notes = _warning_notes(result.get("warnings"))
    if notes:
        lines.append("Additional notes:")
        lines.extend(notes)
    return "\n".join(lines)


def _format_scheduled_task_line(task: dict[str, Any]) -> str:
    name = _text(task.get("name") or task.get("task_id") or "Task")
    details: list[str] = []
    schedule = _text(task.get("schedule"))
    if schedule:
        details.append(schedule)
    if task.get("enabled") is False:
        details.append("disabled")
    target = _text(task.get("target"))
    if target and target.lower() != "container":
        details.append(f"target {target}")
    subject_app = _text(task.get("subject_app"))
    if subject_app:
        details.append(f"app {subject_app}")
    last_status = _text(task.get("last_status"))
    last_run_at = _text(task.get("last_run_at"))
    if last_status:
        last_detail = f"last run {last_status}"
        if last_run_at:
            last_detail += f" at {last_run_at}"
        details.append(last_detail)
    next_run_at = _text(task.get("next_run_at"))
    if task.get("enabled") is not False and next_run_at:
        details.append(f"next run {next_run_at}")
    return f"- {name}: {'; '.join(details)}" if details else f"- {name}"


def _format_scheduled_tasks(result: dict[str, Any]) -> Optional[str]:
    tasks = result.get("tasks")
    system_tasks = result.get("system_tasks")
    if not isinstance(tasks, list) or not isinstance(system_tasks, list):
        return None
    if not tasks and not system_tasks:
        return "No scheduled tasks were found."
    lines = ["Scheduled tasks:"]
    if tasks:
        lines.extend(_format_scheduled_task_line(task) for task in tasks[:50] if isinstance(task, dict))
    else:
        lines.append("- No user scheduled tasks.")
    if system_tasks:
        lines.append("Platform tasks:")
        lines.extend(_format_scheduled_task_line(task) for task in system_tasks[:50] if isinstance(task, dict))
    notes = _warning_notes(result.get("warnings"))
    if notes:
        lines.append("Additional notes:")
        lines.extend(notes)
    return "\n".join(lines)


def _format_app_access(result: dict[str, Any]) -> Optional[str]:
    entries = result.get("entries")
    services = result.get("services")
    domains = result.get("domains")
    if not isinstance(entries, list) or not isinstance(services, list) or not isinstance(domains, list):
        return None
    app_id = _text(result.get("app_id")) or "application"
    if not entries and not services and not domains:
        return f"No external access endpoints were found for application {app_id}."
    lines = [f"Access overview for application {app_id}:"]
    if entries:
        lines.append("- Access URLs:")
        for entry in entries[:30]:
            if not isinstance(entry, dict):
                continue
            role = _text(entry.get("role"))
            url = _text(entry.get("url"))
            direct_url = _text(entry.get("direct_url"))
            label = f"{role}: {url}" if role and url else (url or role)
            if direct_url:
                label = f"{label} (direct: {direct_url})" if label else f"direct: {direct_url}"
            if label:
                lines.append(f"  - {label}")
    if domains:
        lines.append("- Domains:")
        for host in domains[:20]:
            if not isinstance(host, dict):
                continue
            names = [_text(name) for name in (host.get("domain_names") or []) if _text(name)]
            if not names:
                continue
            details: list[str] = []
            scheme = _text(host.get("forward_scheme")) or "http"
            forward_host = _text(host.get("forward_host"))
            forward_port = host.get("forward_port")
            if forward_host:
                target = f"{scheme}://{forward_host}"
                if isinstance(forward_port, int) and not isinstance(forward_port, bool):
                    target += f":{forward_port}"
                details.append(f"forwards to {target}")
            if host.get("ssl_forced") is True:
                details.append("HTTPS enforced")
            line = f"  - {', '.join(names)}"
            if details:
                line += f": {'; '.join(details)}"
            lines.append(line)
    if services:
        lines.append("- Services:")
        for service in services[:20]:
            if not isinstance(service, dict):
                continue
            name = _text(service.get("service") or "service")
            protocol = _text(service.get("protocol") or "tcp").lower()
            port = service.get("container_port")
            label = f"{name} ({port}/{protocol})" if isinstance(port, int) and not isinstance(port, bool) else name
            details = []
            mapped_port = service.get("mapped_port")
            if isinstance(mapped_port, int) and not isinstance(mapped_port, bool):
                details.append(f"published port {mapped_port}")
            external_address = _text(service.get("external_address"))
            if external_address:
                details.append(f"external address {external_address}")
            primary_domain = _text(service.get("primary_domain"))
            if primary_domain:
                details.append(f"primary domain {primary_domain}")
            internal_address = _text(service.get("internal_address"))
            if internal_address and not (mapped_port or external_address or primary_domain):
                details.append(f"internal only ({internal_address})")
            roles = [_text(role) for role in (service.get("roles") or []) if _text(role)]
            if roles:
                details.append(f"roles: {', '.join(roles[:5])}")
            line = f"  - {label}: {'; '.join(details)}" if details else f"  - {label}"
            lines.append(line)
    notes = _warning_notes(result.get("warnings"))
    if notes:
        lines.append("Additional notes:")
        lines.extend(notes)
    return "\n".join(lines)


def _format_databases(result: dict[str, Any]) -> Optional[str]:
    components = result.get("components")
    if not isinstance(components, list):
        return None
    app_id = _text(result.get("app_id")) or "application"
    if not components:
        declaration = _text(result.get("declaration")).lower()
        if declaration == "missing":
            return f"No database components are declared for application {app_id}."
        return f"No database components were found for application {app_id}."
    lines = [f"Database components for application {app_id}:"]
    if result.get("external_active") is True:
        lines.append("- External database mode is active.")
    for component in components[:20]:
        if not isinstance(component, dict):
            continue
        name = _text(component.get("id") or component.get("driver") or "database")
        driver = _text(component.get("driver"))
        label = f"{name} ({driver})" if driver and driver != name else name
        details: list[str] = []
        mode = _text(component.get("mode")).lower()
        if mode:
            details.append(f"{mode} mode")
        service = _text(component.get("service"))
        if service and service != name:
            details.append(f"service {service}")
        host = _text(component.get("host"))
        port = component.get("port")
        if host and isinstance(port, int) and not isinstance(port, bool):
            details.append(f"address {host}:{port}")
        elif host:
            details.append(f"host {host}")
        elif isinstance(port, int) and not isinstance(port, bool):
            details.append(f"port {port}")
        names = [_text(value) for value in (component.get("names") or []) if _text(value)]
        if names:
            details.append(f"databases: {', '.join(names[:10])}")
        auth = _text(component.get("auth")).lower()
        if auth == "password":
            details.append("password authentication")
        elif auth == "none":
            details.append("no authentication")
        tools: list[str] = []
        for tool in component.get("tools") or []:
            if not isinstance(tool, dict):
                continue
            tool_label = _text(tool.get("label") or tool.get("app_key"))
            if tool_label and tool_label not in tools:
                tools.append(tool_label)
        if tools:
            details.append(f"admin tools: {', '.join(tools[:5])}")
        line = f"- {label}: {'; '.join(details)}" if details else f"- {label}"
        lines.append(line)
    notes = _warning_notes(result.get("warnings"))
    if notes:
        lines.append("Additional notes:")
        lines.extend(notes)
    return "\n".join(lines)


def _format_backups(result: dict[str, Any]) -> Optional[str]:
    items = result.get("items")
    if not isinstance(items, list):
        return None
    app_id = _text(result.get("app_id"))
    if not items:
        if app_id:
            return f"No backups were found for application {app_id}."
        return "No backups were found."
    total = result.get("total", len(items))
    title = f"Backups for application {app_id}" if app_id else "Backups"
    suffix = f" ({len(items)} of {total}):" if isinstance(total, int) and total > len(items) else f" ({len(items)}):"
    lines = [f"{title}{suffix}"]
    for item in items[:50]:
        if not isinstance(item, dict):
            continue
        timestamp = _text(item.get("time"))
        snapshot_id = _text(item.get("snapshot_id"))
        if timestamp and snapshot_id:
            label = f"{timestamp} ({snapshot_id})"
        else:
            label = timestamp or snapshot_id or "Snapshot"
        details: list[str] = []
        size = _format_bytes(item.get("total_bytes_processed"))
        if size:
            details.append(size)
        files = item.get("total_files_processed")
        if isinstance(files, int) and not isinstance(files, bool):
            details.append(f"{files} files")
        new_files = item.get("files_new")
        if isinstance(new_files, int) and not isinstance(new_files, bool) and new_files > 0:
            details.append(f"{new_files} new files")
        tags = [_text(tag) for tag in (item.get("tags") or []) if _text(tag)]
        if tags:
            details.append(f"tags: {', '.join(tags[:5])}")
        line = f"- {label}: {'; '.join(details)}" if details else f"- {label}"
        lines.append(line)
    notes = _warning_notes(result.get("warnings"))
    if notes:
        lines.append("Additional notes:")
        lines.extend(notes)
    return "\n".join(lines)


def _access_details(app: dict[str, Any]) -> list[str]:
    details: list[str] = []
    if app.get("proxy_enabled") is True:
        details.append("domain access enabled")
    port_parts: list[str] = []
    published_ports = app.get("published_ports")
    if isinstance(published_ports, list):
        for item in published_ports:
            if not isinstance(item, dict):
                continue
            public_port = item.get("public_port")
            if not isinstance(public_port, int):
                continue
            private_port = item.get("private_port")
            protocol = _text(item.get("protocol") or "tcp").lower()
            if isinstance(private_port, int):
                port_parts.append(f"{public_port} (to {private_port}/{protocol})")
            else:
                port_parts.append(f"{public_port}/{protocol}")
    if port_parts:
        details.append(f"direct port access: {', '.join(port_parts)}")
    if not details:
        details.append("no external access detected")
    return details


def _format_app_line(app: dict[str, Any]) -> str:
    label = _app_label(app)
    identifier = _app_identifier(app)
    state = _state(app.get("status"))
    details: list[str] = []
    if state:
        details.append(state)
    details.extend(_access_details(app))
    error = _text(app.get("error"))
    if error:
        details.append(f"issue: {error}")
    line = f"- {label}{identifier}"
    return f"{line}: {'; '.join(details)}" if details else line


def _format_apps_list(result: dict[str, Any]) -> Optional[str]:
    apps = result.get("apps")
    if not isinstance(apps, list):
        return None
    if not apps:
        return "No applications are installed."
    lines = [f"Installed applications ({len(apps)}):"]
    for app in apps[:50]:
        if isinstance(app, dict):
            lines.append(_format_app_line(app))
    notes = _warning_notes(result.get("warnings"))
    if notes:
        lines.append("Additional notes:")
        lines.extend(notes)
    return "\n".join(lines)


def _format_app(result: dict[str, Any]) -> Optional[str]:
    app = result.get("app")
    if not isinstance(app, dict):
        return None
    return f"Application details:\n{_format_app_line(app)}"


def _format_diagnose(result: dict[str, Any]) -> Optional[str]:
    app = result.get("app")
    if not isinstance(app, dict):
        return None
    lines = [f"Diagnosis for {_app_label(app)}{_app_identifier(app)}:"]
    state = _state(app.get("status"))
    if state:
        lines.append(f"- Current state: {state}")
    error = _text(app.get("error"))
    if error:
        lines.append(f"- Issue: {error}")
    lines.append(f"- External access: {', '.join(_access_details(app))}")

    containers = result.get("containers")
    if isinstance(containers, list) and containers:
        lines.append("- Containers:")
        for container in containers[:20]:
            if not isinstance(container, dict):
                continue
            name = _text(container.get("name") or "container")
            state_text = _text(container.get("state"))
            status_text = _text(container.get("status"))
            health = _text(container.get("health"))
            detail = status_text or state_text
            if state_text and status_text and state_text.lower() not in status_text.lower():
                detail = f"{state_text} ({status_text})"
            if health:
                detail = f"{detail}, health: {health}" if detail else f"health: {health}"
            exit_code = container.get("exit_code")
            if isinstance(exit_code, int) and exit_code != 0:
                detail = f"{detail}, exit code {exit_code}" if detail else f"exit code {exit_code}"
            if container.get("oom_killed"):
                detail = f"{detail}, out of memory" if detail else "out of memory"
            lines.append(f"  - {name}: {detail or 'state unknown'}")

    findings = result.get("findings")
    if isinstance(findings, list):
        if not findings:
            lines.append("- No issues were found.")
        else:
            lines.append("- Issues found:")
            for finding in findings[:20]:
                if not isinstance(finding, dict):
                    continue
                summary = _text(finding.get("summary") or finding.get("code"))
                if not summary:
                    continue
                lines.append(f"  - {summary}")
                next_steps = finding.get("next_steps")
                if isinstance(next_steps, list):
                    for step in next_steps[:5]:
                        if _text(step):
                            lines.append(f"    - Next step: {_text(step)}")

    notes = _warning_notes(result.get("warnings"))
    if notes:
        lines.append("- Additional notes:")
        lines.extend(f"  {note}" for note in notes)
    return "\n".join(lines)


def _format_app_lifecycle(result: dict[str, Any], *, action: str) -> Optional[str]:
    app_id = _text(result.get("app_id") or result.get("app_name"))
    if not app_id:
        return None
    app_name = _text(result.get("app_name") or app_id)
    label = f"{app_name} ({app_id})" if app_name != app_id else app_id
    if action == "started":
        sentence = f"Application {label} has been started successfully."
    elif action == "restarted":
        sentence = f"Application {label} has been restarted successfully."
    else:
        sentence = f"Application {label} has been stopped successfully."
    state = _state(result.get("app_status"))
    if state == "running":
        sentence += " It is running normally."
    elif state == "stopped":
        sentence += " It is currently stopped."
    elif state:
        sentence += f" Its current state is {state}."
    return sentence


def _format_appstore_search(result: dict[str, Any]) -> Optional[str]:
    items = result.get("items")
    if not isinstance(items, list):
        return None
    query = _text(result.get("query"))
    total = result.get("total", len(items))
    if not items:
        if query:
            return f"No App Store templates matched '{query}'."
        return "No App Store templates are available."
    if query:
        lines = [f"App Store templates for '{query}' ({len(items)} of {total}):"]
    else:
        lines = [f"App Store templates ({len(items)} of {total}):"]
    for item in items[:50]:
        if not isinstance(item, dict):
            continue
        name = _text(item.get("trademark") or item.get("key") or "Template")
        key = _text(item.get("key"))
        label = f"{name} ({key})" if key and key != name else name
        details: list[str] = []
        summary = _text(item.get("summary"))
        if summary:
            details.append(summary)
        edition_parts: list[str] = []
        for edition in (item.get("editions") or [])[:5]:
            if not isinstance(edition, dict):
                continue
            dist = _text(edition.get("dist"))
            versions = [_text(version) for version in (edition.get("versions") or [])[:5] if _text(version)]
            if dist and versions:
                edition_parts.append(f"{dist} ({', '.join(versions)})")
            elif dist:
                edition_parts.append(dist)
        if edition_parts:
            details.append(f"versions: {'; '.join(edition_parts)}")
        if item.get("is_web_app") is True:
            details.append("web application")
        vm_memory = _text(item.get("vm_memory"))
        if vm_memory:
            details.append(f"memory: {vm_memory}")
        origin = _text(item.get("origin")).lower()
        if origin == "local":
            details.append("local catalog")
        lines.append(f"- {label}: {'; '.join(details)}" if details else f"- {label}")
    notes = _warning_notes(result.get("warnings"))
    if notes:
        lines.append("Additional notes:")
        lines.extend(notes)
    return "\n".join(lines)


def _format_app_install(result: dict[str, Any]) -> Optional[str]:
    app_id = _text(result.get("app_id"))
    if not app_id:
        return None
    return (
        f"Installation for application {app_id} has been accepted and is running in the background. "
        "Use apps.get to check its state; it is not finished yet."
    )


def _format_app_cancel_install(result: dict[str, Any]) -> Optional[str]:
    app_id = _text(result.get("app_id"))
    if not app_id:
        return None
    return f"Cancellation has been requested for application {app_id}."


def _format_app_redeploy(result: dict[str, Any]) -> Optional[str]:
    app_id = _text(result.get("app_id"))
    if not app_id:
        return None
    app_name = _text(result.get("app_name")) or app_id
    label = f"{app_name} ({app_id})" if app_name != app_id else app_id
    sentence = f"Application {label} has been redeployed successfully."
    state = _state(result.get("app_status"))
    if state:
        sentence += f" Its current state is {state}."
    return sentence


def _format_app_uninstall(result: dict[str, Any]) -> Optional[str]:
    app_id = _text(result.get("app_id"))
    if not app_id:
        return None
    app_name = _text(result.get("app_name")) or app_id
    label = f"{app_name} ({app_id})" if app_name != app_id else app_id
    if result.get("purge_data") is True:
        return f"Application {label} has been uninstalled and its data was removed."
    return f"Application {label} has been uninstalled; its data was kept."


def _format_domains_update(result: dict[str, Any]) -> Optional[str]:
    app_id = _text(result.get("app_id"))
    domains = result.get("domain_names")
    if not app_id or not isinstance(domains, list):
        return None
    rendered = ", ".join(_text(item) for item in domains if _text(item))
    sentence = f"Domains updated for application {app_id}: {rendered}."
    if result.get("ssl_forced") is True:
        sentence += " HTTPS is enforced."
    if result.get("service") and result.get("container_port") is not None:
        sentence += f" Target service port: {_text(result.get('service'))}:{result.get('container_port')}."
    return sentence


def _format_root_url_update(result: dict[str, Any]) -> Optional[str]:
    app_id = _text(result.get("app_id"))
    root_url = _text(result.get("root_url") or result.get("domain_name"))
    if not app_id or not root_url:
        return None
    status = "Root URL set" if result.get("updated") is not False else "Root URL was already set"
    return f"{status} for application {app_id}: {root_url}."


def _format_ports_update(result: dict[str, Any]) -> Optional[str]:
    app_id = _text(result.get("app_id"))
    if not app_id:
        return None
    updated = result.get("updated") if isinstance(result.get("updated"), list) else []
    if not updated:
        return f"Port configuration for application {app_id} was unchanged."
    parts: list[str] = []
    for entry in updated[:20]:
        if not isinstance(entry, dict):
            continue
        service = _text(entry.get("service"))
        container_port = entry.get("container_port")
        protocol = _text(entry.get("protocol") or "tcp")
        mapped_port = entry.get("mapped_port")
        target = f"{service}:{container_port}/{protocol}" if service else f"{container_port}/{protocol}"
        if mapped_port is None:
            parts.append(f"closed {target}")
        else:
            parts.append(f"published {mapped_port} -> {target}")
    if not parts:
        return f"Port configuration for application {app_id} was updated."
    return f"Port configuration updated for application {app_id}: {'; '.join(parts)}."


def _format_certs_add(result: dict[str, Any]) -> Optional[str]:
    app_id = _text(result.get("app_id"))
    domains = result.get("domain_names")
    if not app_id or not isinstance(domains, list):
        return None
    rendered = ", ".join(_text(item) for item in domains if _text(item))
    sentence = f"Let's Encrypt certificate requested for application {app_id}: {rendered}."
    if result.get("fallback") is True:
        sentence += " A fallback certificate is being used."
    return sentence


def format_ai_tool_result_text(tool_name: str, result: Any) -> str:
    """Format a platform tool result as concise, user-facing prose for the model."""
    if isinstance(result, dict):
        formatters = {
            "platform.overview": _format_overview,
            "platform.services": _format_platform_services,
            "platform.logs": _format_platform_logs,
            "apps.list": _format_apps_list,
            "apps.get": _format_app,
            "apps.diagnose": _format_diagnose,
            "app_access.get": _format_app_access,
            "appstore.search": _format_appstore_search,
            "databases.list": _format_databases,
            "backups.list": _format_backups,
            "scheduled_tasks.list": _format_scheduled_tasks,
            "files.volumes": _format_volumes,
            "settings.summary": _format_settings_summary,
            "upgrade.status": _format_upgrade_status,
            "apps.start": lambda value: _format_app_lifecycle(value, action="started"),
            "apps.restart": lambda value: _format_app_lifecycle(value, action="restarted"),
            "apps.stop": lambda value: _format_app_lifecycle(value, action="stopped"),
            "apps.install": _format_app_install,
            "apps.cancel_install": _format_app_cancel_install,
            "apps.redeploy": _format_app_redeploy,
            "apps.uninstall": _format_app_uninstall,
            "app_access.domains_update": _format_domains_update,
            "app_access.root_url_update": _format_root_url_update,
            "app_access.ports_update": _format_ports_update,
            "app_access.certs_add": _format_certs_add,
        }
        formatter = formatters.get(str(tool_name or ""))
        if formatter is not None:
            text = formatter(result)
            if text:
                return text
    return json.dumps(result, ensure_ascii=False, separators=(",", ":"))


__all__ = ["format_ai_tool_result_text"]
