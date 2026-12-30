from src.services.ai_tool_presentation import format_ai_tool_result_text


def test_apps_lifecycle_result_text_is_user_friendly():
    start_text = format_ai_tool_result_text(
        "apps.start",
        {
            "app_id": "wordpress-1",
            "endpoint_id": 1,
            "status": "started",
            "app_name": "wordpress",
            "app_status": {"code": 1, "name": "active"},
        },
    )
    assert start_text == (
        "Application wordpress (wordpress-1) has been started successfully. "
        "It is running normally."
    )
    assert "status" not in start_text
    assert "endpoint" not in start_text

    stop_text = format_ai_tool_result_text(
        "apps.stop",
        {
            "app_id": "wordpress-1",
            "endpoint_id": 1,
            "status": "stopped",
            "app_name": "wordpress",
            "app_status": {"code": 0, "name": "inactive"},
        },
    )
    assert stop_text == (
        "Application wordpress (wordpress-1) has been stopped successfully. "
        "It is currently stopped."
    )

    restart_text = format_ai_tool_result_text(
        "apps.restart",
        {
            "app_id": "wordpress-1",
            "endpoint_id": 1,
            "status": "restarted",
            "app_name": "wordpress",
            "app_status": {"code": 1, "name": "active"},
        },
    )
    assert restart_text == (
        "Application wordpress (wordpress-1) has been restarted successfully. "
        "It is running normally."
    )


def test_apps_list_result_text_hides_internal_fields_and_empty_optional_data():
    text = format_ai_tool_result_text(
        "apps.list",
        {
            "apps": [
                {
                    "app_id": "wordpress-1",
                    "app_name": "WordPress",
                    "version": "7.1",
                    "status": {"name": "active"},
                    "proxy_enabled": True,
                    "is_web_app": False,
                    "phase": "ready",
                }
            ],
            "warnings": [],
        },
    )
    assert "Installed applications (1):" in text
    assert "WordPress 7.1 (wordpress-1): running; domain access enabled" in text
    for internal in ("is_web_app", "phase", "warnings", "findings", "proxy_enabled", "null"):
        assert internal not in text


def test_apps_list_result_text_reports_published_ports_as_external_access():
    text = format_ai_tool_result_text(
        "apps.list",
        {
            "apps": [
                {
                    "app_id": "mysql-54dfz",
                    "app_name": "MySQL",
                    "version": "8.4",
                    "status": {"name": "active"},
                    "proxy_enabled": False,
                    "published_ports": [
                        {"private_port": 3306, "public_port": 9002, "protocol": "tcp"}
                    ],
                },
                {
                    "app_id": "legacywp_3giwy",
                    "app_name": "WordPress",
                    "version": "latest",
                    "status": {"name": "active"},
                    "proxy_enabled": False,
                    "published_ports": [
                        {"private_port": 80, "public_port": 9011, "protocol": "tcp"}
                    ],
                },
            ],
            "warnings": [],
        },
    )
    assert (
        "MySQL 8.4 (mysql-54dfz): running; direct port access: 9002 (to 3306/tcp)"
        in text
    )
    assert (
        "WordPress latest (legacywp_3giwy): running; direct port access: 9011 (to 80/tcp)"
        in text
    )
    assert "internal only" not in text


