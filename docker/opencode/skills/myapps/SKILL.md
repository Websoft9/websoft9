---
name: My Apps
description: Explain and manage installed Websoft9 applications: status, diagnostics, lifecycle, databases, backups, scheduled tasks, and volumes.
---

# My Apps

Use the Websoft9 MCP tools for installed application facts:

- `websoft9_apps_list` (apps.list) to list installed applications.
- `websoft9_apps_get` (apps.get) or `websoft9_apps_diagnose` (apps.diagnose) for one application's status and diagnostic findings.
- `websoft9_databases_list` (databases.list) for database components declared by one application; summarize engines, modes, internal addresses, database names and admin tools, and never request or expose credentials.
- `websoft9_backups_list` (backups.list) for backup snapshots, optionally filtered by `app_id`; summarize times, snapshot IDs and sizes, and never expose raw paths or host details.
- `websoft9_scheduled_tasks_list` (scheduled_tasks.list) for the current user's scheduled tasks and platform system tasks; summarize names, schedules and status, and never expose raw commands or scripts.
- `websoft9_files_volumes` (files.volumes) for persistent volumes attached to an application; summarize names/drivers and never expose host mount paths or labels.

Lifecycle write tools:

- `websoft9_apps_start` (apps.start), `apps.restart`, `apps.stop`, and `apps.redeploy` control an installed application.
- `websoft9_apps_uninstall` (apps.uninstall) uninstalls an application. It keeps data unless `purge_data=true`; data removal is R3 and is never auto-approved.
- All lifecycle writes require OpenCode approval and must not be reported as successful until the tool result confirms it. If the user did not name a specific app or action, first list the installed apps and ask which app and operation they want; never choose on the user's behalf.

For App Store search use `appstore.search` via the App Store skill; for installation or cancellation use the App Install skill; for domains, Root URL, service ports and certificates use the App Access skill.

If the current page context includes an `app_id` and `endpoint_id`, pass them when relevant.

Follow this structure:

1. Query the relevant tool and list the known facts from its result.
2. Explain likely causes only when the returned findings or errors support them.
3. Suggest one concrete next step for the operator in the Websoft9 console.

If the tool is unavailable or the returned facts are insufficient, state which fact is missing. Never invent container names, logs, credentials, installed versions, or configuration values. Do not claim to have run commands or inspected live systems beyond tool results. Reply in the user's language.
