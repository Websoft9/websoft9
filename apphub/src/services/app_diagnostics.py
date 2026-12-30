from __future__ import annotations

from typing import Any

from src.cli.cli_output import MAX_TEXT_BUDGET_BYTES, mask_sensitive_text
from src.services.app_inventory import serialize_app_item, summarize_container


def collect_app_diagnosis(
    app_id: str,
    endpoint_id: int | None = None,
    *,
    lines: int = 80,
    locale: str = "en",
) -> tuple[dict[str, Any], bool]:
    """Collect deterministic diagnostic evidence and findings for an application."""

    from src.services.app_access_manager import AppAccessManager
    from src.services.app_manager import AppManger
    from src.services.portainer_manager import PortainerManager

    manager = AppManger()
    app = manager.get_app_by_id(
        app_id,
        endpoint_id,
        locale=locale.lower(),
        reconcile_stale=False,
        readonly_install_state=True,
        strict_exists=True,
    )

    app_summary = serialize_app_item(app)
    status_code = (app_summary.get("status") or {}).get("code", 0)
    resolved_endpoint = getattr(app, "endpointId", endpoint_id)

    evidence: list[dict[str, Any]] = []
    findings: list[dict[str, Any]] = []
    warnings: list[str] = []
    truncated = False
    used_text_bytes = 0

    # 1. Install tracking / stage evidence
    install_logs = getattr(app, "logs", None) or []
    if status_code in {3, 4, 6} or install_logs or app_summary.get("error"):
        evidence.append(
            {
                "source": "install_state",
                "status": "collected",
                "data": {
                    "status": app_summary.get("status"),
                    "phase": app_summary.get("phase"),
                    "tracking_id": app_summary.get("tracking_id"),
                    "error": mask_sensitive_text(str(app_summary.get("error") or "")) or None,
                    "stages": install_logs[-10:],
                },
                "error": None,
            }
        )
    else:
        evidence.append({"source": "install_state", "status": "not_applicable", "data": None, "error": None})

    if status_code == 4 and app_summary.get("error"):
        findings.append(
            {
                "code": "APP_ERROR_STATE",
                "severity": "error",
                "summary": mask_sensitive_text(str(app_summary.get("error"))),
                "evidence_refs": ["install_state"],
                "next_steps": ["Inspect install_state error details and container logs before retrying or redeploying."],
            }
        )
    elif status_code == 3:
        findings.append(
            {
                "code": "APP_INSTALL_IN_PROGRESS",
                "severity": "info",
                "summary": f"Application installation is currently in progress (phase={app_summary.get('phase') or 'unknown'}).",
                "evidence_refs": ["install_state"],
                "next_steps": ["Wait for the active installation task to finish before running lifecycle actions."],
            }
        )

    # 2. Container inspect & logs evidence
    raw_containers = getattr(app, "containers", None) or []
    if status_code == 2 and not raw_containers:
        evidence.append({"source": "containers", "status": "not_applicable", "data": [], "error": None})
    else:
        portainer_mgr = PortainerManager()
        container_details: list[dict[str, Any]] = []
        for idx, item in enumerate(raw_containers[:20]):
            if not isinstance(item, dict):
                continue
            cid = str(item.get("Id") or "")
            summarized = summarize_container(item)
            if cid and resolved_endpoint:
                try:
                    full_info = portainer_mgr.get_container_by_id(resolved_endpoint, cid)
                    state_obj = full_info.get("State") or {}
                    summarized["state"] = state_obj.get("Status") or summarized.get("state")
                    summarized["exit_code"] = state_obj.get("ExitCode")
                    summarized["oom_killed"] = bool(state_obj.get("OOMKilled", False))
                    summarized["restart_count"] = full_info.get("RestartCount", 0)
                    health_obj = state_obj.get("Health") or {}
                    if isinstance(health_obj, dict) and health_obj.get("Status"):
                        summarized["health"] = health_obj.get("Status")
                except Exception as exc:
                    warnings.append(f"container_inspect_failed:{cid[:12]}:{exc}")
            container_details.append(summarized)

            cname = summarized.get("name") or cid[:12]
            cstate = str(summarized.get("state") or "").lower()
            chealth = str(summarized.get("health") or "").lower()
            exit_code = summarized.get("exit_code")
            oom_killed = bool(summarized.get("oom_killed"))

            if oom_killed:
                findings.append(
                    {
                        "code": "CONTAINER_OOM_KILLED",
                        "severity": "error",
                        "summary": f"Container '{cname}' was terminated due to Out-Of-Memory (OOMKilled=true).",
                        "evidence_refs": ["containers", f"container_logs:{cname}"],
                        "next_steps": ["Check host memory usage and container memory limits."],
                    }
                )
            elif cstate in {"exited", "dead", "restarting"} and exit_code not in (None, 0):
                findings.append(
                    {
                        "code": "CONTAINER_ABNORMAL_EXIT",
                        "severity": "error",
                        "summary": f"Container '{cname}' is in state '{cstate}' with exit_code={exit_code}.",
                        "evidence_refs": ["containers", f"container_logs:{cname}"],
                        "next_steps": [f"Review container_logs:{cname} for startup or configuration errors."],
                    }
                )
            elif chealth == "unhealthy":
                findings.append(
                    {
                        "code": "CONTAINER_UNHEALTHY",
                        "severity": "warning",
                        "summary": f"Container '{cname}' reported health='unhealthy'.",
                        "evidence_refs": ["containers", f"container_logs:{cname}"],
                        "next_steps": [f"Review container_logs:{cname} and service readiness."],
                    }
                )

            should_collect_logs = (
                oom_killed or chealth == "unhealthy" or cstate not in {"running"} or status_code == 4 or idx == 0
            )
            if should_collect_logs and cid and resolved_endpoint:
                source_key = f"container_logs:{cname}"
                try:
                    raw_bytes, scan_trunc = portainer_mgr.portainer.read_container_logs_bounded(
                        resolved_endpoint,
                        cid,
                        {"stdout": "true", "stderr": "true", "follow": "false", "tail": str(lines)},
                        max_bytes=512 * 1024,
                        timeout_seconds=15,
                    )
                    if raw_bytes is None:
                        evidence.append(
                            {
                                "source": source_key,
                                "status": "unavailable",
                                "data": None,
                                "error": "Container logs not found",
                            }
                        )
                    else:
                        decoded = AppAccessManager.decode_container_log_entries(raw_bytes, allow_partial_frame=scan_trunc)
                        tail_entries = decoded[-lines:] if len(decoded) > lines else decoded
                        bounded_entries: list[dict[str, str]] = []
                        for log_item in reversed(tail_entries):
                            masked_line = mask_sensitive_text(log_item.get("text") or "")
                            encoded_line = masked_line.encode("utf-8", errors="replace")
                            if used_text_bytes + len(encoded_line) > MAX_TEXT_BUDGET_BYTES:
                                truncated = True
                                break
                            bounded_entries.append({"stream": log_item.get("stream") or "unknown", "text": masked_line})
                            used_text_bytes += len(encoded_line)
                        bounded_entries.reverse()
                        if scan_trunc:
                            truncated = True
                        evidence.append(
                            {"source": source_key, "status": "collected", "data": bounded_entries, "error": None}
                        )
                except Exception as exc:
                    evidence.append(
                        {
                            "source": source_key,
                            "status": "unavailable",
                            "data": None,
                            "error": mask_sensitive_text(str(exc)),
                        }
                    )

        evidence.insert(1, {"source": "containers", "status": "collected", "data": container_details, "error": None})

    return (
        {
            "app": app_summary,
            "evidence": evidence,
            "findings": findings,
            "warnings": warnings,
        },
        truncated,
    )


__all__ = ["collect_app_diagnosis"]
