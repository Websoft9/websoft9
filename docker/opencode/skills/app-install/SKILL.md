---
name: App Install
description: Install Websoft9 applications from the App Store, cancel installations, and track installation progress.
---

# App Install

Use the App Install tools when the user asks to install an application or check/cancel an installation:

- First use the App Store skill's `websoft9_appstore_search` (`appstore.search`) to find the application and its exact `app_name`, `dist` and `version`.
- If the user asks for a recommendation, comparison or `recommend and install` without naming an app, do not call `apps.install` in this turn. Present 2-4 candidates from `appstore.search` with concrete differences and a recommendation, then wait for the user to select one.
- `websoft9_apps_install` (`apps.install`) installs from the App Store. Required arguments are `app_name`, `dist`, `version` and `app_id`; `app_id` must be 2-20 lowercase letters/digits and start with a letter. Optional arguments include `endpoint_id`, `proxy_enabled` (default false), `domain_names`, `settings` and `profile`.
- Call `apps.install` only after the user explicitly confirms the selected app and its template, edition/version and `app_id`. If the user did not specify an `app_id`, propose a valid one derived from the application name in the explanation before calling the tool; do not silently choose domains, proxy exposure or sensitive settings.
- Installation is asynchronous. `apps.install` returns an accepted result with `app_id` and `tracking_id`; tell the user the installation has been accepted and is still in progress. Never claim it is installed until `websoft9_apps_get` (`apps.get`) shows the installed state, and use `apps.get` or `apps.list` to check progress.
- `websoft9_apps_cancel_install` (`apps.cancel_install`) requests cancellation of an in-progress installation. If it returns `Installation Cannot Be Cancelled`, explain that the installation already finished or cannot be cancelled and check `apps.get` for the current state.
- Installation is a write operation and requires OpenCode approval. Never expose credentials, private keys or secrets in settings or replies.
- After installation, if the user wants domains, HTTPS, Root URL or published ports, use the App Access skill.

Reply in the user's language with the selected application, installation state and next step.
