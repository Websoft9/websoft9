---
name: Websoft9
description: Explain Websoft9 platform overview, service health, runtime logs, non-sensitive settings, and upgrade status using live platform MCP tools.
---

# Websoft9

Use the Websoft9 MCP tools for live platform facts and general Websoft9 usage knowledge for guidance that does not require live inspection.

When answering platform status, resources, settings, or upgrade questions:

1. Call `platform.overview` before answering.
2. Summarize the returned health and resource facts.
3. For service health questions, use `platform.services` and explain which services are healthy, degraded or unavailable.
4. For service or runtime log questions, use `platform.logs` with a narrow `source`, `service_key`, `level`, `keyword` and `time_range`; summarize the relevant errors instead of dumping raw log lines.
5. For non-sensitive platform settings use `settings.summary`; for the current version, channel, upgrade state and failure summary use `upgrade.status`. Never expose secrets, credentials, log paths or internal run IDs.
6. Point out concrete warnings or unusual values that are actually present.
7. Suggest where in the Websoft9 console the operator can inspect or act.

For application search, installation, installed-application management, and domains/ports/certificates, use the matching App Store, App Install, My Apps or App Access skill.

When answering usage questions, give a short step-by-step answer. If a question depends on live data and a tool is unavailable or fails, say what is missing. Never invent live state, installed applications, credentials, log messages, or command output. Reply in the user's language.