def test_appstore_search_result_text_hides_internal_fields_and_lists_editions():
    text = format_ai_tool_result_text(
        "appstore.search",
        {
            "scope": "appstore",
            "query": "wordpress",
            "total": 2,
            "items": [
                {
                    "key": "wordpress",
                    "trademark": "WordPress",
                    "summary": "Blog platform",
                    "origin": "official",
                    "is_web_app": True,
                    "default_scheme": "http",
                    "vm_memory": "512M",
                    "editions": [
                        {"dist": "community", "versions": ["6.8", "7.1"]},
                    ],
                },
                {
                    "key": "wordpress-local",
                    "trademark": "WordPress Local",
                    "summary": "Local package",
                    "origin": "local",
                    "is_web_app": False,
                    "vm_memory": "1G",
                    "editions": [],
                },
            ],
            "warnings": [],
        },
    )
    assert "App Store templates for 'wordpress' (2 of 2):" in text
    assert (
        "WordPress (wordpress): Blog platform; versions: community (6.8, 7.1); "
        "web application; memory: 512M"
    ) in text
    assert "WordPress Local (wordpress-local): Local package; memory: 1G; local catalog" in text
    for internal in ("is_web_app", "vm_memory", "default_scheme", "warnings", "origin"):
        assert internal not in text

    empty = format_ai_tool_result_text(
        "appstore.search",
        {"query": "missing", "items": [], "total": 0, "warnings": []},
    )
    assert empty == "No App Store templates matched 'missing'."


def test_diagnose_result_text_uses_plain_language_for_clean_and_issue_cases():
    clean = format_ai_tool_result_text(
        "apps.diagnose",
        {
            "app": {
                "app_id": "redis-1",
                "app_name": "Redis",
                "status": {"name": "active"},
            },
            "findings": [],
            "warnings": [],
        },
    )
    assert "Diagnosis for Redis (redis-1):" in clean
    assert "No issues were found." in clean
    assert "External access: no external access detected" in clean
    assert "findings" not in clean
    assert "warnings" not in clean

    issue = format_ai_tool_result_text(
        "apps.diagnose",
        {
            "app": {
                "app_id": "wordpress-1",
                "app_name": "WordPress",
                "status": {"name": "error"},
                "error": "Container exited unexpectedly",
            },
            "findings": [
                {
                    "code": "container_exited",
                    "summary": "The application container is not running.",
                    "next_steps": ["Check the container logs."],
                }
            ],
            "warnings": ["Some optional check was skipped"],
        },
    )
    assert "The application container is not running." in issue
    assert "Next step: Check the container logs." in issue
    assert "Additional notes:" in issue
    assert "findings" not in issue
    assert "warnings" not in issue


def test_platform_services_result_text_is_plain_and_hides_internal_fields():
    text = format_ai_tool_result_text(
        "platform.services",
        {
            "scope": "services",
            "services": [
                {
                    "key": "apphub-api",
                    "label": "AppHub",
                    "description": "API service",
                    "runtime_state": "running",
                    "runtime_detail": "running",
                    "health_state": "healthy",
                    "updated_at": "2026-12-30T00:00:00Z",
                    "indicators": [
                        {"key": "health-endpoint", "status": "ok", "value": "HTTP 200"},
                        {"key": "log-root", "status": "missing", "detail": "missing"},
                    ],
                },
                {
                    "key": "gitea",
                    "label": "Gitea",
                    "runtime_state": "stopped",
                    "runtime_detail": "stopped",
                    "health_state": "unavailable",
                    "indicators": [],
                },
            ],
            "warnings": [],
        },
    )
    assert "Platform services:" in text
    assert "AppHub (apphub-api): running; healthy; issue: missing" in text
    assert "Gitea (gitea): stopped; unavailable" in text
    for internal in ("runtime_state", "health_state", "indicators", "updated_at", "scope", "warnings"):
        assert internal not in text


