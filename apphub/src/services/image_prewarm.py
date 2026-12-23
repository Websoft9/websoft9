"""Prepare application images from an App Store library template."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import docker
import yaml

from src.core.config import ConfigManager
from src.core.exception import CustomException
from src.services.appstore_availability import require_appstore_assets
from src.services.image_pull import (
    ImagePullError,
    collect_compose_images,
    pull_error_detail,
    pull_with_fallback,
    validate_image_reference,
)
from src.services.local_app_store import resolve_local_app_store_root
from src.services.service_package import (
    plan_service_package,
    read_service_compose,
    resolve_service_package,
    service_template_env_path,
    without_profile_services,
)


def prewarm_selection_key(version: str, dist: str = "community", origin: str = "official") -> str:
    if "/" in version or "/" in dist or origin not in {"official", "local"}:
        raise CustomException(400, "Invalid Prewarm Request", "Invalid package selection.")
    return version if (dist, origin) == ("community", "official") else f"{origin}/{dist}/{version}"


class ImagePrewarmService:
    """Pull all images required by one supported application version."""

    def __init__(self, library_path: str | None = None, docker_client=None):
        self._uses_official_library = not library_path
        self.library_path = Path(library_path or ConfigManager("system.ini").get_value("docker_library", "path"))
        self.docker_client = docker_client

    def prewarm(self, app_name: str, version: str, on_progress=None, *, refresh: bool = False) -> dict[str, Any]:
        images = self._images_for(app_name, version)
        client = self.docker_client or docker.DockerClient(base_url="unix://var/run/docker.sock")
        pulled: list[str] = []
        present: list[str] = []
        for image in images:
            try:
                if not refresh:
                    client.images.get(image)
                    present.append(image)
                    if on_progress is not None:
                        on_progress({"event": "image-ready", "image": image})
                    continue
            except docker.errors.ImageNotFound:
                pass
            if on_progress is not None:
                on_progress({"event": "image-pull-started", "image": image})
            try:
                pull_with_fallback(client, image, on_progress=on_progress)
                pulled.append(image)
                if on_progress is not None:
                    on_progress({"event": "image-pull-completed", "image": image})
            except ImagePullError as exc:
                raise CustomException(500, "Image Prewarm Error", pull_error_detail(exc)) from exc

        return {
            "app": app_name,
            "version": version,
            "images": images,
            "pulled": pulled,
            "already_present": present,
        }

    def status(self, app_name: str, version: str) -> dict[str, Any]:
        images = self._images_for(app_name, version)
        client = self.docker_client or docker.DockerClient(base_url="unix://var/run/docker.sock")
        missing: list[str] = []
        for image in images:
            try:
                client.images.get(image)
            except docker.errors.ImageNotFound:
                missing.append(image)
        return {"app": app_name, "version": version, "ready": not missing, "images": images, "missing": missing}

    def _images_for(self, app_name: str, version: str) -> list[str]:
        origin, dist = "official", "community"
        if "/" in version:
            parts = version.split("/")
            if len(parts) != 3 or parts[0] not in {"official", "local"}:
                raise CustomException(400, "Invalid Prewarm Request", "Invalid package selection.")
            origin, dist, version = parts
        if self._uses_official_library and origin == "official":
            require_appstore_assets()
        app_name = str(app_name or "").strip()
        version = str(version or "").strip()
        if Path(app_name).name != app_name or app_name in {"", ".", ".."}:
            raise CustomException(400, "Invalid Prewarm Request", "Invalid application key.")
        root = resolve_local_app_store_root() / "apps" if origin == "local" else self.library_path
        app_directory = root / app_name
        try:
            resolved = resolve_service_package(app_directory, dist, version)
            if resolved is not None:
                template, variables = resolved
                compose = read_service_compose(template)
                variables, compose = without_profile_services(variables, compose)
                env_path = service_template_env_path(template)
                env_values = self._read_env(env_path) if env_path.is_file() else {}
                env_values["W9_VERSION"] = version
                topology = plan_service_package(
                    variables,
                    compose,
                    dist=dist,
                    version=version,
                    instance_id="prewarm",
                    package_paths=frozenset(),
                    env=env_values,
                )
                for name, image in topology["images"].items():
                    compose["services"][name]["image"] = image
            else:
                if dist != "community":
                    raise ValueError(f"Unsupported distribution: {dist}")
                self._validate(app_directory, app_name, version)
                env_values = self._read_env(app_directory / ".env")
                env_values["W9_VERSION"] = version
                compose = yaml.safe_load((app_directory / "docker-compose.yml").read_text(encoding="utf-8")) or {}
        except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError) as exc:
            raise CustomException(
                400, "Invalid Prewarm Request", f"Unable to resolve the application template: {exc}"
            ) from exc

        images = collect_compose_images(compose, env_values)
        if not images:
            raise CustomException(500, "Image Prewarm Error", "The application has no pullable images.")
        try:
            return [validate_image_reference(image) for image in images]
        except ImagePullError as exc:
            raise CustomException(500, "Image Prewarm Error", pull_error_detail(exc)) from exc

    @staticmethod
    def _read_env(path: Path) -> dict[str, str]:
        values: dict[str, str] = {}
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip("\"'")
        return values

    @staticmethod
    def _validate(app_directory: Path, app_name: str, version: str) -> None:
        try:
            variables = json.loads((app_directory / "variables.json").read_text(encoding="utf-8"))
            editions = variables.get("edition", [])
            supported = any(
                isinstance(entry, dict) and entry.get("dist") == "community" and version in entry.get("version", [])
                for entry in editions
            )
        except (OSError, json.JSONDecodeError, AttributeError, TypeError) as exc:
            raise CustomException(400, "Invalid Prewarm Request", f"Application '{app_name}' is not available.") from exc
        if not supported:
            raise CustomException(400, "Invalid Prewarm Request", f"Application version '{version}' is not supported.")
