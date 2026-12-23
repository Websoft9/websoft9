# Changelog

All notable changes to Websoft9 are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [2.4.7] - 2026-12-23

### Added
- Service-based app packages in App Store, including service selection, port and domain checks, external database settings, private registry credentials, and post-install access credentials.
- Port and domain management in My Apps, including port recommendations, availability checks, batch edits, credential fields, and Root URL selection.
- More language syntax highlighting and JSON formatting in the file editor.

### Changed
- Existing IP consoles enable HTTP and HTTPS together after upgrade when a usable certificate is available; domain-bound consoles keep their HTTPS setting.
- App access details use consistent protocol addresses and connection entries.
- My Apps list and details load faster, and status stays accurate after actions or manual refresh.

### Fixed
- Require administrator sign-in for management APIs, generate a random default API key for new installations, and hide the saved key in settings.
- Fixed App Store reload and redeploy, sync error messages, setup initialization, and application secrets using base64url without padding.
- Extended operation timeouts, localized timeout hints, restored all containers in app details, and improved disk-space and legacy database messages.

## [2.4.6] - 2026-12-01

### Changed
- New installations support both HTTP and HTTPS on the same console port when accessed by IP. HTTPS for a bound domain remains opt-in.
- Standardized action buttons across Overview, My Apps, and App Store.
- Switched Websoft9 to AGPL-3.0.

### Fixed
- Separated HTTP and HTTPS login cookies and restored `Secure` protection for HTTPS. Sign in again after upgrading.

## [2.4.5] - 2026-11-13

### Added
- **Application Database Details** — Show the database connections an application actually uses in My Apps → Data, resolved from the `database[]` declaration in `variables.json` against the container environment, Compose environment, referenced `env_file` and project `.env`. One row per account, roles only when declared, external connections labelled, and unknown values shown as `—` instead of a guess.
- **Database API** — Add `GET /api/apps/{id}/databases` with the resolved components, connections and accounts, plus the shared database type dictionary for engine defaults.
- **External Databases Without Profile Files** — Derive the external database profile from the application declaration when `.env.external-db` is no longer shipped, using `providers[].external.drivers`, `providers[].internal.service` and `datasource`; existing profile files still take precedence.
- **App Store Reload** — Add `POST /appstore/reload` and `websoft9 appstore reload [--json]` to rebuild the official and custom App Store catalogs from verified local assets under the shared synchronization lock, keeping snapshots and digests consistent while preserving the previous refresh endpoint and CLI command as deprecated aliases.
- **Application Secrets** — Install applications whose startup secrets must be encoded or signed (Airflow, Dify, LobeHub, Semaphore UI, Supabase) and applications that use comma-separated secret lists such as Strapi `APP_KEYS`, resolving variable references to their final values before signing JWTs while keeping the original reference expressions in `.env`.
- **Compose Workspace** — Warn before discarding unsaved edits when switching tabs or files, returning to the file list or leaving the page, and refresh in the background without losing the cursor, scroll position or unsaved text.

### Changed
- **App Store Contracts** — Support independent App Store root (`1`/`2`), catalog (`1`) and library (`1`/`2`) schema versions alongside the local browsing manifest schema, normalize flat and nested catalog packages before fingerprint checks, force a verified full package on library contract transitions, and distinguish unsupported contracts from transient sync failures in the Console without falling back to legacy ZIP archives.
- **App Store Synchronization** — Chain per-app deltas on library dataset versions, reconcile local and remote app indexes so skipped publications only download changed applications, repair or update shared `database-types.json` and `secret-rules.json` dictionaries independently, and stage downloads and checks before entering activation so unchanged datasets and pre-activation fetches keep verified assets available.
- **App Store Integrity and Offline Recovery** — Persist verified App Store release snapshots under `$WEBSOFT9_DATA_ROOT/appstore` alongside an image baseline at `/websoft9/appstore/image-state.json`, restore a complete verified Media/Library pair offline before services start on container recreation, gate official browsing, prewarm and installation with HTTP `503` (without static file fallback) when no verified pair is ready, roll back caught activation failures, and preserve operator-uploaded brand media across sync, reload and recovery.
- **Console Layout** — Keep dialogs scoped to the content area when the window is resized or the sidebar collapses, and make scheduled tasks, settings forms and the My Apps detail layout responsive.
- **Access Panel Localization** — Format the certificate expiry date with `Intl.DateTimeFormat` and a translated label.
- **Access Panel Connections** — Show the addresses an application publishes for external clients and for other applications on the platform, including which container port a published port maps to.

