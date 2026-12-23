import os
import random
import shutil
import tempfile
from datetime import datetime

import yaml

from src.core.exception import CustomException
from src.core.logger import logger
from src.schemas.appComposeInstall import (
    ComposeInstallBase,
    ComposeInstallRequest,
    ComposeValidationResponse,
)
from src.services.app_manager import AppManger
from src.services.apps_stream_cache import apps_stream_cache
from src.services.compose_format import format_compose_text
from src.services.app_status import (
    add_installing_logs,
    modify_app_information,
    remove_app_installation,
    remove_installation_logs,
    start_app_installation,
)
from src.services.gitea_manager import GiteaManager
from src.services.integration_credentials import IntegrationCredentialProvider
from src.services.portainer_manager import PortainerManager
from src.services.proxy_manager import ProxyManager
from src.utils.env_file import format_env_assignment
from src.utils.file_manager import FileHelper
from src.utils.password_generator import PasswordGenerator

_W9_NETWORK = os.getenv("W9_NETWORK", "websoft9")


def _inject_platform_network(compose_document: dict) -> dict:
    """Add the websoft9 platform network to a compose document so deployed
    containers are reachable by Nginx Proxy Manager and other platform services.
    Only injects if the user has not already declared a 'default' network.
    """
    networks = compose_document.setdefault("networks", {})
    if "default" not in networks:
        networks["default"] = {
            "name": _W9_NETWORK,
            "external": True,
        }
    return compose_document


def _validate_service_spec(services: dict) -> None:
    """Validate that service fields match Docker Compose schema types."""
    # These fields must be a list or mapping — not a plain scalar
    list_or_dict_fields = ['environment', 'volumes', 'labels', 'extra_hosts', 'sysctls', 'ulimits', 'depends_on']
    # These fields must be a list
    list_only_fields = ['ports', 'expose']
    for service_name, service_spec in services.items():
        if not isinstance(service_spec, dict):
            raise CustomException(400, "Invalid Request", f"Service '{service_name}' must be a mapping.")
        for field in list_or_dict_fields:
            if field in service_spec and service_spec[field] is not None:
                val = service_spec[field]
                if not isinstance(val, (list, dict)):
                    raise CustomException(
                        400,
                        "Invalid Request",
                        f"Service '{service_name}': field '{field}' must be a list or mapping, not a {type(val).__name__}. "
                        f"Tip: list items need a leading '- ' dash.",
                    )
        for field in list_only_fields:
            if field in service_spec and service_spec[field] is not None:
                val = service_spec[field]
                if not isinstance(val, list):
                    raise CustomException(
                        400,
                        "Invalid Request",
                        f"Service '{service_name}': field '{field}' must be a list, not a {type(val).__name__}. "
                        f"Tip: list items need a leading '- ' dash.",
                    )


def _check_variable_interpolation(compose_content: str) -> None:
    """Detect unclosed ${...} variable substitution patterns that Docker Compose would reject."""
    for line_no, line in enumerate(compose_content.split('\n'), 1):
        pos = 0
        while True:
            start = line.find('${', pos)
            if start == -1:
                break
            close = line.find('}', start + 2)
            if close == -1:
                snippet = line[start:].rstrip()
                raise CustomException(
                    400,
                    "Invalid Request",
                    f"Line {line_no}: unclosed variable substitution '{snippet}' — "
                    f"expected closing '}}'. Use '${{VAR_NAME}}' format.",
                )
            pos = close + 1


def _load_compose_document(compose_content: str) -> dict:
    _check_variable_interpolation(compose_content)
    try:
        compose_document = yaml.safe_load(compose_content)
    except yaml.YAMLError as exc:
        raise CustomException(400, "Invalid Request", f"Compose syntax is invalid: {exc}") from exc

    if not isinstance(compose_document, dict):
        raise CustomException(400, "Invalid Request", "Compose content must decode to an object.")

    services = compose_document.get("services")
    if not isinstance(services, dict) or not services:
        raise CustomException(400, "Invalid Request", "Compose content must define at least one service.")

    _validate_service_spec(services)

    return compose_document


def _get_service_names(compose_document: dict) -> list[str]:
    services = compose_document.get("services")
    if not isinstance(services, dict) or not services:
        raise CustomException(400, "Invalid Request", "Compose content must define at least one service.")

    service_names = [str(name).strip() for name in services if str(name).strip()]
    if len(service_names) != len(services):
        raise CustomException(400, "Invalid Request", "Compose services must use non-empty names.")

    return service_names


def _extract_forward_port(compose_document: dict) -> int | None:
    services = compose_document.get("services") or {}
    for service in services.values():
        if not isinstance(service, dict):
            continue
        for port in service.get("ports") or []:
            if isinstance(port, int):
                return port
            if isinstance(port, str):
                normalized = port.split("/")[0].strip()
                parts = [part.strip() for part in normalized.split(":") if part.strip()]
                target = parts[-1] if parts else ""
                if target.isdigit():
                    return int(target)
            if isinstance(port, dict):
                target_port = port.get("target")
                if target_port is None:
                    continue
                try:
                    return int(target_port)
                except (TypeError, ValueError):
                    continue
    return None


def validate_compose_installation(payload: ComposeInstallBase) -> ComposeValidationResponse:
    compose_document = _load_compose_document(payload.compose_content)
    service_names = _get_service_names(compose_document)

    return ComposeValidationResponse(
        valid=True,
        services=service_names,
        environment_keys=[entry.key for entry in payload.env],
        details=f"Compose content is valid with {len(service_names)} service(s).",
    )