def test_platform_logs_result_text_is_plain_and_hides_internal_fields():
    text = format_ai_tool_result_text(
        "platform.logs",
        {
            "scope": "logs",
            "source": "service",
            "service_key": "gitea",
            "level": "error",
            "keyword": "push",
            "time_range": "1h",
            "limit": 50,
            "available": True,
            "entries": [
                {
                    "timestamp": "2026-12-30T00:00:00Z",
                    "level": "ERR",
                    "source": "gitea.log",
                    "message": "push failed",
                },
                {
                    "timestamp": "2026-12-30T00:01:00Z",
                    "level": "WRN",
                    "source": "gitea.log",
                    "message": "retry scheduled",
                },
            ],
            "truncated": False,
            "warnings": [],
        },
    )
    assert "Recent logs for service gitea (2 entries, last 1h, error, keyword 'push'):" in text
    assert "- 2026-12-30T00:00:00Z [error] gitea.log: push failed" in text
    assert "- 2026-12-30T00:01:00Z [warning] gitea.log: retry scheduled" in text
    for internal in ("scope", "available", "limit", "warnings", "truncated"):
        assert internal not in text

    unavailable = format_ai_tool_result_text(
        "platform.logs",
        {
            "source": "runtime",
            "entries": [],
            "unavailable_reason": "Platform runtime logs are currently unavailable",
            "warnings": [],
        },
    )
    assert unavailable == "Platform runtime logs are currently unavailable."
    empty = format_ai_tool_result_text("platform.logs", {"source": "runtime", "entries": [], "warnings": []})
    assert empty == "No matching platform logs were found."


def test_databases_and_backups_result_text_hide_internal_fields_and_credentials():
    databases_text = format_ai_tool_result_text(
        "databases.list",
        {
            "scope": "databases",
            "app_id": "wordpress-1",
            "declaration": "v2",
            "external_active": False,
            "warnings": [],
            "components": [
                {
                    "id": "mysql",
                    "driver": "mysql",
                    "service": "mysql",
                    "mode": "internal",
                    "host": "mysql",
                    "port": 3306,
                    "names": ["wordpress"],
                    "auth": "password",
                    "tools": [{"label": "phpMyAdmin", "app_key": "phpmyadmin"}],
                    "unknown_fields": [],
                    "accounts": [{"user": "root", "password": "db-secret"}],
                }
            ],
        },
    )
    assert "Database components for application wordpress-1:" in databases_text
    assert (
        "- mysql: internal mode; address mysql:3306; databases: wordpress; "
        "password authentication; admin tools: phpMyAdmin"
    ) in databases_text
    for internal in ("accounts", "unknown_fields", "db-secret", "app_key", "phpmyadmin"):
        assert internal not in databases_text

    missing_text = format_ai_tool_result_text(
        "databases.list",
        {"app_id": "legacy-1", "declaration": "missing", "components": [], "warnings": []},
    )
    assert missing_text == "No database components are declared for application legacy-1."

    backups_text = format_ai_tool_result_text(
        "backups.list",
        {
            "scope": "backups",
            "app_id": "wordpress-1",
            "total": 2,
            "limit": 1,
            "warnings": [],
            "items": [
                {
                    "snapshot_id": "new67890",
                    "time": "2026-12-30T00:00:00Z",
                    "tags": ["wordpress-1"],
                    "total_bytes_processed": 1024,
                    "total_files_processed": 2,
                    "files_new": 1,
                }
            ],
        },
    )
    assert "Backups for application wordpress-1 (1 of 2):" in backups_text
    assert (
        "- 2026-12-30T00:00:00Z (new67890): 1.0 KB; 2 files; 1 new files; tags: wordpress-1"
    ) in backups_text
    for internal in ("scope", "limit", "files_new", "total_bytes_processed", "snapshot_id"):
        assert internal not in backups_text

    empty = format_ai_tool_result_text(
        "backups.list",
        {"app_id": "wordpress-1", "items": [], "total": 0, "warnings": []},
    )
    assert empty == "No backups were found for application wordpress-1."


