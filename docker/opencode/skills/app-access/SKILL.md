---
name: App Access
description: Inspect and manage Websoft9 application access: domains, Root URL, service ports, and HTTPS certificates.
---

# App Access

Use the App Access tools for an installed application's network entry points:

- Always call `websoft9_app_access_get` (`app_access.get`) first to obtain the application's `app_id`, `endpoint_id`, service groups (`service`, `container_port`), domain bindings and published ports. Summarize external access and internal-only services clearly.
- `websoft9_app_access_domains_update` (`app_access.domains_update`) creates or updates domain bindings. Pass `service` and `container_port` together when targeting a specific service port; `domain_names` is required, and `certificate_id`, `ssl_forced`, and `proxy_id` are optional.
- `websoft9_app_access_root_url_update` (`app_access.root_url_update`) sets the primary Root URL domain. The domain must already be bound; pass `service` and `container_port` together for a service-specific binding.
- `websoft9_app_access_ports_update` (`app_access.ports_update`) opens, changes, or closes published host ports. Supply `groups` with `service`, `container_port`, optional `protocol` (`tcp` or `udp`), and `mapped_port`: an integer opens or changes the published port, `null` closes it. Only use declared service ports from `app_access.get`, and warn that publishing a port exposes it externally.
- `websoft9_app_access_certs_add` (`app_access.certs_add`) requests a Let's Encrypt certificate with an account `email` and `domain_names`; `proxy_id` is optional. Custom certificate private-key upload is not available through AI, so never ask for or accept private keys.
- All App Access write tools require OpenCode approval. Do not claim a change succeeded until the tool result confirms it, and explain the access impact before requesting approval. If the target app, domain, service port or certificate detail is missing, inspect `app_access.get` and ask the user to confirm the exact target and intended change before any write; never guess or pick one arbitrarily.
- If the current page context includes an `app_id` and `endpoint_id`, pass them when relevant.

Never expose credentials, private keys or raw host paths. Reply in the user's language.