### Fixed
- **Application File Sessions** — Distinguish a lost session (`SFTP Session Expired`, `404`, or a deleted connection) from a directory the account cannot read, so a connection without host file permissions keeps its session instead of being rebuilt on every entry and marked ended after a refresh. That rebuild made a working connection report “the current host connection is no longer available”, opened two sessions per connection switch and dropped the file view to the error state. Stored snapshots are verified against the server instead of being trusted for 60 seconds, renewing or switching the session of a tab no longer counts twice against the workspace connection limit, selecting the same connection in the dialog re-checks a snapshot flagged unavailable, and the platform account reuses its session instead of being recreated on every entry.
- **File Browser Permission Message** — Name the account that was actually used instead of always blaming the platform SFTP account, and include the underlying host error so a permission problem is not mistaken for an expired session.
- **Administrator Mode While Switching Connections** — Probe `sudo` support on a dedicated SSH connection with a 30 second cache so opening a view while the connection is still warming up no longer reports administrator mode as unavailable (the retry button appearing and disappearing after each refresh), keep the last known status per connection so a switch immediately shows that connection's own password requirement, retry a transient probe once, and ignore late responses for another connection. Removing a saved connection now clears every elevation scope and probe result it owned.
- **Deleting an SFTP Connection** — Release only the application file sessions of the deleted connection, dropping their path grants and cached SSH client instead of failing on a missing session field.
- **Installation Without Web Ports** — Apps that publish neither `W9_HTTP_PORT` nor `W9_HTTPS_PORT` now return a readable `400` and roll back the repository and stack instead of raising `UnboundLocalError`.
- **Prewarm History** — Resolve the task name and retry-blocked state per run instead of labelling every row with the last task in the list.
- **Platform Settings** — Re-read the existing configuration before writing so unrelated sections survive an update, and detect self-signed platform certificates by comparing subject and issuer fields.
- **Container Operations** — Return `404` for a missing container, tolerate `304`/`404` when restarting, preserve the original error details when removing stacks and volumes, and keep one broken stack from failing the whole Compose list.
- **SSH Configuration** — Write the SFTP `sshd` configuration idempotently so repeated setup does not stack duplicate directives.
- **Application Databases** — Preserve legacy rendering for installations without a `database[]` declaration and report an unknown authentication state instead of claiming no authentication is required.
- **External Database Connections** — Show the external database connection of stopped applications again instead of unknown values.

## [2.4.4] - 2026-10-27

### Added
- **Administrator Mode for File Browsing** — Elevate an SSH connection with `sudo` to read and write application directories, using passwordless sudo when available or a one-time password that stays in memory only.
- **Scoped Elevation** — Keep administrator mode per connection and per application volume instead of one global flag, so enabling it on one connection never changes another.
- **Connection Switching** — Switch the connection used by an open application file session from the workspace, without closing the workspace or losing other tabs.
- **Session Restore Tests** — Add Playwright unit and end-to-end suites plus backend tests covering elevation, session cleanup and terminal view isolation.

### Changed
- **Application File Access** — Choose the platform account or an existing local connection in one dialog, keep the last choice, and reuse it the next time application files are opened.
- **Terminal and Files Views** — Remember the active view per connection, so switching connections no longer switches every other connection between Terminal and Files.
- **Session Lifecycle** — Signing out now closes server-side terminal and application file sessions and clears browser snapshots; sessions that the server no longer knows are marked as ended instead of reported as connected.
- **Platform SFTP Account** — Reuse the existing `websoft9-sftp` account when it is compliant and pick a `websoft9-<suffix>` name on conflict, with state files tracked by name.
- **SFTP Dialogs** — Show connection rows on one line, keep the platform account description short and drop the duplicated elevation controls from the application SFTP dialog.

### Fixed
- **Account Drift** — Stop application file sessions from silently falling back to another saved connection, such as `local` or `root`, after the selected connection was deleted; the request now fails with `Host Access Profile Not Found` instead.
- **Host List** — Keep the host list open when a connection is deleted from it.
- **Remembered Connection** — Remember connections created on the fly while opening application files, so the next attempt does not ask again.
- **Session Tabs** — Keep the tab strip visible during workspace bootstrap and while a stale session is replaced, so the tab count no longer dips while switching.
- **Password Elevation** — Validate the sudo password before opening the file channel and bound channel timeouts, so an invalid password reports an error instead of hanging.
- **Elevation Detection** — Classify passwordless, password and forbidden sudo states correctly, including `interactive authentication is required` responses.
- **Application Volume Access** — Create the session even when the directory is not readable yet, and report the permission problem in the file browser instead of failing the connection.