def test_app_access_result_text_is_plain_and_hides_internal_fields():
    text = format_ai_tool_result_text(
        "app_access.get",
        {
            "scope": "app_access",
            "app_id": "wordpress-1",
            "profile": {"enabled": True, "default_scheme": "https"},
            "requires_definition": False,
            "entries": [{"role": "web", "url": "https://wp.example.test/"}],
            "domains": [
                {
                    "domain_names": ["wp.example.test"],
                    "forward_scheme": "http",
                    "forward_host": "wordpress-1",
                    "forward_port": 80,
                    "ssl_forced": True,
                }
            ],
            "services": [
                {
                    "service": "wordpress",
                    "protocol": "tcp",
                    "container_port": 80,
                    "mapped_port": 8080,
                    "roles": ["web", "admin"],
                    "primary_domain": "wp.example.test",
                    "external_address": None,
                    "internal_address": "wordpress-1:80",
                },
                {
                    "service": "mysql",
                    "protocol": "tcp",
                    "container_port": 3306,
                    "mapped_port": None,
                    "roles": [],
                    "primary_domain": None,
                    "external_address": None,
                    "internal_address": "mysql-54dfz:3306",
                },
            ],
            "warnings": [],
        },
    )
    assert "Access overview for application wordpress-1:" in text
    assert "- Access URLs:" in text
    assert "  - web: https://wp.example.test/" in text
    assert "  - wp.example.test: forwards to http://wordpress-1:80; HTTPS enforced" in text
    assert "  - wordpress (80/tcp): published port 8080; primary domain wp.example.test; roles: web, admin" in text
    assert "  - mysql (3306/tcp): internal only (mysql-54dfz:3306)" in text
    for internal in (
        "scope",
        "profile",
        "requires_definition",
        "service_entries",
        "proxy_hosts",
        "container_port",
        "mapped_port",
        "external_address",
        "warnings",
    ):
        assert internal not in text

    empty = format_ai_tool_result_text(
        "app_access.get",
        {
            "app_id": "wordpress-1",
            "entries": [],
            "services": [],
            "domains": [],
            "warnings": [],
        },
    )
    assert empty == "No external access endpoints were found for application wordpress-1."


def test_scheduled_tasks_result_text_is_plain_and_hides_internal_fields():
    text = format_ai_tool_result_text(
        "scheduled_tasks.list",
        {
            "scope": "scheduled_tasks",
            "tasks": [
                {
                    "task_id": "task-1",
                    "name": "Nightly backup",
                    "target": "container",
                    "schedule": "0 2 * * *",
                    "timezone": "UTC",
                    "enabled": True,
                    "last_status": "success",
                    "last_run_at": "2026-12-29T02:00:00Z",
                    "next_run_at": "2026-12-31T02:00:00Z",
                    "origin": "user",
                    "command": "curl token=task-secret",
                }
            ],
            "system_tasks": [
                {
                    "task_id": "system:log-cleanup",
                    "name": "Log Cleanup",
                    "schedule": "daily",
                    "enabled": True,
                    "last_status": "success",
                }
            ],
            "warnings": [],
        },
    )
    assert "Scheduled tasks:" in text
    assert (
        "- Nightly backup: 0 2 * * *; last run success at 2026-12-29T02:00:00Z; "
        "next run 2026-12-31T02:00:00Z"
    ) in text
    assert "Platform tasks:" in text
    assert "- Log Cleanup: daily; last run success" in text
    for internal in ("scope", "task_id", "origin", "command", "task-secret", "warnings"):
        assert internal not in text

    empty = format_ai_tool_result_text(
        "scheduled_tasks.list",
        {"tasks": [], "system_tasks": [], "warnings": []},
    )
    assert empty == "No scheduled tasks were found."