def prepare_compose_install_tracking(payload: ComposeInstallRequest) -> tuple[str, str]:
    tracked_app_id = f"{payload.app_id}_{PasswordGenerator.generate_random_string(5)}"
    # Compose apps are not marketplace apps — do NOT pass the user-entered
    # app_id as app_name so the install progress card shows the default
    # logo instead of matching a store app icon by name.
    tracking_id = start_app_installation(tracked_app_id, None)
    return tracked_app_id, tracking_id


def _collect_repository_required_files(workspace_path: str) -> list[str]:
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


def install_compose_application(
    payload: ComposeInstallRequest,
    endpoint_id: int | None = None,
    tracked_app_id: str | None = None,
    tracking_id: str | None = None,
) -> None:
    compose_document = _load_compose_document(payload.compose_content)
    _inject_platform_network(compose_document)
    _get_service_names(compose_document)
    forward_port = _extract_forward_port(compose_document)
    app_id = tracked_app_id or payload.app_id
    install_tracking_id = tracking_id or start_app_installation(app_id, None)
    compose_manager = AppManger()
    portainer_manager = PortainerManager()
    gitea_manager = GiteaManager()
    repo_url = None
    workspace_path = None

    if endpoint_id is None:
        endpoint_id = portainer_manager.get_local_endpoint_id()

    try:
        add_installing_logs(install_tracking_id, "Initializing installation", f"Creating repository {app_id}")
        repo_url = gitea_manager.create_repo(app_id)

        add_installing_logs(install_tracking_id, "Initializing installation", f"Preparing Compose configuration for {app_id}")
        temp_root = tempfile.mkdtemp(prefix=f"compose-{payload.app_id}-")
        timestamp_str = datetime.now().strftime("%Y%m%d%H%M%S%f")
        workspace_path = os.path.join(temp_root, f"{payload.app_id}_{timestamp_str}_{random.randint(1000, 9999)}")
        os.makedirs(workspace_path, exist_ok=True)

        FileHelper.write_file(
            os.path.join(workspace_path, "docker-compose.yml"),
            format_compose_text(
                yaml.dump(compose_document, default_flow_style=False, allow_unicode=True, sort_keys=False)
            ),
        )

        env_content = "".join(format_env_assignment(entry.key, entry.value) for entry in payload.env)
        FileHelper.write_file(os.path.join(workspace_path, ".env"), env_content or "\n")

        for mount in payload.mounts:
            target_path = os.path.join(workspace_path, mount.path)
            os.makedirs(os.path.dirname(target_path), exist_ok=True)
            FileHelper.write_file(target_path, mount.content)

        add_installing_logs(install_tracking_id, "Initializing installation", f"Pushing configuration to repository {app_id}")
        compose_manager._init_local_repo_and_push_to_remote(workspace_path, repo_url)
        add_installing_logs(install_tracking_id, "Initializing installation", "Application preparation completed")

        add_installing_logs(install_tracking_id, "Pulling docker image", "")
        compose_manager.pull_images_from_yml(workspace_path, install_tracking_id)

        add_installing_logs(install_tracking_id, "Starting the services", f"Verifying repository files for {app_id}")
        credentials = IntegrationCredentialProvider().get_gitea_credentials()
        gitea_manager.wait_for_repo_files(
            app_id,
            repo_url,
            credentials.username,
            credentials.password,
            _collect_repository_required_files(workspace_path),
        )
        add_installing_logs(install_tracking_id, "Starting the services", f"Deploying Docker Compose stack {app_id}")
        portainer_manager.create_stack_from_repository(
            app_id, endpoint_id, repo_url, credentials.username, credentials.password
        )
        add_installing_logs(install_tracking_id, "Starting the services", "Waiting for application containers to start")
        stack_containers = portainer_manager.wait_for_stack_containers(app_id, endpoint_id)
        if not stack_containers:
            raise CustomException(400, "Invalid Request", compose_manager._missing_stack_containers_error)
        for container in stack_containers:
            names = container.get("Names") if isinstance(container, dict) else None
            container_name = str(names[0]).lstrip("/") if isinstance(names, list) and names else app_id
            container_state = str(container.get("State") or "running") if isinstance(container, dict) else "running"
            add_installing_logs(
                install_tracking_id, "Starting the services", f"Container {container_name} is {container_state}"
            )

        if payload.domain:
            if forward_port is None:
                raise CustomException(
                    400, "Invalid Request", "Cannot configure a domain because the compose file does not expose a target port."
                )
            add_installing_logs(
                install_tracking_id,
                "Configuring the domain",
                f"Configuring reverse proxy for {payload.domain} -> {app_id}:{forward_port} (http)",
            )
            advanced_config_path = os.path.join(workspace_path, "src", "nginx-proxy.conf")
            if os.path.exists(advanced_config_path):
                advanced_config = FileHelper.read_file(advanced_config_path)
                ProxyManager().create_proxy_by_app([payload.domain], app_id, int(forward_port), advanced_config, "http")
            else:
                ProxyManager().create_proxy_by_app([payload.domain], app_id, int(forward_port), forward_scheme="http")
            add_installing_logs(
                install_tracking_id, "Configuring the domain", f"Access configuration completed for {payload.domain}"
            )

        add_installing_logs(install_tracking_id, "Installation complete", "")
        remove_app_installation(install_tracking_id)
    except CustomException as exc:
        modify_app_information(install_tracking_id, exc.details)
        remove_installation_logs(install_tracking_id)
        raise
    except Exception as exc:
        modify_app_information(install_tracking_id, "Compose installation failed")
        remove_installation_logs(install_tracking_id)
        logger.error(f"Compose installation failed for {app_id}: {exc}")
        raise CustomException() from exc
    finally:
        apps_stream_cache.invalidate(app_id)
        if workspace_path and os.path.isdir(os.path.dirname(workspace_path)):
            shutil.rmtree(os.path.dirname(workspace_path), ignore_errors=True)