## [2.4.3] - 2026-10-23

### Added
- **Operational CLI** — Expand the `websoft9` CLI with application, app store, backup, database, service, log and settings commands, including JSON output for scripts and automation.
- **Compose Workspace** — Manage container stacks through the platform API and CLI alongside application deployments.
- **Platform SFTP Account** — Provision a platform-managed SSH account for an application and authorize it for that application's directories only.
- **Application File Access Choices** — Choose how to open application files — the platform account or an existing local SSH connection — and reuse the last choice.
- **Image Accelerators** — Configure Docker registry accelerators and mirrors from Platform Settings, with an ordered fallback when a registry is unavailable.
- **App Image Prewarm** — Prewarm application images from the App Store and cancel a running installation.
- **Scheduled Maintenance** — Run platform maintenance jobs, including image prewarm tasks, as managed scheduled tasks.
- **Scheduled Log Cleanup** — Clean platform logs on a schedule with a structured execution log and run history.
- **Installation Secrets** — Generate installation secrets for application templates and stage them with the install task.
- **SMTP and Password Recovery** — Configure SMTP delivery in Platform Settings and recover a password with an email verification code.

### Changed
- **Application SFTP** — Improve application file sessions and the host connection lifecycle, including reconnects, non-root accounts and cleanup behaviour.
- **Access Denied Handling** — Offer sudo elevation or the platform account when a local connection cannot read the application directory, with clearer guidance on what each option does.
- **Terminal Workspace** — Open the terminal workspace only after the application SFTP session is ready.
- **Permission Helper** — Run the ACL helper inside the product image instead of relying on tools installed on the host.
- **App Credentials** — Refine application credential handling and the access details shown in My Apps.
- **Scheduled Tasks** — Improve task editing, run history and manual execution.
- **Mirror Settings** — Improve Docker mirror and accelerator management, including validation and status feedback.
- **HTTPS Provisioning** — Support `defaultScheme` HTTPS provisioning for application domains.
- **App Store Sync** — Keep store metadata consistent during runtime synchronization and catalog rebuilds.

### Fixed
- **Image Prewarm** — Refine prewarm dispatch, retries and failure reporting.
- **Image Pull Errors** — Explain every failed image pull source instead of reporting a generic failure.
- **App Store Counts** — Count the catalogue the store actually serves.
- **Install Dialogs** — Align installation dialogs with the current prewarm flow.
- **My Apps** — Support non-root application SFTP and refine the detail page layout.

## [2.4.2] - 2026-09-23

### Added
- **In-Console Platform Upgrade** — Upgrade the platform from Platform Settings with a channel-aware update check, staged download with SHA256 verification, pre-pulled images, automatic release download, and apply progress.
- **Upgrade Failure Recovery** — Explain and retry a failed upgrade: a failure record with reason, exit code and log path, `GET /settings/upgrade/logs`, and `POST /settings/upgrade/retry` that reuses the staged release without downloading again.
- **Port Suggestions** — Suggest free host ports from a configurable range (`[port_allocation]`, default 9001-9099) with `POST /ports/suggest` and `GET /ports/check`.
- **App Update Times** — Publish per-app update times into the store manifest and show the last update time in application details.
- **Platform Readiness** — Add a readiness service so the setup wizard, console and app store sync agree on when the platform is usable.

### Changed
- **Image Pulling** — Pull install and utility images through a shared direct → Amazon ECR Public → accelerator fallback chain.
- **Backups** — Cache snapshots and pre-pull the restic image to speed up backup and restore.
- **Install Ports** — Drive install ports from the platform port range instead of pre-filled template values, with availability feedback and an application-ports deep link in Settings.
- **App Store Sync** — Streamline sync feedback, coordinate it with setup readiness, and rebuild local catalog manifests.
- **Console** — Add startup and connection feedback, refine the upgrade progress experience, and align lint, i18n and type checks.

