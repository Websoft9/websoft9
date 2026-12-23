from __future__ import annotations

import asyncio
import base64
import contextlib
import ipaddress
import json
import os
import re
import shutil
import tempfile
import time
import urllib.request
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from textwrap import dedent
from typing import Any, Tuple, cast
from urllib.parse import urlsplit

import aiodocker
import docker
import requests
import yaml

from src.core.config import ConfigManager
from src.core.envHelper import EnvHelper
from src.core.exception import CustomException
from src.core.logger import logger
from src.schemas.appInstall import appInstall
from src.schemas.appResponse import AppResponse
from src.services.app_status import (
    add_installing_logs,
    appInstalling,
    appInstallingCancelled,
    appInstallingError,
    begin_install_deploy,
    install_cancel_requested,
    list_install_tasks_readonly,
    mark_install_cancelled,
    modify_app_information,
    remove_app_from_errors_by_app_id,
    remove_app_installation,
    remove_installation_logs,
    set_install_phase,
    start_app_installation,
)
from src.services.appstore_availability import require_appstore_assets
from src.services.common_check import check_endpointId
from src.services.external_database import (
    EXTERNAL_DATABASE_CONNECTION_SETTING_KEYS,
    external_database_declaration_from_variables,
    filter_external_database_profiles,
    read_datasource,
)
from src.services.git_manager import GitManager
from src.services.gitea_manager import GiteaManager
from src.services.image_pull import (
    ImagePullError,
    InstallCancelled,
    collect_compose_images,
    pull_error_detail,
    pull_with_fallback,
    pull_with_fallback_async,
    validate_image_reference,
)
from src.services.install_profile import (
    external_database_datasource_values,
    external_database_mapping,
    get_external_database_type,
    get_port_check_settings,
    is_external_database_profile,
    materialize_profile_template,
    remove_env_keys,
    validate_external_database_connection,
)
from src.services.install_secrets import forget_install_secrets, initialize_install_secrets
from src.services.installed_app_state import (
    InstalledAppSnapshot,
    derive_identity,
    load_installed_app_snapshot,
    parse_env_text,
    read_installed_env,
    resolve_declared_port,
)
from src.services.integration_credentials import IntegrationCredentialProvider
from src.services.port_claims import declared_port_claims
from src.services.portainer_manager import PortainerManager
from src.services.proxy_manager import ProxyManager
from src.services.service_package import (
    add_compose_port_mapping,
    copy_service_template,
    format_service_compose,
    prepare_service_package,
    resolve_service_package,
    service_access_capability,
)
from src.utils.async_utils import AsyncWrapper
from src.utils.file_manager import FileHelper
from src.utils.password_generator import PasswordGenerator