def test_volumes_settings_and_upgrade_result_text_hide_internal_fields():
    volumes_text = format_ai_tool_result_text(
        "files.volumes",
        {
            "scope": "volumes",
            "app_id": "wordpress-1",
            "items": [
                {
                    "name": "wp-data",
                    "driver": "local",
                    "scope": "local",
                    "created_at": "2026-12-30T00:00:00Z",
                    "mountpoint": "/var/lib/docker/volumes/wp-data/_data",
                }
            ],
            "warnings": [],
        },
    )
    assert "Volumes for application wordpress-1 (1):" in volumes_text
    assert "- wp-data: local; created 2026-12-30T00:00:00Z" in volumes_text
    for internal in ("scope", "mountpoint", "/var/lib/docker", "warnings"):
        assert internal not in volumes_text

    settings_text = format_ai_tool_result_text(
        "settings.summary",
        {
            "scope": "settings",
            "groups": [
                {
                    "id": "network",
                    "items": [
                        {"group": "platform_gateway", "key": "bound_domain", "value": "https://wp.example.test"}
                    ],
                }
            ],
            "warnings": [],
        },
    )
    assert "network:" in settings_text
    assert "  - bound_domain: https://wp.example.test" in settings_text
    for internal in ("scope", "groups", "warnings", "metadata", "sensitive", "masked"):
        assert internal not in settings_text

    upgrade_text = format_ai_tool_result_text(
        "upgrade.status",
        {
            "scope": "upgrade",
            "state": "ready",
            "current_version": "2.4.7",
            "target_version": "2.4.8",
            "channel": "dev",
            "detail": "Upgrade is prepared",
            "log_path": "/secret/upgrade.log",
            "run_id": "secret-run-id",
            "exit_code": 0,
        },
    )
    assert "Platform upgrade status:" in upgrade_text
    assert "- State: ready" in upgrade_text
    assert "- Current version: 2.4.7 (target 2.4.8)" in upgrade_text
    assert "- Channel: dev" in upgrade_text
    assert "- Detail: Upgrade is prepared" in upgrade_text
    for internal in ("scope", "log_path", "run_id", "exit_code", "/secret"):
        assert internal not in upgrade_text


def test_app_management_write_results_are_user_friendly():
    assert "wpnew" in format_ai_tool_result_text(
        "apps.install",
        {"app_id": "wpnew", "tracking_id": "track-1", "status": "installing"},
    )
    assert "not finished yet" in format_ai_tool_result_text(
        "apps.install",
        {"app_id": "wpnew", "tracking_id": "track-1", "status": "installing"},
    )
    assert "Cancellation has been requested for application wpnew." == format_ai_tool_result_text(
        "apps.cancel_install",
        {"app_id": "wpnew", "status": "cancel_requested"},
    )
    redeploy = format_ai_tool_result_text(
        "apps.redeploy",
        {
            "app_id": "wpnew",
            "app_name": "WordPress",
            "status": "redeployed",
            "app_status": {"name": "active"},
        },
    )
    assert "Application WordPress (wpnew) has been redeployed successfully." in redeploy
    assert "running" in redeploy
    assert "data was removed" in format_ai_tool_result_text(
        "apps.uninstall",
        {"app_id": "wpnew", "purge_data": True},
    )
    assert "data was kept" in format_ai_tool_result_text(
        "apps.uninstall",
        {"app_id": "wpnew", "purge_data": False},
    )
    domains = format_ai_tool_result_text(
        "app_access.domains_update",
        {
            "app_id": "wpnew",
            "domain_names": ["wp.example.com"],
            "ssl_forced": True,
            "service": "wordpress",
            "container_port": 80,
        },
    )
    assert "Domains updated for application wpnew: wp.example.com." in domains
    assert "HTTPS is enforced." in domains
    assert "Root URL set for application wpnew: wp.example.com." == format_ai_tool_result_text(
        "app_access.root_url_update",
        {"app_id": "wpnew", "root_url": "wp.example.com", "updated": True},
    )
    ports = format_ai_tool_result_text(
        "app_access.ports_update",
        {
            "app_id": "wpnew",
            "updated": [
                {"service": "wordpress", "container_port": 80, "protocol": "tcp", "mapped_port": 8080},
                {"service": "wordpress", "container_port": 443, "protocol": "tcp", "mapped_port": None},
            ],
        },
    )
    assert "published 8080 -> wordpress:80/tcp" in ports
    assert "closed wordpress:443/tcp" in ports
    certs = format_ai_tool_result_text(
        "app_access.certs_add",
        {
            "app_id": "wpnew",
            "domain_names": ["wp.example.com"],
            "certificate_id": 42,
            "fallback": False,
        },
    )
    assert "Let's Encrypt certificate requested for application wpnew: wp.example.com." == certs