### Fixed
- **Upgrade Runner** — Report real apply phases, dispatch automatic downloads through AppHub, keep the prepared task inside the staging directory, keep the update check read-only, and restore the previous deployment on rollback.
- **Upgrade Checks** — Keep the check endpoint read-only so the download action stays visible to the operator.
- **Readiness** — Prevent the overview health probe from blocking itself and improve startup health feedback.
- **Terminal** — Avoid blocking the event loop and preserve sessions after a failed SSH connection.
- **Docker** — Seed the platform nginx limit zones before NPM starts so domain bindings survive restarts.
- **App Store Assets** — Never fail a build or sync over a missing display logo; drop unusable values and fall back to the default icon.
- **App Store Compatibility** — Harden handling of older catalog datasets.
- **Install Forms** — Allow shared install form ports and suggest database ports unless the profile uses an external database.
- **Maintenance** — Drop stale duplicate platform scripts and harden Docker install and backup restore tests.

## [2.4.1] - 2026-09-07

### Added
- **Custom Applications** — Add a local custom application catalog with category filtering, application details, and validation for application metadata and library templates.
- **Application Catalog CLI** — Add `websoft9 app refresh` to rebuild the custom application catalog, with JSON output for scripts and AI-assisted workflows.
- **Registry Fallback** — Add Amazon ECR Public as an installation image-pull fallback when Docker Hub is unavailable.

### Changed
- **App Store** — Unify platform and custom application manifests so both application sources share search, category filtering, and installation flows.
- **App Store** — Refine custom application presentation, including a dedicated custom-applications filter and card label.
- **Release Delivery** — Publish release images through the Websoft9 Amazon ECR Public repository and retain tested development image aliases.

### Fixed
- **App Store Sync** — Preserve and refresh application catalog metadata reliably across runtime synchronization and manifest updates.
- **SSL Bindings** — Preserve custom SSL certificate bindings when the platform restarts.
- **Development Installation** — Retain the selected development image tag during installation.

## [2.4.0] - 2026-08-28

### Added
- **Scheduled Tasks** — Add managed scheduled tasks for recurring platform operations.
- **External Database Profiles** — Add install profiles for applications that use externally managed databases, including WordPress with external MySQL.
- **Platform Readiness** — Add a readiness endpoint and wait for the platform to become ready before the setup wizard proceeds.
- **Application CLI** — Add `websoft9 app install` with application settings, profiles, JSON payload input, and operator documentation.

### Changed
- **Installation** — Use the major-minor image tag for fresh installations, while upgrades continue to use the full release version.
- **Image Pulling** — Use registry mirror fallback when pulling utility images.

### Fixed
- **Terminal File Uploads** — Remove the gateway's default 1 MB API request limit for file uploads.
- **API Access** — Require an authenticated product operator session for AppHub API, Swagger, OpenAPI, and media routes; retain gateway-only internal trust authentication.
- **Application Installation** — Write the completion tracking log before cleaning up its parent task, preventing a false foreign-key failure after a successful install.
- **Terminal Connections** — Align fields in the new connection dialog.

## [2.3.4] - 2026-08-05

### Fixed
- **Setup Wizard** — Improve initialization loading, account form validation layout, and recovery after an application startup failure.
- **Gitea Integration** — Keep automatic sign-in working when the Gitea login page does not expose a CSRF token.

## [2.3.3] - 2026-08-03

### Added
- **App Store Recommendations** — Show related application recommendations based on installed applications.
- **Volume Browser** — Add read-only access to application volumes from My Apps.

### Changed
- **Media Storage** — Persist user-uploaded media files across product container upgrades.
- **Marketplace Configuration** — Migrate marketplace configuration from `bootstrap.json` to `config.ini`.

### Fixed
- **App Store Sync** — Refresh app store data when component versions change instead of incorrectly skipping synchronization.
- **Setup Wizard** — Simplify the post-install flow and automatically open the relevant My Apps dialog with installation progress.
- **My Apps** — Localize volume browser errors and prevent browser loading layout shifts.

## [2.3.2] - 2026-07-29

### Changed
- **Setup Wizard** — Optimized cloud marketplace initialization flow: reduced install wait timeout to 30 seconds with automatic redirect to My Apps, removed retry button to prevent duplicate installs, and permanently disables the wizard page once the bootstrap install is triggered. Validation errors now persist across page refreshes.
- **Host Access** — Improved connection save logic and credential entry dialog.

## [2.3.1] - 2026-07-28

### Added
- **Custom Fields** — My Apps overview now supports customizable fields with inline editing for application metadata management.
- **Docker Mirror Config** — Docker registry mirror configuration now serves as the single source of truth across the platform.

### Changed
- **Mirror Configuration** — Refactored mirror config to single source-of-truth model with data-safe schema migration and backup volume inventory tracking.