class AppManger:
    # 简单的类级缓存
    _cache: dict[str, Any] = {}
    _cache_timestamps: dict[str, Any] = {}
    _cache_ttl = 300  # 5分钟缓存
    _missing_stack_containers_error = "No containers were created for this stack."
    # Portainer still reports the stack as Active, but every container is gone
    # (removed outside Portainer, or lost together with the Docker daemon state).
    # It is an error for the operator, yet it is exactly the state redeploy has
    # to repair — so it must stay eligible for redeploy.
    _stack_error_status = 4

    @classmethod
    def clear_cache(cls):
        """清除所有缓存"""
        cls._cache.clear()
        cls._cache_timestamps.clear()

    @classmethod
    def clear_cache_by_pattern(cls, pattern: str):
        """根据模式清除缓存"""
        keys_to_remove = [key for key in cls._cache if pattern in key]
        for key in keys_to_remove:
            cls._cache.pop(key, None)
            cls._cache_timestamps.pop(key, None)

    def _get_capability_flags(self, app_name: str | None) -> tuple[bool, bool]:
        normalized_name = (app_name or "").strip()
        if not normalized_name:
            return False, False

        system_config = ConfigManager("system.ini")
        php_apps = {item.strip() for item in (system_config.get_value("php_apps", "keys") or "").split(",") if item.strip()}
        monitor_apps = {
            item.strip() for item in (system_config.get_value("appmonitor", "keys") or "").split(",") if item.strip()
        }

        return normalized_name in php_apps, normalized_name in monitor_apps

    def _parse_app_env(
        self, app_env: list[str] | None
    ) -> tuple[dict[str, str], str | None, str | None, str | None, str | None, str | bool]:
        app_env_format: dict[str, str] = {}
        app_name = None
        app_dist = None
        app_version = None
        w9_url = None
        w9_url_replace: str | bool = False

        for item in app_env or []:
            parts = item.split("=", 1)
            if len(parts) == 2:
                key, value = parts
            else:
                key = parts[0]
                value = ""

            app_env_format[key] = value
            if key == "W9_APP_NAME":
                app_name = value
            elif key == "W9_DIST":
                app_dist = value
            elif key == "W9_VERSION":
                app_version = value
            elif key == "W9_URL_REPLACE":
                w9_url_replace = value
            elif key == "W9_URL":
                w9_url = value

        return app_env_format, app_name, app_dist, app_version, w9_url, w9_url_replace

    def _derive_app_identity(
        self,
        app_id: str,
        template: dict | None = None,
        container_env: dict[str, str] | None = None,
        snapshot: InstalledAppSnapshot | None = None,
    ) -> dict[str, str | None]:
        return derive_identity(
            app_id,
            template=template,
            container_env=container_env,
            snapshot=snapshot,
        )

    def _read_app_name_from_gitea_env(self, app_id: str) -> str | None:
        """Legacy fallback: read W9_APP_NAME from the .env file in the Gitea repo."""
        try:
            gitea = GiteaManager()
            env_content = gitea.get_file_raw_from_repo(app_id, ".env")
            if not env_content:
                return None
            for line in env_content.split("\n"):
                line = line.strip()
                if line.startswith("W9_APP_NAME="):
                    raw = str(line.split("=", 1)[1].strip())
                    return raw.strip("'\"")
        except Exception:
            return None
        return None

    _SAFE_ENV_KEYS = frozenset(
        {
            "W9_APP_NAME",
            "W9_DATABASE_MODE",
            "W9_DB_EXPOSE",
            "W9_DB_HOST_SET",
            "W9_DB_PORT_SET",
            "W9_DB_NAME_SET",
            "W9_DB_USER_SET",
            "W9_DB_PASSWORD_SET",
            "W9_NETWORK",
            "WORDPRESS_DB_HOST",
            "WORDPRESS_DB_NAME",
            "WORDPRESS_DB_USER",
            "WORDPRESS_DB_PASSWORD",
        }
    )

    def _declared_datasource(self, app_id: str, snapshot: InstalledAppSnapshot | None = None) -> dict[str, str]:
        """Connection variables the instance template declares in ``database[]``."""
        try:
            variables: dict[str, Any] | None
            if snapshot is not None:
                variables = snapshot.template
            else:
                raw = GiteaManager().get_file_raw_from_repo(app_id, "variables.json")
                variables = json.loads(raw) if raw else None
        except Exception:
            return {}
        declaration = external_database_declaration_from_variables(variables)
        datasource = declaration["datasource"] if declaration else {}
        return datasource if isinstance(datasource, dict) else {}

    @staticmethod
    def _external_connection(env: dict[str, str], datasource: dict[str, str] | None) -> dict[str, str]:
        """Read the connection an external installation actually uses.

        The declaration owns the variable names, so the values are reversed out
        of them first. Instances installed before the declaration stored the same
        connection under platform-owned keys, which stay as a fallback.
        """
        mapped = read_datasource(datasource, env) if isinstance(datasource, dict) and datasource else {}

        def value(semantic: str, legacy_key: str) -> str:
            return (mapped.get(semantic) or env.get(legacy_key) or "").strip()

        host = value("host", "W9_DB_HOST_SET")
        port = value("port", "W9_DB_PORT_SET")
        if not port:
            # ``${host}:${port}`` targets (such as WordPress) keep the port in
            # the host value instead of a variable of their own.
            head, _, tail = host.rpartition(":")
            if head and tail.isdigit():
                host, port = head, tail
        return {
            "host": host,
            "port": port,
            "name": value("name", "W9_DB_NAME_SET"),
            "user": value("user", "W9_DB_USER_SET"),
            "password": mapped.get("password") or env.get("W9_DB_PASSWORD_SET") or "",
        }

    def _read_safe_app_env_from_gitea(self, app_id: str, snapshot: InstalledAppSnapshot | None = None) -> dict[str, str]:
        try:
            if snapshot is not None:
                entries = snapshot.env
            else:
                env_content = GiteaManager().get_file_raw_from_repo(app_id, ".env")
                if not env_content:
                    return {}
                entries = parse_env_text(env_content)
            if not entries:
                return {}
            allowed_keys = set(self._SAFE_ENV_KEYS)
            if entries.get("W9_DATABASE_MODE") == "external":
                # Declaration-only templates name the connection variables
                # themselves (``HOST``/``PORT`` for Odoo), so the allow list is
                # extended from the repository instead of hard-coding keys.
                allowed_keys |= set(self._declared_datasource(app_id, snapshot))
            return {key: value for key, value in entries.items() if key in allowed_keys}
        except Exception:
            return {}

    def _merge_repo_env_fallback(
        self,
        runtime_env: dict[str, str],
        snapshot: InstalledAppSnapshot | None,
        app_id: str,
    ) -> dict[str, str]:
        """Fill missing legacy markers from the repository `.env`.

        Older installations can carry ``W9_DB_EXPOSE`` only in their project
        ``.env`` while the already-running container predates that variable (or
        its compose file never forwarded it). Runtime values stay authoritative;
        only missing safe keys are backfilled so old database panels keep
        working without guessing.
        """
        repo_env = self._read_safe_app_env_from_gitea(app_id, snapshot)
        if not repo_env:
            return runtime_env
        merged = dict(runtime_env)
        for key in self._SAFE_ENV_KEYS:
            if (merged.get(key) or "").strip():
                continue
            value = repo_env.get(key)
            if value and value.strip():
                merged[key] = value
        return merged

    def _enrich_proxy_hosts(
        self, proxy_hosts: list[dict] | None, w9_url_replace: str | bool = False, w9_url: str | None = None
    ) -> list[dict]:
        enriched_hosts: list[dict] = []
        for proxy_host in proxy_hosts or []:
            host = dict(proxy_host)
            host["w9_url_replace"] = w9_url_replace
            host["w9_url"] = w9_url
            enriched_hosts.append(host)
        return enriched_hosts

    def _group_proxy_hosts_by_app(self, proxy_hosts: list[dict] | None) -> dict[str, list[dict]]:
        proxy_hosts_by_app: dict[str, list[dict]] = {}
        for proxy_host in proxy_hosts or []:
            app_id = proxy_host.get("forward_host")
            if isinstance(app_id, str) and app_id:
                proxy_hosts_by_app.setdefault(app_id, []).append(proxy_host)
        return proxy_hosts_by_app

    def _get_proxy_hosts_safe(self) -> list[dict]:
        try:
            hosts: list[dict] = ProxyManager().get_proxy_hosts()
            return hosts
        except CustomException as exc:
            logger.warning(f"Proxy host listing unavailable during app inventory: {exc.details or exc.message}")
            return []
        except Exception as exc:
            logger.warning(f"Proxy host listing unavailable during app inventory: {exc}")
            return []

    def _get_proxy_host_by_app_safe(self, app_id: str) -> list[dict]:
        try:
            hosts: list[dict] = ProxyManager().get_proxy_host_by_app(self._service_proxy_target(app_id))
            return hosts
        except CustomException as exc:
            logger.warning(f"Proxy host lookup unavailable for app {app_id}: {exc.details or exc.message}")
            return []
        except Exception as exc:
            logger.warning(f"Proxy host lookup unavailable for app {app_id}: {exc}")
            return []

    def _service_proxy_target(self, app_id: str) -> str:
        return app_id

    @staticmethod
    def _read_installed_template(app_id: str, snapshot: InstalledAppSnapshot | None = None) -> dict:
        if snapshot is not None:
            return snapshot.template
        try:
            raw = GiteaManager().get_file_raw_from_repo(app_id, "variables.json")
            template = json.loads(raw) if raw else {}
        except Exception:
            return {}
        return template if isinstance(template, dict) else {}

    @staticmethod
    def _app_is_database(template: dict) -> bool:
        legacy = template.get("database")
        if (isinstance(legacy, list) and legacy) or (isinstance(legacy, dict) and legacy):
            return True
        name, services = template.get("name"), template.get("services")
        if not isinstance(name, str) or not isinstance(services, dict):
            return False
        service = services.get(name)
        if not isinstance(service, dict):
            return False
        providers = service.get("providers")
        if any(isinstance(provider, dict) and provider.get("type") == "internal" for provider in providers or []):
            return True
        for port in service.get("ports") or []:
            for endpoint in port.get("endpoints") or [] if isinstance(port, dict) else []:
                if not isinstance(endpoint, dict):
                    continue
                roles = endpoint.get("roles")
                scheme = endpoint.get("scheme")
                if (isinstance(roles, list) and "db" in roles) or (
                    isinstance(scheme, str)
                    and scheme.strip().lower()
                    in {
                        "mysql",
                        "mariadb",
                        "postgres",
                        "postgresql",
                        "mongodb",
                        "redis",
                        "mssql",
                        "sqlserver",
                        "oracle",
                        "clickhouse",
                        "couchdb",
                        "bolt",
                    }
                ):
                    return True
        return False

    def _group_volumes_by_app(self, volumes: list[dict] | None) -> dict[str, list[dict]]:
        volumes_by_app: dict[str, list[dict]] = {}
        for volume in volumes or []:
            labels = volume.get("Labels") or {}
            app_id = labels.get("com.docker.compose.project")
            if isinstance(app_id, str) and app_id:
                volumes_by_app.setdefault(app_id, []).append(volume)
        return volumes_by_app

    def _normalize_locale(self, locale: str | None) -> str:
        normalized_locale = (locale or "en").strip().lower()
        return "zh" if normalized_locale.startswith("zh") else "en"

    def _get_default_media_path(self, locale: str | None, kind: str) -> str:
        normalized_locale = self._normalize_locale(locale)
        if kind == "screenshot":
            return "/default-screenshot.png" if normalized_locale == "zh" else "/default-screenshot-en.png"
        return "/default.png" if normalized_locale == "zh" else "/default-en.png"

    def _normalize_remote_media_url(self, remote_url: str | None, locale: str | None, kind: str) -> str:
        fallback_path = self._get_default_media_path(locale, kind)
        normalized_url = (remote_url or "").strip()
        if not normalized_url:
            return fallback_path

        if normalized_url.startswith("/"):
            return normalized_url

        parsed = urlsplit(normalized_url)
        if parsed.scheme not in {"http", "https"}:
            return fallback_path
        return normalized_url

    def _normalize_available_app_media(self, item: dict[str, object], locale: str | None) -> dict[str, object]:
        normalized_item = dict(item)

        logo = normalized_item.get("logo")
        normalized_logo = dict(logo) if isinstance(logo, dict) else {}
        normalized_logo["imageurl"] = self._normalize_remote_media_url(normalized_logo.get("imageurl"), locale, "logo")
        normalized_item["logo"] = normalized_logo

        screenshots_value = normalized_item.get("screenshots")
        normalized_screenshots: list[dict[str, object]] = []
        if isinstance(screenshots_value, list):
            for screenshot in screenshots_value:
                if not isinstance(screenshot, dict):
                    continue

                normalized_screenshot = dict(screenshot)
                normalized_screenshot["value"] = self._normalize_remote_media_url(
                    normalized_screenshot.get("value"), locale, "screenshot"
                )
                normalized_screenshots.append(normalized_screenshot)

        if not normalized_screenshots:
            normalized_screenshots.append(
                {
                    "id": f"{normalized_item.get('key', 'app')}-default-screenshot",
                    "key": "default",
                    "value": self._get_default_media_path(locale, "screenshot"),
                }
            )

        normalized_item["screenshots"] = normalized_screenshots
        return normalized_item

    def _is_stale_install_task(self, install_task: dict, now: datetime, timeout_minutes: int = 30) -> bool:
        updated_at = install_task.get("updated_at")
        if not isinstance(updated_at, str) or not updated_at:
            return False

        try:
            updated_at_dt = datetime.fromisoformat(updated_at.replace("Z", "+00:00"))
        except ValueError:
            return False

        if updated_at_dt.tzinfo is None:
            updated_at_dt = updated_at_dt.replace(tzinfo=timezone.utc)

        return now - updated_at_dt > timedelta(minutes=timeout_minutes)

    def _resolve_stack_runtime_state(self, stack_status: int, stack_containers: list[dict] | None) -> Tuple[int, str | None]:
        if stack_status == 1 and not stack_containers:
            return self._stack_error_status, self._missing_stack_containers_error

        if stack_status == 1 and stack_containers:
            normalized_states = {
                str(container.get("State") or container.get("Status") or "").strip().lower() for container in stack_containers
            }
            running_states = {"running", "healthy"}
            if normalized_states and normalized_states.isdisjoint(running_states):
                # All containers are non-running.  Distinguish between a
                # deliberate stop (containers exited cleanly — still "Active")
                # and a genuine error (containers are dead / stuck).
                error_states = {"dead", "created"}
                if normalized_states and normalized_states.isdisjoint(error_states):
                    # All containers are in a normal stopped state (e.g. "exited").
                    # The stack is still Active — just not running right now.
                    return stack_status, None
                return self._stack_error_status, "Containers were created for this stack but none of them are running."

        return stack_status, None

    def _get_install_error_by_app_id(
        self, app_id: str | None, *, readonly_install_state: bool = False
    ) -> dict[str, Any] | None:
        if not app_id:
            return None

        entries = list_install_tasks_readonly((4,)) if readonly_install_state else appInstallingError.items()
        for _, app in entries:
            if app.get("app_id") == app_id:
                return app
        return None

    def _resolve_display_error(
        self, app_id: str | None, runtime_error: str | None, *, readonly_install_state: bool = False
    ) -> str | None:
        install_error = self._get_install_error_by_app_id(app_id, readonly_install_state=readonly_install_state)
        if install_error:
            preserved_error = str(install_error.get("error") or "").strip()
            if preserved_error:
                return preserved_error

        if runtime_error == self._missing_stack_containers_error:
            logged_error = self._get_logged_stack_deploy_error(app_id)
            if logged_error:
                return logged_error

        return runtime_error

    def _get_logged_stack_deploy_error(self, app_id: str | None, max_lines: int = 200) -> str | None:
        if not app_id:
            return None

        log_dirs: list[Path] = []
        configured_log_dir = os.getenv("WEBSOFT9_LOG_DIR")
        if configured_log_dir:
            log_dirs.append(Path(configured_log_dir))

        current_log_dir = Path(os.getcwd()) / "logs"
        repo_log_dir = Path(__file__).resolve().parents[2] / "logs"

        log_dirs.extend([current_log_dir, repo_log_dir])

        seen_paths: set[Path] = set()
        stack_error_prefix = f"Create stack:{app_id} "

        for log_dir in log_dirs:
            error_log_path = log_dir / "apphub_error.log"
            if error_log_path in seen_paths or not error_log_path.exists():
                continue
            seen_paths.add(error_log_path)

            try:
                with error_log_path.open("r", encoding="utf-8", errors="ignore") as handle:
                    recent_lines = handle.readlines()[-max_lines:]
            except OSError:
                continue

            for line in reversed(recent_lines):
                if stack_error_prefix not in line:
                    continue

                details_match = re.search(r'error:\s*\d+:(\{.*\})\s*$', line.strip())
                if details_match:
                    try:
                        payload = json.loads(details_match.group(1))
                    except json.JSONDecodeError:
                        payload = None

                    if isinstance(payload, dict):
                        details = str(payload.get("details") or "").strip()
                        if details:
                            return details

                suffix = line.split(stack_error_prefix, 1)[-1]
                if " error: " in suffix:
                    fallback = suffix.split(" error: ", 1)[-1].strip()
                    if fallback:
                        return fallback

        return None

    def _ensure_media_asset(self, file_name: str) -> str:
        base_path = ConfigManager("system.ini").get_value("app_media", "path")
        asset_path = os.path.join(base_path, file_name)
        if os.path.exists(asset_path):
            return asset_path

        try:
            self._sync_media_assets_from_artifact(base_path)
        except Exception as exc:
            logger.error(f"Runtime media asset sync failed while restoring {file_name}: {exc}")

        if not os.path.exists(asset_path):
            logger.error(f"App media asset missing after sync attempt: {asset_path}")
            raise CustomException(
                status_code=500, message="Internal Server Error", details=f"Required app media asset is missing: {file_name}"
            )

        return asset_path

    def _sync_media_assets_from_artifact(self, base_path: str) -> None:
        media_json_dir = Path(base_path)
        target_dir = media_json_dir.parent
        marker_path = media_json_dir / "product_en.json"
        if marker_path.exists():
            return

        artifact_base = os.getenv("WEBSOFT9_ARTIFACT_BASE", "https://artifact.websoft9.com").rstrip("/")
        from src.services.product_runtime_state import read_release_channel

        channel = read_release_channel(Path("/websoft9/version.json"))

        package_name = os.getenv("WEBSOFT9_MEDIA_PACKAGE", "media-dev.zip" if channel == "dev" else "media-latest.zip")
        package_url = f"{artifact_base}/{channel}/websoft9/plugin/media/{package_name}"

        with tempfile.TemporaryDirectory(prefix="websoft9-media-") as temp_dir_name:
            temp_dir = Path(temp_dir_name)
            zip_path = temp_dir / package_name
            extract_dir = temp_dir / "extract"
            extract_dir.mkdir(parents=True, exist_ok=True)

            request = urllib.request.Request(
                package_url,
                headers={
                    "User-Agent": "Websoft9-AppHub/1.0",
                    "Accept": "application/zip,application/octet-stream;q=0.9,*/*;q=0.8",
                },
            )
            with urllib.request.urlopen(request) as response, zip_path.open("wb") as output:
                shutil.copyfileobj(response, output)

            with zipfile.ZipFile(zip_path) as archive:
                archive.extractall(extract_dir)

            source_root = extract_dir / "media"
            if not source_root.exists():
                children = [child for child in extract_dir.iterdir() if child.is_dir()]
                source_root = children[0] if len(children) == 1 else extract_dir

            target_dir.mkdir(parents=True, exist_ok=True)
            shutil.copytree(source_root, target_dir, dirs_exist_ok=True)

        if not marker_path.exists():
            raise RuntimeError(f"Media assets are still missing after artifact sync: {marker_path}")

    def get_php_info(self, app_id: str, endpointId: int | None = None):
        try:
            portainerManager = PortainerManager()

            if endpointId:
                check_endpointId(endpointId, portainerManager)
            else:
                endpointId = portainerManager.get_local_endpoint_id()

            if not portainerManager.check_stack_exists(app_id, endpointId):
                raise CustomException(status_code=400, message="Invalid Request", details=f"{app_id} Not Found")

            app_containers = portainerManager.get_containers_by_stack_name(app_id, endpointId)
            if not app_containers:
                raise CustomException(status_code=400, message="Invalid Request", details="No containers found for this app")

            docker_client = docker.from_env()
            candidate_containers = sorted(
                app_containers,
                key=lambda container: (
                    0 if container.get("State") == "running" else 1,
                    0 if f"/{app_id}" in container.get("Names", []) else 1,
                ),
            )

            for candidate in candidate_containers:
                candidate_id = candidate.get("Id", "")
                if not candidate_id:
                    continue

                try:
                    container = docker_client.containers.get(candidate_id)
                    php_version_result = container.exec_run("php -v")
                    php_modules_result = container.exec_run("php -m")
                except docker.errors.APIError:
                    continue

                if php_version_result.exit_code != 0 or php_modules_result.exit_code != 0:
                    continue

                php_version_raw = php_version_result.output.decode("utf-8", errors="ignore")
                php_modules_raw = php_modules_result.output.decode("utf-8", errors="ignore")

                version_match = re.search(r"PHP\s+(\d+\.\d+\.\d+)", php_version_raw)
                php_version = f"PHP {version_match.group(1)}" if version_match else php_version_raw.strip()

                categorized_modules: dict[str, list[str]] = {"PHP Modules": []}
                current_category = "PHP Modules"

                for module in php_modules_raw.strip().splitlines():
                    normalized_module = module.strip()
                    if not normalized_module:
                        continue

                    if normalized_module.startswith("[") and normalized_module.endswith("]"):
                        current_category = normalized_module[1:-1]
                        categorized_modules[current_category] = []
                        continue

                    categorized_modules.setdefault(current_category, []).append(normalized_module)

                return {
                    "version": php_version,
                    "modules": categorized_modules,
                }

            raise CustomException(
                status_code=400,
                message="Invalid Request",
                details="PHP runtime is not available for any running container in this app",
            )
        except CustomException:
            raise
        except docker.errors.NotFound:
            raise CustomException(status_code=400, message="Invalid Request", details="Main PHP container not found") from None
        except Exception as e:
            logger.error(f"Get php info by app_id:{app_id} error:{e}")
            raise CustomException() from e

    def request_php_migration(self, app_id: str, target_version: str, remarks: str, endpointId: int | None = None):
        try:
            php_info = self.get_php_info(app_id, endpointId)
            app_detail = self.get_app_by_id(app_id, endpointId)
            webhook_url = ConfigManager("system.ini").get_value("webhook", "wechat")

            normalized_target_version = (target_version or "").strip()
            normalized_remarks = (remarks or "").strip()

            if not normalized_target_version:
                raise CustomException(status_code=400, message="Invalid Request", details="Target PHP version is required")
            if not normalized_remarks:
                raise CustomException(status_code=400, message="Invalid Request", details="Migration remarks are required")
            if not webhook_url:
                raise CustomException(status_code=500, message="Invalid Request", details="Webhook URL is not configured")

            app_name = app_detail.app_name or app_detail.app_id or app_id
            current_version = php_info.get("version") or "Unknown"

            payload = {
                "msgtype": "markdown",
                "markdown": {
                    "content": dedent(
                        f"""
                        <font color="warning">PHP版本迁移申请</font>
                        >应用名称：<font color="comment">{app_name}</font>
                        >应用ID：<font color="comment">{app_id}</font>
                        >当前版本：<font color="comment">{current_version}</font>
                        >目标版本：<font color="comment">PHP {normalized_target_version}</font>
                        >备注信息：<font color="comment">{normalized_remarks}</font>
                        """
                    ).strip(),
                },
            }

            response = requests.post(webhook_url, json=payload, timeout=15)
            response.raise_for_status()

            response_body = response.json() if response.content else {}
            if response_body.get("errcode", 0) != 0:
                raise CustomException(
                    status_code=502,
                    message="Webhook Failed",
                    details=response_body.get("errmsg", "PHP migration request webhook rejected the payload"),
                )

            return {"message": "Success", "details": "PHP migration request submitted successfully"}
        except CustomException:
            raise
        except requests.RequestException as e:
            logger.error(f"Request php migration by app_id:{app_id} error:{e}")
            raise CustomException(
                status_code=502, message="Webhook Failed", details="Failed to submit the PHP migration request"
            ) from e
        except Exception as e:
            logger.error(f"Request php migration by app_id:{app_id} error:{e}")
            raise CustomException() from e

    def get_catalog_apps(self, locale: str):
        """
        Get catalog apps

        Args:
            locale (str): The language to get catalog apps from.
        """
        require_appstore_assets()
        try:
            normalized_locale = self._normalize_locale(locale)
            app_media_path = self._ensure_media_asset(f"catalog_{normalized_locale}.json")

            # Get the app catalog list
            with open(app_media_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data
        except (CustomException, Exception) as e:
            logger.error(f"Get app'catalog error:{e}")
            raise CustomException() from e

    def get_available_apps(self, locale: str):
        """
        Get available apps (Performance Optimized Version)

        Args:
            locale (str): The language to get available apps from.
        """
        require_appstore_assets()
        normalized_locale = self._normalize_locale(locale)
        initial_apps = ConfigManager("config.ini").get_value("initial_apps", "keys")
        cache_key = f"available_apps_{normalized_locale}_{initial_apps or 'all'}"
        media_path = ConfigManager("system.ini").get_value("app_media", "path")
        if not isinstance(media_path, str) or not media_path:
            logger.error("App store manifest path is not configured")
            raise CustomException(
                status_code=503,
                message="App Store Unavailable",
                details="The official app store manifest path is not configured.",
            )
        manifest_path = os.path.join(
            media_path,
            f"app-store-manifest_{normalized_locale}.json",
        )
        try:
            manifest_stat = os.stat(manifest_path)
            manifest_signature = (manifest_stat.st_mtime_ns, manifest_stat.st_size)
            if self._cache_timestamps.get(cache_key) == manifest_signature:
                return self._cache[cache_key]

            with open(manifest_path, "r", encoding="utf-8") as handle:
                manifest = json.load(handle)
            data = manifest.get("apps") if isinstance(manifest, dict) else None
            if (
                not isinstance(manifest, dict)
                or manifest.get("schemaVersion") != "1"
                or manifest.get("locale") != normalized_locale
            ):
                raise ValueError("manifest has an unsupported schema or locale")
            if not isinstance(data, list):
                raise ValueError("manifest must contain an apps array")
            for item in data:
                if (
                    not isinstance(item, dict)
                    or not isinstance(item.get("key"), str)
                    or not item["key"].strip()
                    or not isinstance(item.get("distribution"), list)
                    or not isinstance(item.get("settings"), dict)
                    or not isinstance(item.get("is_web_app"), bool)
                    or ("profiles" in item and not isinstance(item["profiles"], dict))
                    or ("help" in item and not isinstance(item["help"], dict))
                ):
                    raise ValueError("manifest contains an invalid app entry")

            app_keys_filter = {item.strip() for item in initial_apps.split(",") if item.strip()} if initial_apps else None
            if app_keys_filter:
                data = [item for item in data if item.get("key") in app_keys_filter]
            data = [self._normalize_available_app_media(item, normalized_locale) for item in data if isinstance(item, dict)]
            data = filter_external_database_profiles(data)
            self._cache[cache_key] = data
            self._cache_timestamps[cache_key] = manifest_signature
            return data
        except FileNotFoundError as exc:
            # A running App Store sync replaces the media tree, so the published manifest can be
            # absent for a moment.  Serving the last successful payload keeps the store usable
            # instead of failing the request while the sync finishes.
            cached_apps = self._cache.get(cache_key)
            if cached_apps is not None:
                logger.warning(f"App store manifest temporarily missing at {manifest_path}; serving the cached payload")
                return cached_apps
            logger.error(f"App store manifest unavailable at {manifest_path}: {exc}")
            raise CustomException(
                status_code=503,
                message="App Store Unavailable",
                details="The official app store manifest is unavailable or invalid.",
            ) from exc
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            logger.error(f"App store manifest unavailable at {manifest_path}: {exc}")
            raise CustomException(
                status_code=503,
                message="App Store Unavailable",
                details="The official app store manifest is unavailable or invalid.",
            ) from exc

    def _get_available_app_logo_map(self, locale: str | None) -> dict[str, str]:
        normalized_locale = self._normalize_locale(locale)
        try:
            available_apps = self.get_available_apps(normalized_locale)
        except Exception as exc:
            logger.warning(f"Failed to resolve available app logos for locale {normalized_locale}: {exc}")
            return {}

        logo_map: dict[str, str] = {}
        for item in available_apps or []:
            if not isinstance(item, dict):
                continue

            key = str(item.get("key") or "").strip().lower()
            logo = item.get("logo")
            image_url = ""
            if isinstance(logo, dict):
                image_url = str(logo.get("imageurl") or "").strip()

            if key and image_url:
                logo_map[key] = image_url

        return logo_map

    def _resolve_available_app_logo_url(
        self, logo_map: dict[str, str], app_name: str | None, app_id: str | None
    ) -> str | None:
        candidate = (app_name or "").strip().lower()
        if candidate:
            logo_url = logo_map.get(candidate)
            if logo_url:
                return logo_url

        return None

    @staticmethod
    def _is_truthy_flag(value: Any) -> bool:
        if isinstance(value, bool):
            return value
        if value is None:
            return False
        normalized = str(value).strip().lower()
        return normalized in {"1", "true", "yes", "on"}

    def _collect_repository_required_files(self, workspace_path: str) -> list[str]:
        required_files = ["docker-compose.yml", ".env"]
        compose_path = os.path.join(workspace_path, "docker-compose.yml")

        try:
            with open(compose_path, "r", encoding="utf-8") as handle:
                compose_document = yaml.safe_load(handle) or {}
        except Exception:
            return required_files

        for service in (compose_document.get("services") or {}).values():
            for volume in service.get("volumes") or []:
                source = None
                if isinstance(volume, str):
                    source = volume.split(":", 1)[0]
                elif isinstance(volume, dict):
                    source = volume.get("source")

                if not isinstance(source, str) or not source.startswith("./"):
                    continue

                relative_path = os.path.normpath(source[2:]).replace("\\", "/")
                absolute_path = os.path.join(workspace_path, relative_path)
                if os.path.isfile(absolute_path):
                    required_files.append(relative_path)

        return sorted(set(required_files))

    def _mark_stale_install_as_error(self, tracking_id: str, app: dict[str, Any]) -> None:
        install_app_id = app.get("app_id") or tracking_id
        message = (
            f"Installation for '{install_app_id}' expired before the app stack or repository became available. "
            "The previous install likely failed during repository cleanup or Portainer stack creation."
        )
        add_installing_logs(tracking_id, "Installation timed out", message)
        modify_app_information(tracking_id, message)

    def create_installation_tracking(self, app_install: appInstall, library_path: str | None = None) -> Tuple[str, str]:
        instance_prefix = app_install.app_id
        separator = "_"

        # Reserve ports now (template defaults + settings overrides) so concurrent
        # install requests see them before Docker containers are actually started.
        reserved_ports: set = set()
        # The template directory is best-effort: if the system settings or the library path are
        # unavailable we still want to create the tracking record, just without template ports.
        app_directory: str | None = None
        try:
            library_path = library_path or ConfigManager("system.ini").get_value("docker_library", "path")
            app_directory = os.path.join(library_path, app_install.app_name)
            template_metadata = Path(app_directory, "variables.json")
            if template_metadata.is_file():
                package = json.loads(template_metadata.read_text(encoding="utf-8"))
                if (
                    isinstance(package, dict)
                    and "services" not in package
                    and not Path(app_directory, "docker-compose.yml").is_file()
                ):
                    resolved = resolve_service_package(
                        Path(app_directory), app_install.edition.dist, app_install.edition.version
                    )
                    if resolved is not None:
                        _, package = resolved
                if (
                    isinstance(package, dict)
                    and isinstance(package.get("services"), dict)
                    and package.get("name") == app_install.app_name
                ):
                    instance_prefix = package["name"].replace("_", "-")
                    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,54}[a-z0-9]|[a-z0-9]", instance_prefix):
                        instance_prefix = app_install.app_id
                    separator = "-"
            env_path = os.path.join(library_path, app_install.app_name, ".env")
            if env_path and os.path.exists(env_path):
                with open(env_path) as _f:
                    for _line in _f:
                        _line = _line.strip()
                        if not _line or _line.startswith('#') or '=' not in _line:
                            continue
                        _k, _, _v = _line.partition('=')
                        if 'PORT_SET' in _k:
                            with contextlib.suppress(ValueError):
                                reserved_ports.add(int(_v.strip()))
        except Exception as _e:
            logger.warning(f"Port reservation: could not read template .env: {_e}")
        port_check_settings = get_port_check_settings(app_install.profile, app_install.settings, app_directory)
        if port_check_settings:
            for _key, _val in port_check_settings.items():
                if 'PORT_SET' in _key:
                    with contextlib.suppress(ValueError, TypeError):
                        reserved_ports.add(int(_val))

        tracked_app_id = instance_prefix + separator + PasswordGenerator.generate_random_string(5)
        if separator == "-" and app_directory is not None:
            compose = prepare_service_package(app_directory, app_install, tracked_app_id)
            if compose is None:
                raise CustomException(409, "Install Not Available", "The declared service package could not be resolved.")
            reserved_ports = declared_port_claims(compose)
        tracking_id = start_app_installation(tracked_app_id, app_install.app_name, reserved_ports=reserved_ports)
        return tracked_app_id, tracking_id

    def get_apps(
        self,
        endpointId: int | None = None,
        locale: str = "en",
        *,
        reconcile_stale: bool = True,
        readonly_install_state: bool = False,
        include_volumes: bool = True,
    ):
        """
        Get apps

        Args:
            endpointId (int, optional): The endpoint id. Defaults to None.
            locale (str, optional): Locale used to resolve app media. Defaults to "en".
        """
        # Get the portainer manager
        portainerManager = PortainerManager()

        # Check the endpointId is exists.
        if endpointId:
            check_endpointId(endpointId, portainerManager)
        else:
            endpointId = portainerManager.get_local_endpoint_id()

        try:
            # Set the apps info for response
            apps_info = []
            logo_map = self._get_available_app_logo_map(locale)
            now = datetime.now(timezone.utc)
            # Capture active install tasks before reading Portainer. If an install finishes
            # during this request, the stack may still look incomplete while the task has
            # already been removed; using the earlier snapshot keeps this response consistent.
            installing_entries = list_install_tasks_readonly((3,)) if readonly_install_state else appInstalling.items()
            # Get the stacks by endpointId from portainer
            stacks = portainerManager.get_stacks(endpointId)
            all_containers = portainerManager.get_containers(endpointId)
            proxy_hosts_by_app = self._group_proxy_hosts_by_app(self._get_proxy_hosts_safe())

            stack_names = {stack.get("Name") for stack in stacks if stack.get("Name") is not None}

            containers_by_project: dict[str, list[dict]] = {}
            for container in all_containers:
                container_labels = container.get("Labels") or {}
                container_project = container_labels.get("com.docker.compose.project")
                if isinstance(container_project, str) and container_project:
                    containers_by_project.setdefault(container_project, []).append(container)

            for stack in stacks:
                stack_name = stack.get("Name", None)
                if stack_name is not None:
                    stack_status = stack.get("Status", 0)
                    gitConfig = stack.get("GitConfig", {}) or {}
                    creationDate = stack.get("CreationDate", "")
                    snapshot = load_installed_app_snapshot(stack_name, repository_factory=GiteaManager) if gitConfig else None
                    template = self._read_installed_template(stack_name, snapshot) if gitConfig else {}
                    has_service_access = service_access_capability(template) is True
                    domain_names = self._enrich_proxy_hosts(proxy_hosts_by_app.get(stack_name, []))
                    proxy_enabled = len(domain_names) > 0
                    app_name = None
                    app_dist = None
                    app_version = None
                    app_env_format: dict[str, str] = {}
                    stack_containers = containers_by_project.get(stack_name, [])
                    stack_status, stack_error = self._resolve_stack_runtime_state(stack_status, stack_containers)
                    display_error = self._resolve_display_error(
                        stack_name, stack_error, readonly_install_state=readonly_install_state
                    )
                    stack_volumes = (
                        portainerManager.get_volumes_by_stack_name(stack_name, endpointId, False) if include_volumes else []
                    )

                    if stack_status == 1 and stack_containers:
                        main_container_id = None
                        for container in stack_containers:
                            if f"/{stack_name}" in container.get("Names", []):
                                main_container_id = container.get("Id", "")
                                break

                        if main_container_id:
                            main_container_info = portainerManager.get_container_by_id(endpointId, main_container_id)
                            app_env = main_container_info.get("Config", {}).get("Env", [])
                            app_env_format, app_name, app_dist, app_version, w9_url, w9_url_replace = self._parse_app_env(
                                app_env
                            )
                            domain_names = self._enrich_proxy_hosts(domain_names, w9_url_replace, w9_url)

                    if gitConfig and snapshot is not None:
                        app_env_format = self._merge_repo_env_fallback(app_env_format, snapshot, stack_name)

                    if gitConfig and (not app_name or not app_dist or not app_version):
                        identity = self._derive_app_identity(
                            stack_name,
                            template=template,
                            container_env=app_env_format if stack_status == 1 else None,
                            snapshot=snapshot,
                        )
                        app_name = app_name or identity["app_name"]
                        app_dist = app_dist or identity["dist"]
                        app_version = app_version or identity["version"]

                    is_php_app, is_monitor_app = self._get_capability_flags(app_name)

                    # Compose apps are deployed via the compose editor (have
                    # GitConfig) but lack the W9_APP_NAME env var that store
                    # apps set.  They should use the default logo and hide
                    # app-name/version in the UI.
                    is_compose = bool(gitConfig) and not bool(app_name)

                    app_info = AppResponse(
                        app_id=stack_name,
                        endpointId=endpointId,
                        has_service_access=has_service_access,
                        app_name=app_name,
                        logo_url=self._resolve_available_app_logo_url(logo_map, app_name, stack_name) if app_name else None,
                        app_dist=app_dist,
                        app_version=app_version,
                        app_official=bool(app_name),
                        is_compose_app=is_compose,
                        is_php_app=is_php_app,
                        is_monitor_app=is_monitor_app,
                        proxy_enabled=proxy_enabled,
                        domain_names=domain_names,
                        status=stack_status,
                        creationDate=creationDate,
                        gitConfig=gitConfig,
                        containers=stack_containers,
                        volumes=stack_volumes,
                        env=app_env_format,
                        error=display_error,
                    )
                    apps_info.append(app_info)

            # Add container projects not managed by Portainer as external apps
            for project_name, project_containers in containers_by_project.items():
                if project_name in stack_names:
                    continue  # already handled above
                if project_name == "websoft9":
                    continue  # hide platform stack
                apps_info.append(
                    AppResponse(
                        app_id=project_name,
                        endpointId=endpointId,
                        app_official=False,
                        containers=project_containers,
                    )
                )

            # Get the installing apps. Auto-clean stale tasks that no longer have
            # a Portainer stack. A leftover repo can remain after failed or manually
            # deleted installs, so treating repo existence as proof of progress keeps
            # those tasks stuck in "Installing" forever.
            for app_uuid, app in installing_entries:
                install_app_id = app.get("app_id", None)
                stack_exists = bool(install_app_id) and install_app_id in stack_names
                if install_app_id:
                    with contextlib.suppress(Exception):
                        GiteaManager().check_repo_exists(install_app_id)

                if reconcile_stale and self._is_stale_install_task(app, now) and not stack_exists:
                    self._mark_stale_install_as_error(app_uuid, app)
                    continue

                app_response = AppResponse(
                    app_id=cast(str, install_app_id),
                    tracking_id=app.get("tracking_id", app_uuid),
                    status=cast(int, app.get("status", None)),
                    app_name=app.get("app_name", None),
                    logo_url=self._resolve_available_app_logo_url(logo_map, app.get("app_name"), install_app_id),
                    app_official=cast(bool, app.get("app_official", None)),
                    is_compose_app=not bool(app.get("app_name")),
                    error=app.get("error", None),
                    logs=app.get("logs", None),
                    phase=app.get("phase"),
                    cancel_requested=bool(app.get("cancel_requested")),
                )
                if any(app_info.app_id == app_response.app_id for app_info in apps_info):
                    # 从apps_info中删除app_id对应的AppResponse
                    apps_info = [app_info for app_info in apps_info if app_info.app_id != app_response.app_id]
                apps_info.append(app_response)

            # Get failed and cancelled install entries. Both retain partial resources until removed.
            existing_apps_by_id = {info.app_id: info for info in apps_info}
            terminal_entries = (
                (list_install_tasks_readonly((4,)), list_install_tasks_readonly((6,)))
                if readonly_install_state
                else (appInstallingError.items(), appInstallingCancelled.items())
            )
            for entries in terminal_entries:
                for app_uuid, app in list(entries):
                    err_app_id = app.get("app_id")
                    if not isinstance(err_app_id, str):
                        continue
                    existing_app = existing_apps_by_id.get(err_app_id)
                    if existing_app is not None and existing_app.status == 3:
                        continue
                    app_response = AppResponse(
                        app_id=err_app_id,
                        tracking_id=app.get("tracking_id", app_uuid),
                        status=cast(int, app.get("status", None)),
                        app_name=app.get("app_name", None),
                        logo_url=self._resolve_available_app_logo_url(logo_map, app.get("app_name"), err_app_id),
                        app_official=cast(bool, app.get("app_official", None)),
                        error=app.get("error", None),
                        logs=app.get("logs", None),
                        phase=app.get("phase"),
                        cancel_requested=bool(app.get("cancel_requested")),
                    )
                    apps_info = [info for info in apps_info if info.app_id != err_app_id]
                    apps_info.append(app_response)

            return apps_info
        except CustomException:
            raise
        except Exception as e:
            logger.error(f"Get apps error:{e}")
            raise CustomException() from e

    def get_app_by_id(
        self,
        app_id: str,
        endpointId: int | None = None,
        locale: str = "en",
        *,
        reconcile_stale: bool = True,
        readonly_install_state: bool = False,
        strict_exists: bool = False,
        include_volumes: bool = True,
        snapshot: InstalledAppSnapshot | None = None,
        proxy_hosts: list[dict] | None = None,
    ):
        """
        Get app by app_id

        Args:
            app_id (str): The app id.
            endpointId (int, optional): The endpoint id. Defaults to None.
            snapshot: Optional request-scoped repository snapshot to avoid
                re-reading the installed repository files.
            proxy_hosts: Optional proxy host list already fetched by the caller.
        """

        def app_domain_names() -> list[dict]:
            if proxy_hosts is not None:
                target = self._service_proxy_target(app_id)
                return [host for host in proxy_hosts if host.get("forward_host") == target]
            return self._get_proxy_host_by_app_safe(app_id)

        try:
            portainerManager = PortainerManager()
            logo_map = self._get_available_app_logo_map(locale)

            # Check the endpointId is exists.
            if endpointId:
                check_endpointId(endpointId, portainerManager)
            else:
                endpointId = portainerManager.get_local_endpoint_id()

            # Get stack_info by app_id from portainer
            stack_info = portainerManager.get_stack_by_name(app_id, endpointId)
            if stack_info is None:
                fallback_app = next(
                    (
                        app
                        for app in self.get_apps(
                            endpointId,
                            locale,
                            reconcile_stale=reconcile_stale,
                            readonly_install_state=readonly_install_state,
                        )
                        if app.app_id == app_id
                    ),
                    None,
                )
                if fallback_app is not None:
                    return fallback_app
                if strict_exists:
                    raise CustomException(
                        status_code=404,
                        message="App Not Found",
                        details=f"{app_id} Not Found",
                    )
                domain_names = app_domain_names()
                proxy_enabled = len(domain_names) > 0
                app_name = None
                is_php_app, is_monitor_app = self._get_capability_flags(app_name)
                return AppResponse(
                    app_id=app_id,
                    endpointId=endpointId,
                    app_name=app_name,
                    logo_url=self._resolve_available_app_logo_url(logo_map, app_name, app_id),
                    app_dist=None,
                    app_version=None,
                    app_official=False,
                    is_php_app=is_php_app,
                    is_monitor_app=is_monitor_app,
                    proxy_enabled=proxy_enabled,
                    domain_names=self._enrich_proxy_hosts(domain_names),
                    status=2,
                    creationDate=None,
                    gitConfig={},
                    containers=[],
                    volumes=[],
                    env={},
                )
            # Get the stack_id
            stack_id = stack_info.get("Id", None)
            # Check the stack_id is exists
            if stack_id is None:
                raise CustomException(status_code=400, message="Invalid Request", details=f"{app_id} Not Found")
            # Get the stack_status
            stack_status = stack_info.get("Status", 0)
            # Get the gitConfig
            gitConfig = stack_info.get("GitConfig", {}) or {}
            # Get the creationDate
            creationDate = stack_info.get("CreationDate", "")
            # Get the domain_names by app_id from nginx proxy manager
            domain_names = app_domain_names()
            # Set the proxy_enabled
            proxy_enabled = False if not domain_names else True
            # Get the volumes by app_id from portainer
            app_volumes = portainerManager.get_volumes_by_stack_name(app_id, endpointId, False) if include_volumes else []
            app_containers = portainerManager.get_containers_by_stack_name(app_id, endpointId) if stack_status == 1 else []
            stack_status, stack_error = self._resolve_stack_runtime_state(stack_status, app_containers)
            display_error = self._resolve_display_error(app_id, stack_error, readonly_install_state=readonly_install_state)
            active_snapshot = (
                snapshot
                if snapshot is not None
                else load_installed_app_snapshot(app_id, prefetch=False, repository_factory=GiteaManager)
            )
            template = self._read_installed_template(app_id, active_snapshot)

            # if stack is empty(status=2-inactive),can not get it
            if stack_status == 1:
                # Get the main container
                main_container_id = None
                app_env: list[str] = []
                app_env_format: dict[str, str] = {}  # format app_env to dict
                for container in app_containers:
                    if f"/{app_id}" in container.get("Names", []):
                        main_container_id = container.get("Id", "")
                        break
                if main_container_id:
                    # Get the main container info by main_container_id from portainer
                    main_container_info = portainerManager.get_container_by_id(endpointId, main_container_id)
                    # Get the env from main_container_info
                    app_env = main_container_info.get("Config", {}).get("Env", [])

                app_env_format, app_name, app_dist, app_version, w9_url, w9_url_replace = self._parse_app_env(app_env)
                if gitConfig and active_snapshot is not None:
                    app_env_format = self._merge_repo_env_fallback(app_env_format, active_snapshot, app_id)
                domain_names = self._enrich_proxy_hosts(domain_names, w9_url_replace, w9_url)
                if not app_name or not app_dist or not app_version:
                    identity = self._derive_app_identity(
                        app_id,
                        template=template,
                        container_env=app_env_format,
                        snapshot=active_snapshot,
                    )
                    app_name = app_name or identity["app_name"]
                    app_dist = app_dist or identity["dist"]
                    app_version = app_version or identity["version"]

                is_php_app, is_monitor_app = self._get_capability_flags(app_name)

                is_compose = bool(gitConfig) and not bool(app_name)

                # Set the appResponse
                appResponse = AppResponse(
                    app_id=app_id,
                    endpointId=endpointId,
                    has_service_access=service_access_capability(template) is True,
                    has_access=service_access_capability(template),
                    has_databases=self._app_is_database(template),
                    app_name=app_name,
                    logo_url=self._resolve_available_app_logo_url(logo_map, app_name, app_id),
                    app_dist=app_dist,
                    app_version=app_version,
                    app_official=bool(app_name),
                    is_compose_app=is_compose,
                    is_php_app=is_php_app,
                    is_monitor_app=is_monitor_app,
                    proxy_enabled=proxy_enabled,
                    domain_names=domain_names,
                    status=stack_status,
                    creationDate=creationDate,
                    gitConfig=gitConfig,
                    containers=app_containers,
                    volumes=app_volumes,
                    env=app_env_format,
                    error=display_error,
                )
                return appResponse
            else:
                app_name = None
                inactive_env = self._read_safe_app_env_from_gitea(app_id, active_snapshot)
                full_env = read_installed_env(app_id, active_snapshot)
                identity = self._derive_app_identity(
                    app_id,
                    template=template,
                    container_env=full_env,
                    snapshot=active_snapshot,
                )
                app_name = identity["app_name"]
                inactive_app_dist = identity["dist"] or ""
                inactive_app_version = identity["version"] or ""
                is_php_app, is_monitor_app = self._get_capability_flags(app_name)
                is_compose = bool(gitConfig) and not bool(app_name)
                appResponse = AppResponse(
                    app_id=app_id,
                    endpointId=endpointId,
                    has_service_access=service_access_capability(template) is True,
                    has_access=service_access_capability(template),
                    has_databases=self._app_is_database(template),
                    app_name=app_name,
                    logo_url=self._resolve_available_app_logo_url(logo_map, app_name, app_id),
                    app_dist=inactive_app_dist,
                    app_version=inactive_app_version,
                    app_official=bool(app_name),
                    is_compose_app=is_compose,
                    is_php_app=is_php_app,
                    is_monitor_app=is_monitor_app,
                    proxy_enabled=proxy_enabled,
                    domain_names=domain_names,
                    status=stack_status,
                    creationDate=creationDate,
                    gitConfig=gitConfig,
                    containers=app_containers,
                    volumes=app_volumes,
                    env=inactive_env,
                    error=display_error,
                )
                return appResponse
        except CustomException:
            raise
        except Exception as e:
            logger.error(f"Get app by app_id:{app_id} error:{e}")
            raise CustomException() from e

    def get_external_databases(
        self, endpointId: int | None = None, locale: str = "en", *, readonly: bool = False
    ) -> list[dict[str, str]]:
        """
        Collect external database information from all installed apps.

        Returns a list of external database records across apps where
        W9_DATABASE_MODE is 'external'.
        """
        try:
            apps = (
                self.get_apps(endpointId, locale, reconcile_stale=False, readonly_install_state=True, include_volumes=False)
                if readonly
                else self.get_apps(endpointId, locale, include_volumes=False)
            )
        except Exception as exc:
            if readonly:
                raise
            logger.warning(f"Failed to list apps for external databases: {exc}")
            return []

        # Group by database identity to merge apps sharing the same external database
        groups: dict[tuple[str, str, str, str, str], list[dict]] = {}

        # Instances without the mode in their container environment fall back to the repository
        # ``.env``. Read those in parallel: one repository round trip per app adds up quickly.
        fallback_envs: dict[str, dict[str, str]] = {}
        candidates = [app for app in apps if not (app.env or {}).get("W9_DATABASE_MODE") and app.gitConfig]
        if candidates:
            from concurrent.futures import ThreadPoolExecutor

            with ThreadPoolExecutor(max_workers=min(8, len(candidates))) as pool:
                for app, env in zip(
                    candidates, pool.map(lambda item: self._read_safe_app_env_from_gitea(item.app_id), candidates), strict=True
                ):
                    fallback_envs[app.app_id] = env or {}

        for app in apps:
            env = app.env or {}
            # Fallback for Inactive apps: read env from Gitea .env
            if not env.get("W9_DATABASE_MODE") and app.gitConfig:
                env = fallback_envs.get(app.app_id) or self._read_safe_app_env_from_gitea(app.app_id)
            if env.get("W9_DATABASE_MODE") != "external" and not (
                app.has_service_access and app.app_name == "wordpress" and self._is_native_wordpress_external(app.app_id)
            ):
                continue

            connection = self._external_connection(env, self._declared_datasource(app.app_id))
            db_expose = (env.get("W9_DB_EXPOSE") or "").strip()
            db_type = db_expose.split(",")[0].strip() if db_expose else "mysql"
            db_host = connection["host"]
            db_port = connection["port"]
            db_name = connection["name"]
            db_user = connection["user"]
            db_password = connection["password"]

            address = f"{db_host}:{db_port}" if db_host and db_port else db_host or "-"
            group_key = (db_type, address, db_name, db_user, db_password)
            groups.setdefault(group_key, []).append(
                {
                    "app_id": app.app_id,
                    "app_name": app.app_name or app.app_id,
                    "status": app.status,
                }
            )

        databases: list[dict] = []
        for (db_type, address, db_name, db_user, db_password), app_refs in groups.items():
            databases.append(
                {
                    "type": db_type,
                    "address": address,
                    "database_name": db_name or "-",
                    "username": db_user or "-",
                    "password": db_password or "-",
                    "apps": app_refs,
                }
            )

        return databases

    @staticmethod
    def _is_native_wordpress_external(app_id: str) -> bool:
        from src.services.app_database_manager import AppDatabaseManager

        services = AppDatabaseManager()._compose_services(app_id)
        return "wordpress" in services and "mysql" not in services

    def install_app(
        self,
        appInstall: appInstall,
        endpointId: int | None = None,
        tracked_app_id: str | None = None,
        tracking_id: str | None = None,
        library_path: str | None = None,
    ):
        if not library_path and tracking_id is None:
            require_appstore_assets()
        app_id = tracked_app_id or appInstall.app_id
        app_uuid = tracking_id or start_app_installation(app_id, appInstall.app_name)
        try:
            return self._install_app(appInstall, endpointId, app_id, app_uuid, library_path)
        except Exception as exc:
            if app_uuid in appInstalling:
                detail = getattr(exc, "details", None) or str(exc) or type(exc).__name__
                modify_app_information(app_uuid, detail)
            raise

    def _install_app(
        self,
        appInstall: appInstall,
        endpointId: int | None = None,
        tracked_app_id: str | None = None,
        tracking_id: str | None = None,
        library_path: str | None = None,
    ):
        with tempfile.TemporaryDirectory(prefix="w9-install-") as workspace:
            return self._deploy_app(appInstall, endpointId, tracked_app_id, tracking_id, library_path, workspace)

    def _deploy_app(
        self,
        appInstall: appInstall,
        endpointId: int | None,
        tracked_app_id: str | None,
        tracking_id: str | None,
        library_path: str | None,
        app_tmp_dir_path: str,
    ):
        """
        Install app

        Args:
            appInstall (appInstall): The app install info.
            endpointId (int, optional): The endpoint id. Defaults to None.
        """
        if not library_path:
            require_appstore_assets()
        # Get the portainer and gitea manager
        portainerManager = PortainerManager()
        giteaManager = GiteaManager()

        # Get the info from appInstall
        app_name = appInstall.app_name
        app_version = appInstall.edition.version
        app_id = tracked_app_id or appInstall.app_id
        proxy_enabled = appInstall.proxy_enabled
        domain_names = appInstall.domain_names
        settings = appInstall.settings
        profile = appInstall.profile
        external_database_selections = getattr(appInstall, "external_databases", None) or {}

        # Check the endpointId is exists.
        if endpointId is None:
            # Get the local endpointId
            endpointId = portainerManager.get_local_endpoint_id()

        # add app to appInstalling when the request did not pre-register tracking
        app_uuid = tracking_id or start_app_installation(app_id, app_name)
        add_installing_logs(app_uuid, "Initializing installation", f"Creating repository {app_id}")

        # Install app - Step 1 : create repo in gitea
        try:
            repo_url = giteaManager.create_repo(app_id)
        except CustomException as e:
            # modify app status: error
            modify_app_information(app_uuid, e.details)
            remove_installation_logs(app_uuid)
            raise
        except Exception as e:
            # modify app status: error
            modify_app_information(app_uuid, str(e) or "Create repo error")
            remove_installation_logs(app_uuid)
            logger.error(f"Create repo error:{e}")
            raise CustomException() from e

        # Install app - Step 2 : initialize local git repo and push to gitea
        try:
            add_installing_logs(
                app_uuid,
                "Initializing installation",
                f"Preparing {app_name} ({app_version}) template and environment configuration",
            )
            # The source directory.
            library_path = library_path or ConfigManager("system.ini").get_value("docker_library", "path")
            local_path = f"{library_path}/{app_name}"
            uses_external_database = is_external_database_profile(local_path, profile)
            external_database_type = get_external_database_type(local_path) if uses_external_database else None
            if uses_external_database and not external_database_type:
                raise CustomException(400, "Invalid Request", "The external database type could not be resolved")

            declared_runtime: dict[str, Any] = {}
            service_compose = prepare_service_package(local_path, appInstall, app_id, runtime=declared_runtime)
            os.chmod(app_tmp_dir_path, 0o700)
            if service_compose is not None:
                copy_service_template(
                    declared_runtime["template_path"], declared_runtime["variables"], app_version, Path(app_tmp_dir_path)
                )
                occupied = {
                    name.lstrip("/")
                    for container in portainerManager.get_containers(endpointId) or []
                    for name in container.get("Names", [])
                }
                services = service_compose["services"]
                names = {service["container_name"] for service in services.values()}
                if occupied.intersection(names):
                    raise CustomException(409, "Install Not Available", "A service container name is already in use")
                compose_path = Path(app_tmp_dir_path, "docker-compose.yml")
                compose_path.chmod(0o600)
                compose_path.write_text(format_service_compose(service_compose), encoding="utf-8")
            else:
                shutil.copytree(local_path, app_tmp_dir_path, dirs_exist_ok=True)
                materialize_profile_template(app_tmp_dir_path, profile)

            # Modify the env file
            env_file_path = f"{app_tmp_dir_path}/.env"
            envHelper = EnvHelper(env_file_path)

            if service_compose is None:
                envHelper.set_value("W9_ID", app_id)
                envHelper.set_value("W9_APP_NAME", app_name)
                envHelper.set_value("W9_DIST", "community")
                envHelper.set_value("W9_VERSION", app_version)

            # Connection keys the template itself declares stay in ``.env``. The
            # install form keys of a declaration-only template are inputs only.
            template_connection_keys = {
                key for key in EXTERNAL_DATABASE_CONNECTION_SETTING_KEYS if key in (envHelper.get_all_values() or {})
            }

            if service_compose is None:
                initialize_install_secrets(app_tmp_dir_path, app_id, app_name, settings)
            interpolation_keys = set(declared_runtime.get("environment_interpolation") or ())
            for key, value in declared_runtime.get("environment", {}).items():
                envHelper.set_value(key, value, compose_interpolation=key in interpolation_keys)
            if declared_runtime.get("environment"):
                os.chmod(env_file_path, 0o600)

            # Set the settings to env file
            if settings and service_compose is None:
                for key, value in settings.items():
                    envHelper.set_value(key, value)

            if service_compose is not None and external_database_selections:
                for service, selection in external_database_selections.items():
                    add_installing_logs(
                        app_uuid,
                        "Initializing installation",
                        f"Validating external {selection.driver} database connection for {service}",
                    )
                    validate_external_database_connection(
                        selection.driver,
                        selection.host,
                        selection.port,
                        selection.database,
                        selection.user,
                        selection.password,
                    )

            if uses_external_database:
                if not external_database_type:
                    raise CustomException(400, "Invalid Request", "The external database type could not be resolved")
                add_installing_logs(
                    app_uuid, "Initializing installation", f"Validating external {external_database_type} database connection"
                )
                # The form owns the values, so they are read from it instead of
                # from the file that is still being assembled.
                connection_values = external_database_datasource_values(settings)
                connection = validate_external_database_connection(
                    external_database_type,
                    connection_values["host"],
                    connection_values["port"],
                    connection_values["name"] or None,
                    connection_values["user"],
                    connection_values["password"],
                )
                envHelper.set_value("W9_DB_EXPOSE", connection.database_type)
                # Compatibility marker: the database panel, the external database
                # list and the detail view still rely on it, and instances
                # installed through the retired profile template carry the value.
                envHelper.set_value("W9_DATABASE_MODE", "external")
                # The declaration owns where the connection goes: applications
                # that provide ``datasource`` get their native variables written
                # here, which is what the runtime actually reads.
                if service_compose is None:
                    for key, value in external_database_mapping(app_tmp_dir_path, settings).items():
                        envHelper.set_value(key, value)
                # Declarations replaced the profile template, so the platform's
                # form keys no longer belong in the instance configuration.
                remove_env_keys(
                    env_file_path,
                    [key for key in EXTERNAL_DATABASE_CONNECTION_SETTING_KEYS if key not in template_connection_keys],
                )

            # Verify the app is web app
            is_web_app = envHelper.get_value("W9_URL")
            # url_with_port = envHelper.get_value("W9_URL_WITH_PORT")
            w9_url_with_replace = envHelper.get_value("W9_URL_REPLACE")

            if service_compose is None and is_web_app is not None:
                if not domain_names:
                    # A web application without domain names used to fail later with an obscure
                    # IndexError; report it as a request problem instead.
                    raise CustomException(400, "Invalid Request", "domain_names is required for web applications")
                if w9_url_with_replace is None:
                    envHelper.set_value("W9_URL", domain_names[0])
                else:
                    try:
                        ipaddress.ip_address(domain_names[0])
                        # envHelper.set_value("W9_URL", domain_names[0] + ":" + envHelper.get_value("W9_HTTP_PORT_SET"))
                        envHelper.set_value(
                            "W9_URL",
                            domain_names[0]
                            + ":"
                            + (envHelper.get_value("W9_HTTP_PORT_SET") or envHelper.get_value("W9_HTTPS_PORT_SET")),
                        )
                    except ValueError:
                        envHelper.set_value("W9_URL", domain_names[0])

            # if is_web_app is not None and url_with_port is not None:
            #     try:
            #         ipaddress.ip_address(domain_names[0])
            #         envHelper.set_value("W9_URL", domain_names[0] + ":" + envHelper.get_value("W9_HTTP_PORT_SET"))
            #     except ValueError:
            #         envHelper.set_value("W9_URL", domain_names[0])

            # Commit and push to remote repo
            add_installing_logs(app_uuid, "Initializing installation", f"Pushing configuration to repository {app_id}")
            self._init_local_repo_and_push_to_remote(app_tmp_dir_path, repo_url)
            add_installing_logs(app_uuid, "Initializing installation", "Application preparation completed")
        except CustomException as e:
            modify_app_information(app_uuid, e.details)
            # Rollback: remove repo in gitea
            giteaManager.remove_repo(app_id)
            remove_installation_logs(app_uuid)
            raise
        except Exception as e:
            modify_app_information(app_uuid, str(e) or "Initialize repo error")
            # Rollback: remove repo in gitea
            giteaManager.remove_repo(app_id)
            remove_installation_logs(app_uuid)
            logger.error(f"Initialize repo error:{e}")
            raise CustomException() from e

        # Install app - Step 3 : pull docker image
        try:
            add_installing_logs(app_uuid, "Pulling docker image", "")
            set_install_phase(app_uuid, "pulling")
            registry_credentials = getattr(appInstall, "registry_auth", None)
            registry_auth = registry_credentials.model_dump() if registry_credentials is not None else None
            if registry_auth and declared_runtime.get("image_auth_registry"):
                registry_auth["serveraddress"] = declared_runtime["image_auth_registry"]
            if registry_auth:
                self.pull_images_from_yml(app_tmp_dir_path, app_uuid, registry_auth=registry_auth)
            else:
                self.pull_images_from_yml(app_tmp_dir_path, app_uuid)
            if not begin_install_deploy(app_uuid):
                add_installing_logs(app_uuid, "Installation cancelled", "Image pull cancellation completed")
                mark_install_cancelled(app_uuid)
                return
        except InstallCancelled:
            add_installing_logs(app_uuid, "Installation cancelled", "Image pull cancellation completed")
            mark_install_cancelled(app_uuid)
            return
        except Exception as e:
            # Keep the reason each source gave instead of a fixed sentence: the app error field is
            # the only place the operator can read why the installation stopped here.
            detail = pull_error_detail(e)
            modify_app_information(app_uuid, detail)
            giteaManager.remove_repo(app_id)
            remove_installation_logs(app_uuid)
            logger.error(f"Pull docker image error: {detail}")
            raise CustomException(500, "Image Pull Error", detail) from e

        stack_id = None

        # Install app - Step 4 : create stack in portainer
        try:
            add_installing_logs(app_uuid, "Starting the services", f"Verifying repository files for {app_id}")
            # Get gitea user_name and user_pwd
            credentials = IntegrationCredentialProvider().get_gitea_credentials()
            user_name = credentials.username
            user_pwd = credentials.password

            required_repo_files = self._collect_repository_required_files(app_tmp_dir_path)
            giteaManager.wait_for_repo_files(app_id, repo_url, user_name, user_pwd, required_repo_files)

            # Create stack in portainer
            add_installing_logs(app_uuid, "Starting the services", f"Deploying Docker Compose stack {app_id}")
            stack_info = portainerManager.create_stack_from_repository(app_id, endpointId, repo_url, user_name, user_pwd)

            # Get the stack_id
            stack_id = stack_info.get("Id")
            add_installing_logs(app_uuid, "Starting the services", "Waiting for application containers to start")
            stack_containers = portainerManager.wait_for_stack_containers(app_id, endpointId)
            if not stack_containers:
                raise CustomException(
                    status_code=400,
                    message="Invalid Request",
                    details=self._missing_stack_containers_error,
                )
            for container in stack_containers:
                container_names = container.get("Names") if isinstance(container, dict) else None
                container_name = (
                    str(container_names[0]).lstrip("/") if isinstance(container_names, list) and container_names else app_id
                )
                container_state = str(container.get("State") or "running") if isinstance(container, dict) else "running"
                add_installing_logs(app_uuid, "Starting the services", f"Container {container_name} is {container_state}")
        except CustomException as e:
            modify_app_information(app_uuid, e.details)
            # Rollback: remove repo in gitea
            giteaManager.remove_repo(app_id)
            # Remove stack and volumes when a stack record was already created.
            if stack_id is not None:
                try:
                    portainerManager.remove_stack_and_volumes(stack_id, endpointId)
                except Exception:
                    portainerManager.remove_vloumes(app_id, endpointId)
            else:
                # create_stack_from_repository raised before returning stack_info,
                # but Portainer may have created a stack record before the compose
                # up failure.  Look it up by name so we can clean it up completely.
                try:
                    stack = portainerManager.get_stack_by_name(app_id, endpointId)
                    if stack and stack.get("Id"):
                        portainerManager.remove_stack_and_volumes(stack["Id"], endpointId)
                    else:
                        portainerManager.remove_vloumes(app_id, endpointId)
                except Exception:
                    portainerManager.remove_vloumes(app_id, endpointId)
            remove_installation_logs(app_uuid)
            raise
        except Exception as e:
            modify_app_information(app_uuid, str(e) or "Create stack error")
            # Rollback: remove repo in gitea
            giteaManager.remove_repo(app_id)
            # Remove stack and volumes when a stack record was already created.
            if stack_id is not None:
                try:
                    portainerManager.remove_stack_and_volumes(stack_id, endpointId)
                except Exception:
                    portainerManager.remove_vloumes(app_id, endpointId)
            else:
                try:
                    stack = portainerManager.get_stack_by_name(app_id, endpointId)
                    if stack and stack.get("Id"):
                        portainerManager.remove_stack_and_volumes(stack["Id"], endpointId)
                    else:
                        portainerManager.remove_vloumes(app_id, endpointId)
                except Exception:
                    portainerManager.remove_vloumes(app_id, endpointId)
            remove_installation_logs(app_uuid)
            logger.error(f"Create stack error:{e}")
            raise CustomException() from e

        # Install app - Step 5 : create proxy in nginx proxy manager
        created_proxy_ids = []
        try:
            # check the app is web app
            if declared_runtime:
                if declared_runtime["routes"]:
                    proxy_manager = ProxyManager()
                    advanced_config_path = os.path.join(app_tmp_dir_path, "src", "nginx-proxy.conf")
                    advanced_config = (
                        FileHelper.read_file(advanced_config_path) if os.path.exists(advanced_config_path) else ""
                    )
                    for _, route_domains, target, forward_port in declared_runtime["routes"]:
                        add_installing_logs(
                            app_uuid, "Configuring the domain", f"Configuring reverse proxy for {target}:{forward_port}"
                        )
                        forward_scheme = declared_runtime["route_schemes"][(target, forward_port)]
                        proxy = proxy_manager.create_proxy_by_app(
                            route_domains,
                            target,
                            forward_port,
                            advanced_config,
                            forward_scheme=forward_scheme,
                        )
                        if isinstance(proxy, dict) and proxy.get("id") is not None:
                            created_proxy_ids.append(proxy["id"])
                            primary_domain = (declared_runtime.get("route_primary_domains") or {}).get((target, forward_port))
                            if not primary_domain and route_domains:
                                primary_domain = route_domains[0]
                            if primary_domain:
                                proxy_manager.set_primary_domain(proxy["id"], primary_domain)
                        if (target, forward_port) in declared_runtime["tls_routes"]:
                            if not isinstance(proxy, dict) or proxy.get("id") is None:
                                raise CustomException(
                                    500, "Certificate Provisioning Failed", "Unable to identify the new proxy host."
                                )
                            proxy_manager.provision_https_for_proxy_host(proxy["id"], route_domains)
            elif service_compose is None and is_web_app is not None and proxy_enabled and domain_names:
                # Get the forward port form env file
                http_port = EnvHelper(env_file_path).get_value("W9_HTTP_PORT")
                https_port = EnvHelper(env_file_path).get_value("W9_HTTPS_PORT")

                # Bind both values before branching instead of leaving them unassigned when the app
                # publishes no port, so the failure below is reported instead of raising an
                # UnboundLocalError that surfaces as an opaque 500.
                forward_scheme = "https" if https_port and not http_port else "http"
                forward_port = http_port or https_port
                if not forward_port:
                    raise CustomException(
                        400,
                        "Invalid Request",
                        f"Cannot configure the domain for {app_id}: the app publishes neither W9_HTTP_PORT nor W9_HTTPS_PORT",
                    )

                domain_summary = ", ".join(domain_names)
                add_installing_logs(
                    app_uuid,
                    "Configuring the domain",
                    f"Configuring reverse proxy for {domain_summary} -> {app_id}:{forward_port} ({forward_scheme})",
                )
                default_scheme = "https" if https_port and not http_port else "http"
                proxy_manager = ProxyManager()
                # Get the nginx proxy config path
                nginx_proxy_path = f"{app_tmp_dir_path}/src/nginx-proxy.conf"
                if os.path.exists(nginx_proxy_path):
                    # Get the advanced config
                    advanced_config = FileHelper.read_file(nginx_proxy_path)
                    # Create proxy in nginx proxy manager
                    proxy_host = proxy_manager.create_proxy_by_app(
                        domain_names, app_id, forward_port, advanced_config, forward_scheme
                    )
                else:
                    # Create proxy in nginx proxy manager
                    proxy_host = proxy_manager.create_proxy_by_app(
                        domain_names, app_id, forward_port, forward_scheme=forward_scheme
                    )

                if default_scheme == "https" and isinstance(proxy_host, dict) and proxy_host.get("id"):
                    add_installing_logs(
                        app_uuid,
                        "Configuring the domain",
                        f"Provisioning SSL certificate for {domain_summary} (HTTPS required)",
                    )
                    proxy_host_id = proxy_host.get("id")
                    if proxy_host_id is None:
                        raise CustomException(404, "Not Found", "The proxy host has no id")
                    proxy_manager.provision_https_for_proxy_host(proxy_host_id, domain_names)
                    add_installing_logs(
                        app_uuid, "Configuring the domain", "SSL certificate configured and HTTPS redirect enabled"
                    )
                add_installing_logs(app_uuid, "Configuring the domain", f"Access configuration completed for {domain_summary}")
        except CustomException as e:
            for proxy_id in created_proxy_ids:
                try:
                    proxy_manager.remove_proxy_host_by_id(proxy_id)
                except Exception:
                    logger.warning(f"Could not roll back proxy host {proxy_id}")
            modify_app_information(app_uuid, e.details)
            # Rollback-1: remove repo in gitea
            giteaManager.remove_repo(app_id)
            # Rollback-2: remove stack in portainer
            portainerManager.remove_stack_and_volumes(stack_id, endpointId)
            remove_installation_logs(app_uuid)
            raise
        except Exception as e:
            for proxy_id in created_proxy_ids:
                try:
                    proxy_manager.remove_proxy_host_by_id(proxy_id)
                except Exception:
                    logger.warning(f"Could not roll back proxy host {proxy_id}")
            modify_app_information(app_uuid, str(e) or "Create proxy error")
            # Rollback-1: remove repo in gitea
            giteaManager.remove_repo(app_id)
            # Rollback-2: remove stack in portainer
            portainerManager.remove_stack_and_volumes(stack_id, endpointId)
            remove_installation_logs(app_uuid)
            logger.error(f"Create proxy error:{e}")
            raise CustomException() from e

        logger.access(f"Installed app: [{app_id}]")
        add_installing_logs(app_uuid, "Installation complete", "")
        remove_app_from_errors_by_app_id(app_id)
        # remove app from installing
        remove_app_installation(app_uuid)

        # 等待1秒
        time.sleep(1)

    async def redeploy_app(
        self, app_id: str, pull_image: bool, endpointId: int | None = None, queue: asyncio.Queue | None = None
    ):
        """
        Redeploy app

        Args:
            app_id (str): The app id.
            pull_image (bool): Whether to pull the image when redeploying the app.
            endpointId (int, optional): The endpoint id. Defaults to None.
        """

        async def send_log(message: str):
            if queue:
                await queue.put(message)

        await send_log("Initializing Redeployment")
        # Get the appInstallApps
        appInstallApps = AppManger().get_apps(endpointId)

        # Official apps that are active (1), inactive (2) or broken (4).
        # A broken stack is the main reason operators call redeploy, so it must
        # not be filtered out here — it used to make the lookup below empty and
        # the whole command fail with `list index out of range`.
        app_official = [app for app in appInstallApps if app.app_official and app.status in (1, 2, self._stack_error_status)]

        portainerManager = PortainerManager()

        # Check the endpointId is exists.
        if endpointId:
            check_endpointId(endpointId, portainerManager)
        else:
            endpointId = portainerManager.get_local_endpoint_id()

        # validate the app_id is exists in portainer
        await send_log("Verify Application Status")
        is_stack_exists = portainerManager.check_stack_exists(app_id, endpointId)
        if not is_stack_exists:
            raise CustomException(status_code=400, message="Invalid Request", details=f"{app_id} Not Found")
        # Get stack_id and current status
        stack_info = portainerManager.get_stack_by_name(app_id, endpointId)
        stack_id = stack_info.get("Id", None)
        stack_status = stack_info.get("Status", 0)

        if stack_id is None:
            raise CustomException(status_code=400, message="Invalid Request", details=f"{app_id} Not Found")

        # Inactive stacks (uninstalled but data retained) need up_stack rather
        # than the full git-redeploy flow.  Portainer's git/redeploy endpoint
        # is designed for updating already-active stacks and may silently
        # no-op on inactive ones, leaving the status stuck at Inactive.
        if stack_status == 2:
            await send_log("Restoring inactive stack")
            try:
                await AsyncWrapper.run_sync(portainerManager.up_stack, stack_id, endpointId, timeout=300)
            except CustomException as e:
                await send_log(f"Restore stack error: {e}")
                raise
            await send_log("Redeployment complete")
            logger.access(f"Restored inactive app: [{app_id}]")
            return

        else:
            credentials = IntegrationCredentialProvider().get_gitea_credentials()
            user_name = credentials.username
            user_pwd = credentials.password

            app_tmp_dir = f"/tmp/{app_id}"
            # if the app_tmp_dir exists, remove it
            if os.path.exists(app_tmp_dir):
                shutil.rmtree(app_tmp_dir)

            # instantiate a GitManager object
            gitManager = GitManager(app_tmp_dir)

            # 从app中获取 gitConfig属性的URL属性值
            remote_url = next(
                (
                    app.gitConfig.get("URL")
                    for app in app_official
                    if app.app_id == app_id and isinstance(app.gitConfig, dict) and app.gitConfig.get("URL")
                ),
                None,
            )
            if not remote_url:
                raise CustomException(400, "Invalid Request", f"No Git configuration found for app: {app_id}")

            # Initialize a local git repository from a directory
            gitManager.clone_remote_repo_to_local(remote_url, user_name, user_pwd)

            env_file_path = os.path.join(app_tmp_dir, '.env')
            env_helper = EnvHelper(env_file_path)
            # yml_files = [os.path.join(app_tmp_dir, f) for f in os.listdir(app_tmp_dir) if f.endswith('.yml')]
            yml_files = [os.path.join(app_tmp_dir, f) for f in os.listdir(app_tmp_dir) if f == 'docker-compose.yml']

            if not yml_files:
                # Previously `CustomException("...")`, which stored the text as the status code and
                # left both message and details at the default "Internal Server Error".
                raise CustomException(404, "Not Found", "docker-compose.yml not found in the application directory")

            # Initialize Docker client with host's Docker socket
            docker_client = aiodocker.Docker()

            async def docker_pull_image(image):
                async def report(line):
                    await send_log(line)

                # Direct and the operator's accelerators, in one shared order; Portainer is then
                # asked to recreate the stack without pulling again. Only progress reaches the log:
                # the reason a pull failed is reported once, as the error the operator reads.
                try:
                    served = await pull_with_fallback_async(docker_client, image, log=report)
                except ImagePullError as exc:
                    raise CustomException(500, "Image Pull Error", pull_error_detail(exc)) from exc
                if served != image:
                    await send_log(f"Image pulled from {served}")

            tasks = []
            for yml_file in yml_files:
                with open(yml_file, 'r') as file:
                    compose_content = yaml.safe_load(file)
                    services = compose_content.get('services', {})
                    # for service in services.values():
                    for service_name, service in services.items():
                        if 'build' in service:
                            logger.access(f"Service '{service_name}' has build configuration, skipping image pull.")
                            continue
                        image = service.get('image')
                        if image:
                            # Replace environment variables in the image string
                            image = self._replace_env_variables(image, env_helper)
                            if pull_image:
                                tasks.append(docker_pull_image(image))  # 强制拉取镜像
                            try:
                                # Check if the image already exists
                                await docker_client.images.get(image)
                                continue
                            except aiodocker.exceptions.DockerError:
                                tasks.append(docker_pull_image(image))

            await asyncio.gather(*tasks)

            await docker_client.close()

            await send_log("Redeploying stack")
            # redeploy stack

            # portainerManager.redeploy_stack(stack_id,endpointId,pull_image,user_name,user_pwd)
            try:
                await AsyncWrapper.run_sync(
                    portainerManager.redeploy_stack,
                    stack_id,
                    endpointId,
                    False,  # 强制设置不拉取镜像，而是通过Websoft9的逻辑来拉取镜像
                    user_name,
                    user_pwd,
                    timeout=300,  # 给Portainer重建更宽的完成窗口，避免较慢环境下误判超时
                )
            except CustomException as e:
                await send_log(f"Redeploy stack error: {e}")
                raise

            try:
                installed_template = json.loads((Path(app_tmp_dir) / "variables.json").read_text(encoding="utf-8"))
            except FileNotFoundError:
                installed_template = {}
            except (OSError, ValueError):
                installed_template = None

            # Remove the tmp dir
            shutil.rmtree(app_tmp_dir)

            app_info = self.get_app_by_id(app_id, endpointId)
            forward_ports = [domain.get("forward_port") for domain in app_info.domain_names]

            proxy_ids = [domain.get("id") for domain in app_info.domain_names]

            if (
                forward_ports
                and not app_info.has_service_access
                and isinstance(installed_template, dict)
                and "services" not in installed_template
            ):
                http_port = app_info.env.get("W9_HTTP_PORT")
                https_port = app_info.env.get("W9_HTTPS_PORT")

                forward_port = http_port if http_port else https_port

                forward_ports_str = [str(port) for port in forward_ports]

                if forward_port and not all(port == forward_port for port in forward_ports_str):
                    for proxy_id in proxy_ids:
                        ProxyManager().update_proxy_port_by_app(proxy_id, forward_port)
                        logger.access(f"Updated proxy port: {forward_port} for app: {app_id}")

            await send_log("Redeployment complete")
            # 等待1秒
            time.sleep(5)
            # await send_log(None)
            logger.access(f"Redeployed app: [{app_id}]")

    def uninstall_app(self, app_id: str, purge_data: bool, endpointId: int | None = None):
        """
        Uninstall app

        Args:
            app_id (str): The app id.
            purge_data (bool): Whether to purge data when uninstalling the app.
            endpointId (int, optional): The endpoint id. Defaults to None.
        """
        portainerManager = PortainerManager()

        # Check the endpointId is exists.
        if endpointId:
            check_endpointId(endpointId, portainerManager)
        else:
            endpointId = portainerManager.get_local_endpoint_id()

        # validate the app_id is exists in portainer
        is_stack_exists = portainerManager.check_stack_exists(app_id, endpointId)
        if not is_stack_exists:
            raise CustomException(status_code=400, message="Invalid Request", details=f"{app_id} Not Found")
        # Get stack_id
        stack_id = portainerManager.get_stack_by_name(app_id, endpointId).get("Id", None)
        if stack_id is None:
            raise CustomException(status_code=400, message="Invalid Request", details=f"{app_id} Not Found")

        # get stack status,if stack is empty(status=2-inactive),can not uninstall it
        stack_status = portainerManager.get_stack_by_name(app_id, endpointId).get("Status")
        if stack_status == 2:
            raise CustomException(
                status_code=400,
                message="Invalid Request",
                details=f"{app_id} is inactive, can not uninstall it,you can remove it",
            )

        if purge_data:
            # Uninstall app - Step 1 : remove proxy in nginx proxy manager
            # Check the proxy is exists
            proxyManager = ProxyManager()
            # Check the proxy is exists
            target = self._service_proxy_target(app_id)
            proxys_host = proxyManager.get_proxy_host_by_app(target)
            # If the proxy is exists, remove it
            if proxys_host:
                # Remove proxy
                proxyManager.remove_proxy_host_by_app(target)

            # Uninstall app - Step 2 : remove repo in gitea
            # Check the repo is exists
            giteaManager = GiteaManager()
            is_repo_exists = giteaManager.check_repo_exists(app_id)
            if is_repo_exists:
                # Remove repo
                giteaManager.remove_repo(app_id)

            # Uninstall app - Step 3 : remove stack in portainer
            # Get stack_id by app_id from portainer
            stack_id = portainerManager.get_stack_by_name(app_id, endpointId).get("Id", None)
            if stack_id is None:
                raise CustomException(status_code=400, message="Invalid Request", details=f"{app_id} Not Found")
            # remove stack and volumes
            portainerManager.remove_stack_and_volumes(stack_id, endpointId)
            logger.access(f"Uninstalled app: [{app_id}] and removed all data")
        else:
            # down stack
            portainerManager.down_stack(stack_id, endpointId)
            logger.access(f"Uninstalled app: [{app_id}] and keep data")
        self._revoke_sftp_grants(app_id)

    @staticmethod
    def _revoke_sftp_grants(app_id: str) -> None:
        """Drop host ACL grants created for application file access."""
        try:
            from src.services.sftp_path_authorization import revoke_application_grants

            revoke_application_grants(app_id)
        except Exception as exc:
            logger.warning(f"Unable to revoke application SFTP grants for {app_id}: {exc}")

    def remove_app(self, app_id: str, endpointId: int | None = None):
        """
        Remove app

        Args:
            app_id (str): The app id.
            endpointId (int, optional): The endpoint id. Defaults to None.
        """
        portainerManager = PortainerManager()

        # Check the endpointId is exists.
        if endpointId:
            check_endpointId(endpointId, portainerManager)
        else:
            endpointId = portainerManager.get_local_endpoint_id()

        # validate the app_id is exists in portainer
        is_stack_exists = portainerManager.check_stack_exists(app_id, endpointId)
        if not is_stack_exists:
            raise CustomException(status_code=400, message="Invalid Request", details=f"{app_id} Not Found")
        # Get stack_id
        stack_id = portainerManager.get_stack_by_name(app_id, endpointId).get("Id", None)
        if stack_id is None:
            raise CustomException(status_code=400, message="Invalid Request", details=f"{app_id} Not Found")
        stack_info = portainerManager.get_stack_by_name(app_id, endpointId)
        stack_status = stack_info.get("Status")
        stack_containers = portainerManager.get_containers_by_stack_name(app_id, endpointId) if stack_info else []
        resolved_status, _ = self._resolve_stack_runtime_state(stack_status, stack_containers)
        if resolved_status == 1:
            raise CustomException(
                status_code=400, message="Invalid Request", details=f"{app_id} is not inactive, please uninstall it first"
            )
        # Check the proxy is exists
        proxyManager = ProxyManager()
        target = self._service_proxy_target(app_id)
        proxys_host = proxyManager.get_proxy_host_by_app(target)
        # If the proxy is exists, remove it
        if proxys_host:
            proxyManager.remove_proxy_host_by_app(target)

        # Check the repo is exists
        giteaManager = GiteaManager()
        is_repo_exists = giteaManager.check_repo_exists(app_id)
        if is_repo_exists:
            giteaManager.remove_repo(app_id)
        # remove stack and volumes
        portainerManager.remove_stack_and_volumes(stack_id, endpointId)
        forget_install_secrets(app_id)
        self._revoke_sftp_grants(app_id)

        logger.access(f"Removed app: [{app_id}]")

    def remove_error_app(self, app_id: str):
        """
        Remove error app

        Args:
            app_id (str): The error app id.
        """
        # validate the app_id is exists in appInstallingError
        try:
            tasks = [item for _, item in list_install_tasks_readonly((3, 4, 6), strict=True) if item.get("app_id") == app_id]
            if any(item.get("status") == 3 for item in tasks):
                raise CustomException(400, "Invalid Request", f"{app_id} has an active installation; cancel it first")
            is_app_in_appInstallingError = any(item.get("status") in (4, 6) for item in tasks)
            if not is_app_in_appInstallingError:
                raise CustomException(status_code=400, message="Invalid Request", details=f"Error App:{app_id}  Not Found")
            self._cleanup_error_app_resources(app_id)
            forget_install_secrets(app_id)
            self._revoke_sftp_grants(app_id)
            # remove app from appInstallingError
            remove_app_from_errors_by_app_id(app_id)
        except CustomException:
            raise
        except Exception as e:
            logger.error(f"Remove error app error:{e}")
            raise CustomException(500, "Cleanup incomplete; installation tracking retained", str(e)) from e

        logger.access(f"Removed error app: [{app_id}]")

    def _cleanup_error_app_resources(self, app_id: str) -> None:
        """Clean orphaned install resources without claiming ownership of a deployment."""
        portainer_manager = PortainerManager()
        endpoint_id = portainer_manager.get_local_endpoint_id()
        stack = portainer_manager.get_stack_by_name(app_id, endpoint_id)
        containers = portainer_manager.get_containers_by_stack_name(app_id, endpoint_id)
        # Tracking records contain no stack identity, so a same-name deployment
        # cannot safely be attributed to the failed installation.
        if stack or containers:
            raise CustomException(
                400,
                "Invalid Request",
                f"{app_id} still has a deployment; use app uninstall/app remove explicitly before cleaning its failed record",
            )
        target = self._service_proxy_target(app_id)
        gitea_manager = GiteaManager()
        if gitea_manager.check_repo_exists(app_id):
            gitea_manager.remove_repo(app_id)
            logger.access(f"Cleaned up Gitea repo for error app: [{app_id}]")
        proxy_manager = ProxyManager()
        proxy_hosts = proxy_manager.get_proxy_host_by_app(target)
        if proxy_hosts:
            proxy_manager.remove_proxy_host_by_app(target)
            logger.access(f"Cleaned up proxy hosts for error app: [{app_id}]")

    def start_app(self, app_id: str, endpointId: int | None = None):
        """
        Start app

        Args:
            app_id (str): The app id.
            endpointId (int, optional): The endpoint id. Defaults to None.
        """
        portainerManager = PortainerManager()

        # Check the endpointId is exists.
        if endpointId:
            check_endpointId(endpointId, portainerManager)
        else:
            endpointId = portainerManager.get_local_endpoint_id()

        # validate the app_id is exists in portainer
        is_stack_exists = portainerManager.check_stack_exists(app_id, endpointId)
        if not is_stack_exists:
            raise CustomException(status_code=400, message="Invalid Request", details=f"{app_id} Not Found")
        # Get stack_info by app_id from portainer
        stack_info = portainerManager.get_stack_by_name(app_id, endpointId)
        if stack_info is None:
            raise CustomException(status_code=400, message="Invalid Request", details=f"{app_id} Not Found")
        stack_id = stack_info.get("Id")
        if stack_id is None:
            raise CustomException(status_code=400, message="Invalid Request", details=f"{app_id} Not Found")
        # start containers one by one (keep Portainer stack Active)
        portainerManager.start_stack(app_id, endpointId)
        logger.access(f"Started app: [{app_id}]")

    def stop_app(self, app_id: str, endpointId: int | None = None):
        """
        Stop app

        Args:
            app_id (str): The app id.
            endpointId (int, optional): The endpoint id. Defaults to None.
        """
        portainerManager = PortainerManager()

        # Check the endpointId is exists.
        if endpointId:
            check_endpointId(endpointId, portainerManager)
        else:
            endpointId = portainerManager.get_local_endpoint_id()

        # validate the app_id is exists in portainer
        is_stack_exists = portainerManager.check_stack_exists(app_id, endpointId)
        if not is_stack_exists:
            raise CustomException(status_code=400, message="Invalid Request", details=f"{app_id} Not Found")
        # Get stack_info by app_id from portainer
        stack_info = portainerManager.get_stack_by_name(app_id, endpointId)
        if stack_info is None:
            raise CustomException(status_code=400, message="Invalid Request", details=f"{app_id} Not Found")
        # validate the stack is active
        stack_status = stack_info.get("Status", None)
        if stack_status == 2:
            raise CustomException(
                status_code=400,
                message="Invalid Request",
                details=f"{app_id} is inactive, can not stop it,you can redeploy it",
            )
        # stop containers one by one (keep Portainer stack Active)
        portainerManager.stop_stack(app_id, endpointId)
        logger.access(f"Stopped app: [{app_id}]")

    def restart_app(self, app_id: str, endpointId: int | None = None):
        """
        Restart app

        Args:
            app_id (str): The app id.
            endpointId (int, optional): The endpoint id. Defaults to None.
        """
        portainerManager = PortainerManager()

        # Check the endpointId is exists.
        if endpointId:
            check_endpointId(endpointId, portainerManager)
        else:
            endpointId = portainerManager.get_local_endpoint_id()

        # validate the app_id is exists in portainer
        is_stack_exists = portainerManager.check_stack_exists(app_id, endpointId)
        if not is_stack_exists:
            raise CustomException(status_code=400, message="Invalid Request", details=f"{app_id} Not Found")
        # Get stack_info by app_id from portainer
        stack_info = portainerManager.get_stack_by_name(app_id, endpointId)
        if stack_info is None:
            raise CustomException(status_code=400, message="Invalid Request", details=f"{app_id} Not Found")
        # validate the stack is active
        stack_status = stack_info.get("Status", None)
        if stack_status == 2:
            raise CustomException(
                status_code=400,
                message="Invalid Request",
                details=f"{app_id} is inactive, can not restart it,you can redeploy it",
            )
        # restart containers one by one (keep Portainer stack Active)
        portainerManager.restart_stack(app_id, endpointId)
        logger.access(f"Restarted app: [{app_id}]")

    def get_proxys_by_app(self, app_id: str, endpointId: int | None = None):
        """
        Get proxys by app_id

        Args:
            app_id (str): The app id.
            endpointId (int, optional): The endpoint id. Defaults to None.
        """
        portainerManager = PortainerManager()
        proxyManager = ProxyManager()

        # Check the endpointId is exists.
        if endpointId:
            check_endpointId(endpointId, portainerManager)
        else:
            endpointId = portainerManager.get_local_endpoint_id()

        # Reading proxy access configuration should remain tolerant even when
        # Portainer can no longer resolve the stack by name. The My Apps shell
        # may still surface historical app records or existing proxy bindings.
        # Get the proxys
        return proxyManager.get_proxy_host_by_app(self._service_proxy_target(app_id))

    def create_proxy_by_app(
        self,
        app_id: str,
        domain_names: list[str],
        endpointId: int | None = None,
        certificate_id: int | None = None,
        ssl_forced: bool = False,
    ):
        """
        Create proxy by app_id

        Args:
            app_id (str): The app id.
            domain_names (list[str]): The domain names.
            endpointId (int, optional): The endpoint id. Defaults to None.
        """
        proxyManager = ProxyManager()
        portainerManager = PortainerManager()

        # Check the endpointId is exists.
        if endpointId:
            check_endpointId(endpointId, portainerManager)
        else:
            endpointId = portainerManager.get_local_endpoint_id()

        # Check the app_id is exists
        stack_info = portainerManager.get_stack_by_name(app_id, endpointId)
        if stack_info is None:
            raise CustomException(status_code=400, message="Invalid Request", details=f"{app_id} Not Found")
        # Check the app is active
        stack_status = stack_info.get("Status", None)
        if stack_status == 2:
            raise CustomException(
                status_code=400,
                message="Invalid Request",
                details=f"{app_id} is inactive, can not create proxy,you can redeploy it",
            )

        # Reject domains already bound to other proxy hosts before creating one.
        proxyManager.check_proxy_host_exists(domain_names)

        # Get the forward port
        stack_env = self.get_app_by_id(app_id, endpointId).env
        if stack_env:
            # Get the forward_port
            http_port = stack_env.get("W9_HTTP_PORT", None)
            https_port = stack_env.get("W9_HTTPS_PORT", None)
            # An app can be installed without either port; read the values as "unknown" instead of
            # leaving them unbound, so the branch below reports a proper error instead of raising
            # an UnboundLocalError that surfaces as an opaque 500.
            forward_scheme = "http"
            forward_port = None
            if http_port:
                forward_scheme = "http"
                forward_port = http_port
            elif https_port:
                forward_scheme = "https"
                forward_port = https_port
            # Create proxy
            if forward_port:
                w9_url = stack_env.get("W9_URL", None)
                w9_url_replace = stack_env.get("W9_URL_REPLACE", None)
                should_replace_root_url = self._is_truthy_flag(w9_url_replace)
                target_root_url = domain_names[0] if domain_names else None

                if w9_url and should_replace_root_url and target_root_url and w9_url != target_root_url:
                    # Get the all proxys by app_id
                    all_domain_names = proxyManager.get_proxy_host_by_app(app_id)
                    # if all_domain_names is empty,create proxy
                    if not all_domain_names:
                        # update the env file
                        self._update_gitea_env_file(app_id, w9_url, target_root_url)
                        # redeploy app
                        # self.redeploy_app(app_id,False)
                        asyncio.run(self.redeploy_app(app_id, False))
                    else:
                        combined_domain_names = []
                        for item in all_domain_names:
                            combined_domain_names.extend(item['domain_names'])
                        combined_domain_names.extend(domain_names)

                        if w9_url not in combined_domain_names:
                            # update the env file
                            self._update_gitea_env_file(app_id, w9_url, target_root_url)
                            # redeploy app
                            # self.redeploy_app(app_id,False)
                            asyncio.run(self.redeploy_app(app_id, False))

                # Get the nginx proxy config
                default_scheme = "https" if https_port and not http_port else "http"
                if default_scheme == "https" and certificate_id:
                    ssl_forced = True
                advanced_config = GiteaManager().get_file_raw_from_repo(app_id, "src/nginx-proxy.conf")
                if advanced_config:
                    proxy_host = proxyManager.create_proxy_by_app(
                        domain_names,
                        app_id,
                        forward_port,
                        advanced_config,
                        forward_scheme=forward_scheme,
                        certificate_id=certificate_id,
                        ssl_forced=ssl_forced,
                    )
                else:
                    proxy_host = proxyManager.create_proxy_by_app(
                        domain_names,
                        app_id,
                        forward_port,
                        forward_scheme=forward_scheme,
                        certificate_id=certificate_id,
                        ssl_forced=ssl_forced,
                    )

                if proxy_host:
                    if default_scheme == "https" and not certificate_id and proxy_host.get("id"):
                        try:
                            proxy_host = proxyManager.provision_https_for_proxy_host(proxy_host.get("id"), domain_names)
                        except Exception as exc:
                            logger.warning(f"Failed to auto-provision HTTPS certificate for {app_id}: {exc}")
                    logger.access(f"Created domains: {domain_names} for app: [{app_id}]")
                    return proxy_host
                else:
                    logger.error(f"Failed to create proxy host for app: [{app_id}]")
                    raise CustomException()
            else:
                logger.error(f"Get app:{app_id} forward_port error")
                raise CustomException()
        else:
            logger.error(f"Get app:{app_id} env error")
            raise CustomException()

    def remove_proxy_by_app(self, app_id: str, endpointId: int | None = None):
        """
        Remove proxy by app_id

        Args:
            app_id (str): The app id.
            endpointId (int, optional): The endpoint id. Defaults to None.
        """
        proxyManager = ProxyManager()
        portainerManager = PortainerManager()

        # Check the endpointId is exists.
        if endpointId:
            check_endpointId(endpointId, portainerManager)
        else:
            endpointId = portainerManager.get_local_endpoint_id()

        # Check the app_id is exists
        stack_info = portainerManager.get_stack_by_name(app_id, endpointId)
        if stack_info is None:
            raise CustomException(status_code=400, message="Invalid Request", details=f"{app_id} Not Found")
        #  Get the domain_names by app_id from nginx proxy manager
        host = proxyManager.get_proxy_host_by_app(app_id)
        if not host:
            raise CustomException(status_code=400, message="Invalid Request", details=f"{app_id} is not exists proxy")

        # Remove proxy
        proxyManager.remove_proxy_host_by_app(app_id)
        logger.access(f"Removed all domains for app: [{app_id}]")

    def remove_proxy_by_id(self, proxy_id: int, client_host: str):
        """
        Remove proxy by proxy_id

        Args:
            proxy_id (int): The proxy id.
        """
        # Check the proxy id is exists
        try:
            proxyManager = ProxyManager()
            host = proxyManager.get_proxy_host_by_id(proxy_id)
            if host is None:
                raise CustomException(status_code=400, message="Invalid Request", details=f"Proxy ID:{proxy_id} Not Found")
            # Get the app_id by proxy_id
            app_id = host.get("forward_host", None)
            if app_id:
                # Get the app_info by app_id
                app_info = self.get_app_by_id(app_id)
                if app_info:
                    # Get the w9_url and w9_url_replace
                    w9_url_replace = next(
                        (element.get("w9_url_replace") for element in app_info.domain_names if element.get("id") == proxy_id),
                        None,
                    )
                    w9_url = next(
                        (element.get("w9_url") for element in app_info.domain_names if element.get("id") == proxy_id), None
                    )

                    # validate w9_url_replace is true
                    if w9_url_replace:
                        domain_names = host.get("domain_names", None)
                        logger.access(f"domain_names:{domain_names}")
                        if domain_names:
                            # Get the all proxys by app_id
                            app_proxys = self.get_proxys_by_app(app_id)
                            # if w9_url is in domain_names：
                            if w9_url in domain_names:
                                new_w9_url = None
                                if len(app_proxys) == 1 and app_proxys[0].get("id") == proxy_id:
                                    # 如果w9_url_with_port存在，并且值为: true
                                    new_w9_url = (
                                        client_host
                                        + ":"
                                        + (app_info.env.get("W9_HTTP_PORT_SET") or app_info.env.get("W9_HTTPS_PORT_SET"))
                                    )
                                elif len(app_proxys) > 1:
                                    # Get the first proxy_host
                                    proxy_host = next((proxy for proxy in app_proxys if proxy.get("id") != proxy_id), None)
                                    if proxy_host:
                                        # Get the domain_names
                                        domain_names = proxy_host.get("domain_names", None)
                                        if domain_names:
                                            # Get the first domain_name
                                            new_w9_url = domain_names[0]

                                # update the env file
                                if isinstance(w9_url, str) and isinstance(new_w9_url, str):
                                    self._update_gitea_env_file(app_id, w9_url, new_w9_url)

                                # redeploy app
                                asyncio.run(self.redeploy_app(app_id, False))
                    # Remove proxy
                    proxyManager.remove_proxy_host_by_id(proxy_id)
                    logger.access(f"Removed domains:{host['domain_names']} for app: [{app_id}]")
        except CustomException:
            raise
        except Exception as e:
            logger.error(f"Remove proxy error:{e}")
            raise CustomException() from e

    def update_proxy_by_app(
        self,
        proxy_id: int,
        domain_names: list[str],
        endpointId: int | None = None,
        certificate_id: int | None = None,
        ssl_forced: bool | None = None,
    ):
        """
        Update proxy by app_id

        Args:
            proxy_id (int): The proxy id.
            domain_names (list[str]): The domain names.
            endpointId (int, optional): The endpoint id. Defaults to None.
        """
        proxyManager = ProxyManager()
        portainerManager = PortainerManager()

        # Check the endpointId is exists.
        if endpointId:
            check_endpointId(endpointId, portainerManager)
        else:
            endpointId = portainerManager.get_local_endpoint_id()

        # Check the proxy id is exists
        host = proxyManager.get_proxy_host_by_id(proxy_id)
        if host is None:
            raise CustomException(status_code=400, message="Invalid Request", details=f"Proxy ID:{proxy_id} Not Found")

        proxyManager.check_proxy_host_exists(domain_names, exclude_proxy_id=proxy_id)

        # Get the app_id by proxy_id
        app_id = host.get("forward_host", None)
        old_domain_names = host.get("domain_names", None)
        logger.access(f"old_domain_names:{old_domain_names}")
        if app_id:
            # Get the app_info by app_id
            app_info = self.get_app_by_id(app_id)
            if app_info:
                # Get the w9_url and w9_url_replace
                w9_url_replace = next(
                    (element.get("w9_url_replace") for element in app_info.domain_names if element.get("id") == proxy_id), None
                )
                w9_url = next(
                    (element.get("w9_url") for element in app_info.domain_names if element.get("id") == proxy_id), None
                )

                # validate w9_url_replace is true
                if (
                    self._is_truthy_flag(w9_url_replace)
                    and isinstance(w9_url, str)
                    and w9_url in old_domain_names
                    and w9_url not in domain_names
                ):
                    # update the env file
                    self._update_gitea_env_file(app_id, w9_url, domain_names[0])
                    # redeploy app
                    # self.redeploy_app(app_id,False)
                    asyncio.run(self.redeploy_app(app_id, False))

        # Update proxy
        result = proxyManager.update_proxy_by_app(proxy_id, domain_names, certificate_id, ssl_forced)
        logger.access(f"Updated domains:{domain_names} for app: [{host['forward_host']}]")
        return result

    def _init_local_repo_and_push_to_remote(self, local_path: str, repo_url: str):
        """
        Initialize a local git repository from a directory and push to remote repo

        Args:
            local_path (str): The path to the local git repository.
            repo_url (str): The URL of the remote origin.
        """
        try:
            # instantiate a GitManager object
            gitManager = GitManager(local_path)

            # Initialize a local git repository from a directory
            gitManager.init_local_repo_from_dir()

            credentials = IntegrationCredentialProvider().get_gitea_credentials()
            user_name = credentials.username
            user_pwd = credentials.password

            # Push the local repo to remote repo
            gitManager.push_local_repo_to_remote_repo(repo_url, user_name, user_pwd)
        except (CustomException, Exception) as e:
            logger.error(f"Init local repo and push to remote repo error:{e}")
            raise CustomException() from e

    def _update_gitea_env_file(self, app_id: str, key: str, value: str):
        """
        Update the env file w9_url

        Args:
            app_id (str): The app id.
            domain_name (str): The domain name.
        """
        try:
            giteaManager = GiteaManager()
            # Get the env file from git repo
            git_env_file = giteaManager.get_file_content_from_repo(app_id, ".env")
            # Get the env file sha
            git_env_file_sha = git_env_file.get("sha", None)
            # Get the env file content
            git_env_file_content = git_env_file.get("content", None)
            if git_env_file_sha and git_env_file_content:
                # Get the env file content
                env_file_content = base64.b64decode(git_env_file_content).decode("utf-8")
                # Modify the env file content
                env_file_content = env_file_content.replace(key, value)
                # base64 encode for env_file_content
                env_file_content = base64.b64encode(env_file_content.encode("utf-8")).decode("utf-8")
                # Update the env file to git repo
                giteaManager.update_file_in_repo(app_id, ".env", env_file_content, git_env_file_sha)
                logger.access(f"Update the git repo env file for app: [{app_id}]")
            else:
                logger.error("Get the git repo env file error")
                raise CustomException()
        except CustomException:
            raise
        except Exception as e:
            logger.error(f"Update the git repo env file error:{e}")
            raise CustomException() from e

    def update_app_root_url(self, app_id: str, domain_name: str, endpointId: int | None = None) -> dict[str, Any]:
        """
        Persist a selected domain as the application's root URL and redeploy.

        Args:
            app_id (str): The app id.
            domain_name (str): The selected root domain.
            endpointId (int, optional): The endpoint id. Defaults to None.
        """
        portainerManager = PortainerManager()

        if endpointId:
            check_endpointId(endpointId, portainerManager)
        else:
            endpointId = portainerManager.get_local_endpoint_id()

        app_info = self.get_app_by_id(app_id, endpointId)
        if not app_info:
            raise CustomException(404, "Invalid Request", f"{app_id} Not Found")

        if app_info.has_service_access and app_info.app_name == "wordpress":
            return self._update_wordpress_service_root_url(app_id, domain_name.strip(), endpointId)

        current_root_url = (app_info.env or {}).get("W9_URL")
        w9_url_replace = (app_info.env or {}).get("W9_URL_REPLACE")
        if not current_root_url or str(w9_url_replace).strip().lower() in {"", "0", "false", "no", "off", "none"}:
            raise CustomException(400, "Invalid Request", f"{app_id} does not support root URL replacement")

        proxy_hosts = self.get_proxys_by_app(app_id, endpointId)
        bound_domains: list[str] = []
        for proxy_host in proxy_hosts or []:
            bound_domains.extend(
                [item.strip() for item in (proxy_host.get("domain_names") or []) if isinstance(item, str) and item.strip()]
            )

        normalized_domain = domain_name.strip()
        if normalized_domain not in bound_domains:
            raise CustomException(400, "Invalid Request", f"{normalized_domain} is not bound to {app_id}")

        next_root_url = normalized_domain
        try:
            ipaddress.ip_address(normalized_domain)
            next_root_url = (
                normalized_domain
                + ":"
                + ((app_info.env or {}).get("W9_HTTP_PORT_SET") or (app_info.env or {}).get("W9_HTTPS_PORT_SET") or "")
            )
        except ValueError:
            next_root_url = normalized_domain

        if current_root_url == next_root_url:
            return {"root_url": next_root_url, "updated": False}

        self._update_gitea_env_file(app_id, current_root_url, next_root_url)
        asyncio.run(self.redeploy_app(app_id, False, endpointId))
        return {"root_url": next_root_url, "updated": True}

    def _wordpress_service_port(self, app_id: str) -> tuple[str, int]:
        template = self._read_installed_template(app_id)
        env = read_installed_env(app_id)
        declarations = template.get("services")
        for service_name, declaration in (declarations if isinstance(declarations, dict) else {}).items():
            if not isinstance(declaration, dict):
                continue
            for port in declaration.get("ports") or []:
                if not isinstance(port, dict):
                    continue
                endpoints = port.get("endpoints") or []
                if not any(
                    isinstance(endpoint, dict) and endpoint.get("scheme") in {"http", "https"} for endpoint in endpoints
                ):
                    continue
                number = resolve_declared_port(port.get("port"), env)
                if number is not None:
                    return service_name, number
        raise CustomException(409, "Invalid Request", "WordPress service port declaration is missing")

    def _update_wordpress_service_root_url(self, app_id: str, domain: str, endpoint_id: int) -> dict[str, Any]:
        service_name, service_port = self._wordpress_service_port(app_id)
        proxy = next(
            (
                host
                for host in self.get_proxys_by_app(app_id, endpoint_id) or []
                if str(host.get("forward_port")) == str(service_port)
                and host.get("enabled", True)
                and domain in (host.get("domain_names") or [])
            ),
            None,
        )
        if proxy is None:
            raise CustomException(400, "Invalid Request", f"{domain} is not bound to the WordPress service")

        next_url = f"{'https' if proxy.get('certificate_id') else 'http'}://{domain}"
        updated = self._write_wordpress_service_url(app_id, next_url, True, endpoint_id)
        return {"root_url": domain, "updated": updated}

    def _write_wordpress_service_url(
        self,
        app_id: str,
        next_url: str,
        proxied: bool,
        endpoint_id: int | None,
        *,
        publish_port: int | None = None,
        after_deploy=None,
    ) -> bool:
        repository = GiteaManager()
        env_file = repository.read_repo_text_file(app_id, ".env")
        site_variables = {"WP_HOME": next_url, "WP_SITEURL": next_url}
        compose_path = "docker-compose.yml"
        compose_file = None
        updated_compose = None
        if publish_port is not None:
            service_name, service_port = self._wordpress_service_port(app_id)
            compose_file = repository.read_repo_text_file(app_id, compose_path)
            updated_compose = add_compose_port_mapping(
                compose_file["content"],
                service_name,
                f"{publish_port}:{service_port}/tcp",
                lambda service: bool(service.get("ports")),
            )
            if updated_compose is None:
                raise CustomException(409, "Conflict", "The installed WordPress port configuration has changed.")
        environment = parse_env_text(env_file["content"])
        if publish_port is None and all(environment.get(key) == value for key, value in site_variables.items()):
            return False
        env_update = repository.update_env_variables(
            app_id,
            site_variables,
            expected_sha=env_file["sha"],
        )
        compose_update = None
        deployed = False
        try:
            if compose_file is not None and updated_compose is not None:
                compose_update = repository.write_repo_text_file(
                    app_id,
                    compose_path,
                    updated_compose,
                    sha=compose_file["sha"],
                )
            asyncio.run(self.redeploy_app(app_id, False, endpoint_id))
            deployed = True
            if after_deploy is not None:
                after_deploy()
        except Exception:
            for file, original, update in ((compose_path, compose_file, compose_update), (".env", env_file, env_update)):
                if original is not None and update and update.get("sha"):
                    try:
                        repository.write_repo_text_file(app_id, file, original["content"], sha=update["sha"])
                    except Exception:
                        logger.error(f"Could not restore {file} after Root URL update for {app_id}")
            if deployed and compose_update is not None:
                try:
                    asyncio.run(self.redeploy_app(app_id, False, endpoint_id))
                except Exception:
                    logger.error(f"Could not redeploy the original access configuration for {app_id}")
            raise
        return True

    def _replace_env_variables(self, text: str, env_helper: EnvHelper) -> str:
        """
        Replace environment variables in the given text using values from env_helper.

        Args:
            text (str): The text containing environment variables.
            env_helper (EnvHelper): The EnvHelper instance to get environment variable values.

        Returns:
            str: The text with environment variables replaced.
        """
        for key, value in env_helper.get_all_values().items():
            text = text.replace(f"${{{key}}}", value)
            text = text.replace(f"${key}", value)
        return text

    def pull_images_from_yml(self, app_tmp_dir_path, app_uuid, *, registry_auth=None):
        env_file_path = os.path.join(app_tmp_dir_path, '.env')
        env_helper = EnvHelper(env_file_path)
        # yml_files = [os.path.join(app_tmp_dir_path, f) for f in os.listdir(app_tmp_dir_path) if f.endswith('.yml')]
        yml_files = [os.path.join(app_tmp_dir_path, f) for f in os.listdir(app_tmp_dir_path) if f == 'docker-compose.yml']

        if not yml_files:
            raise CustomException(
                500,
                "Image Pull Error",
                "The application has no docker-compose.yml, so no image could be resolved.",
            )

        # Initialize Docker client with host's Docker socket
        docker_client = docker.DockerClient(base_url='unix://var/run/docker.sock')

        def report(line):
            if install_cancel_requested(app_uuid):
                raise InstallCancelled()
            # Progress only: the reason a pull failed belongs to the app error, which is what the
            # operator reads once the installation has stopped.
            payload = {**line, "image": image} if isinstance(line, dict) else {"message": str(line), "image": image}
            add_installing_logs(app_uuid, "Pulling docker image", payload)

        env_values = env_helper.get_all_values()
        for yml_file in yml_files:
            with open(yml_file, 'r') as file:
                compose_content = yaml.safe_load(file)

            for image in collect_compose_images(compose_content, env_values):
                if install_cancel_requested(app_uuid):
                    raise InstallCancelled()
                try:
                    validate_image_reference(image)
                except ImagePullError as exc:
                    raise CustomException(500, "Image Pull Error", pull_error_detail(exc)) from exc
                try:
                    # Check if the image already exists
                    logger.access(f"Checking if image exists: {image}")
                    docker_client.images.get(image)
                    report({"event": "image-ready", "status": "Already present"})
                    continue
                except docker.errors.ImageNotFound:
                    logger.access(f"Image not found: {image}")

                logger.access(f"Pulling image: {image}")
                try:
                    report({"event": "image-pull-started", "status": "Pulling image"})
                    if registry_auth:
                        pull_with_fallback(
                            docker_client,
                            image,
                            registry_auth=registry_auth,
                            on_progress=report,
                            is_cancelled=lambda: install_cancel_requested(app_uuid),
                        )
                    else:
                        pull_with_fallback(
                            docker_client,
                            image,
                            on_progress=report,
                            is_cancelled=lambda: install_cancel_requested(app_uuid),
                        )
                    report({"event": "image-pull-completed", "status": "Image ready"})
                except InstallCancelled:
                    raise
                except ImagePullError as exc:
                    raise CustomException(500, "Image Pull Error", pull_error_detail(exc)) from exc