### Fixed
- **Product Auth** — Reset form state on mode change to prevent credential leakage across routes.
- **Legacy Migration** — Preserve legacy compose host paths during migration; only restart active Gitea-deployed stacks; skip Portainer stack wait when no stacks exist.
- **Domain Binding** — Fix error parsing to read `details` field instead of `detail` for accurate domain binding error messages.
- **Health Probe** — Keep port 9000 health probe available when HTTPS is enabled.
- **Cloud Marketplace** — Avoid `/auth/setup` flash by deferring redirect to frontend.
- **Channel & Edition** — Remove rc channel; clean up edition_key from version.json and CI pipelines.
- **Mirror URLs** — Handle legacy mirror URL format after upgrade.
- **Welcome Page** — Remove broken brand logo from port 80 welcome page (dynamic asset loading fails on non-console base URL).
- **Custom Fields UI** — Fix standalone card structure, schema migration framework, icon overlap, and empty-row persistence.

### Documentation
- Refine screenshot gallery layout and sizing for marketplace docs.
- Fix marketplace logo sizes, remove broken links, and use full-width screenshots.
- Add install/uninstall parameters, move Cloud Marketplace section upfront, and drop S3 mention.

## [2.3.0] - 2026-07-23

### Added
- **App Store v2** — Browse and install 200+ open source applications with category filtering, search, and one-click deployment.
- **My Apps** — Unified application lifecycle management: start, stop, restart, redeploy, view logs, and manage files per app.
- **File Manager** — Web-based file browser with upload, download, edit, delete, and permission management for container volumes.
- **Terminal** — Browser-based SSH terminal for remote server management with persistent session support.
- **Proxy & SSL** — Domain binding and free Let's Encrypt SSL certificate management via Nginx Proxy Manager integration.
- **Backups** — Scheduled backup jobs for applications and databases with local and S3 remote storage support.
- **User Management** — Multi-user accounts with role-based access control.
- **Docker Compose GUI** — Upload and deploy custom docker-compose stacks from the web console.
- **Services & Logs** — Real-time core service status monitoring and structured log viewer.
- **Setup Wizard** — Guided first-run initialization for administrator account and basic platform configuration.
- **Platform Settings** — Centralized configuration for ports, mirrors, certificates, branding, and runtime parameters.
- **Multi-language** — English and Chinese (中文) interface support.

### Changed
- **Architecture** — Migrated from Cockpit-based multi-container system to a single-container control plane. All core services (AppHub, Console, Gitea, Portainer, Nginx Proxy Manager) now run inside one Docker container managed by supervisord.
- **Frontend** — Complete rewrite from Cockpit React plugins to a standalone React 19 + TypeScript + Vite + MUI application.
- **Backend** — AppHub API refactored with modular router architecture, improved authentication, and internal gateway trust key mechanism.
- **Installation** — Simplified single-command installer with unified install/upgrade path.
- **Documentation** — Complete rewrite of all user-facing and developer documentation.

### Removed
- **Cockpit dependency** — The platform no longer depends on Red Hat Cockpit as the web framework or host management layer.
- **Legacy plugins** — Removed all Cockpit-based plugins (appstore, myapps, settings, nginx, portainer, gitea).

### Fixed
- **Install & Upgrade** — Comprehensive hardening of install, upgrade, and environment detection flows; resolve image tag from version.json when `--version` is not explicitly provided; decouple container detection from target channel in upgrade path; add version resolution to mixed environment; fix runtime detection and restore flow; fix channel image tag resolution.
- **Uninstall** — Clean up leftover files, fix purge exit semantics, and fill documentation gaps.
- **Docker** — Add cache buster for appstore sync layer to prevent stale image layers; fix file helper lifecycle and volumes smart mount; preserve file ownership on write/create operations.
- **Overview** — API now returns real-time data instead of cached values; fix locale display issues.
- **Terminal** — Fix text selection by removing interfering xterm CSS overrides; add explicit selection colors; use `getSelection()` for reliable text copy.
- **Welcome Page** — Increase health check timeout with retry; add server-level CORS header to prevent redirect errors; update statusError text for both English and Chinese.
- **App Store** — Fix sync persistence across container restarts; fix setup wizard polling timeout.
- **Cloud Marketplace** — Fix onboarding flow: logo display, setup routing, and loading state flicker.
- **Notifications** — Repair WeChat notification shell escaping and timing; replace Cloudflare PURGE_URLS with PURGE_EVERYTHING for cache invalidation.
- **Documentation** — Update demo password in README; correct install URL path (remove `/platform/` segment).
- Docker registry mirror fallback list updated to improve image pull success rate in restricted network environments.

