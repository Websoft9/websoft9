"""Derive application identity and configuration from installed repository files.

V3 installed applications keep their declaration in ``variables.json`` and
their rendered runtime configuration in ``docker-compose.yml`` and ``.env``.
The platform must not store a second copy of that state in hidden metadata
files inside the application repository.
"""

from __future__ import annotations

import json
import re
import threading
import time
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Iterable

import yaml

from src.services.gitea_manager import GiteaManager

_ENV_REFERENCE = re.compile(r"^\$\{([A-Za-z_][A-Za-z0-9_]*)\}$")


def parse_env_text(text: str | None) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if not key or not key.replace("_", "").isalnum():
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key] = value
    return values


def read_repo_text(app_id: str, path: str) -> str:
    try:
        return GiteaManager().get_file_raw_from_repo(app_id, path) or ""
    except Exception:
        return ""


@dataclass
class InstalledAppSnapshot:
    """Cache of the installed repository files for one app.

    Reading each file through Gitea costs one round trip. Keeping the raw
    contents on the snapshot lets identity, access and database resolution
    share the same values within one request while still fetching the three
    independent files concurrently.
    """

    app_id: str
    repository_factory: Any = None
    _raw: dict[str, str] = field(default_factory=dict, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _pending: dict[str, Future[str]] = field(default_factory=dict, repr=False)

    def raw(self, path: str) -> str:
        if not path:
            return ""
        with self._lock:
            if path in self._raw:
                return self._raw[path]
            pending = self._pending.get(path)
            if pending is None:
                pending = self._pending[path] = Future()
                owner = True
            else:
                owner = False
        if not owner:
            return pending.result()
        text = ""
        try:
            factory = self.repository_factory or GiteaManager
            content = factory().get_file_raw_from_repo(self.app_id, path)
            if content is None:
                return ""
            text = content
            with self._lock:
                self._raw[path] = text
        except Exception:
            return ""
        finally:
            with self._lock:
                self._pending.pop(path)
            pending.set_result(text)
        return text

    def prefetch(self, paths: Iterable[str]) -> None:
        with self._lock:
            pending = [
                path for path in dict.fromkeys(paths)
                if path and path not in self._raw
            ]
        if not pending:
            return
        if len(pending) == 1:
            self.raw(pending[0])
            return
        with ThreadPoolExecutor(max_workers=min(4, len(pending))) as executor:
            list(executor.map(self.raw, pending))

    @property
    def template(self) -> dict[str, Any]:
        raw = self.raw("variables.json")
        if not raw:
            return {}
        try:
            payload = json.loads(raw)
        except (TypeError, ValueError):
            return {}
        return payload if isinstance(payload, dict) else {}

    @property
    def env(self) -> dict[str, str]:
        return parse_env_text(self.raw(".env"))

    @property
    def compose(self) -> dict[str, Any]:
        for filename in ("docker-compose.yml", "docker-compose.yaml"):
            raw = self.raw(filename)
            if not raw:
                continue
            try:
                payload = yaml.safe_load(raw) or {}
            except yaml.YAMLError:
                return {}
            return payload if isinstance(payload, dict) else {}
        return {}


_read_scope: ContextVar[tuple[int | None] | None] = ContextVar('installed_app_read_scope', default=None)
_snapshots: OrderedDict[tuple, tuple[float, InstalledAppSnapshot]] = OrderedDict()
_snapshot_lock = threading.Lock()
_SNAPSHOT_TTL = 20.0
_MAX_SNAPSHOTS = 256


@contextmanager
def share_installed_app_reads(endpoint_id: int | None):
    token = _read_scope.set((endpoint_id,))
    try:
        yield
    finally:
        _read_scope.reset(token)


def invalidate_installed_app_reads(app_id: str | None = None):
    with _snapshot_lock:
        for key in list(_snapshots):
            if app_id is None or key[1] == app_id:
                del _snapshots[key]


def _installed_snapshot(app_id: str, repository_factory: Any) -> InstalledAppSnapshot:
    scope = _read_scope.get()
    if scope is None:
        return InstalledAppSnapshot(app_id, repository_factory)
    key = (scope[0], app_id, repository_factory or GiteaManager)
    with _snapshot_lock:
        now = time.monotonic()
        while _snapshots and next(iter(_snapshots.values()))[0] <= now:
            _snapshots.popitem(last=False)
        if key not in _snapshots:
            if len(_snapshots) >= _MAX_SNAPSHOTS:
                _snapshots.popitem(last=False)
            _snapshots[key] = (now + _SNAPSHOT_TTL, InstalledAppSnapshot(app_id, repository_factory))
        return _snapshots[key][1]


def load_installed_app_snapshot(app_id: str, *, prefetch: bool = True,
                                repository_factory: Any = None) -> InstalledAppSnapshot:
    snapshot = _installed_snapshot(app_id, repository_factory)
    if prefetch:
        snapshot.prefetch(("variables.json", ".env", "docker-compose.yml"))
    return snapshot


def read_installed_template(app_id: str, snapshot: InstalledAppSnapshot | None = None) -> dict[str, Any]:
    if snapshot is not None:
        return snapshot.template
    raw = read_repo_text(app_id, "variables.json")
    if not raw:
        return {}
    try:
        payload = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def read_installed_env(app_id: str, snapshot: InstalledAppSnapshot | None = None) -> dict[str, str]:
    if snapshot is not None:
        return snapshot.env
    return parse_env_text(read_repo_text(app_id, ".env"))


def read_installed_compose(app_id: str, snapshot: InstalledAppSnapshot | None = None) -> dict[str, Any]:
    if snapshot is not None:
        return snapshot.compose
    for filename in ("docker-compose.yml", "docker-compose.yaml"):
        raw = read_repo_text(app_id, filename)
        if not raw:
            continue
        try:
            payload = yaml.safe_load(raw) or {}
        except yaml.YAMLError:
            return {}
        return payload if isinstance(payload, dict) else {}
    return {}


def is_declared_template(template: dict[str, Any] | None) -> bool:
    return isinstance(template, dict) and isinstance(template.get("services"), dict)


def port_placeholder(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    match = _ENV_REFERENCE.fullmatch(value.strip())
    return match.group(1) if match else None


def resolve_declared_port(value: Any, env: dict[str, str] | None = None) -> int | None:
    if type(value) is int:
        return value if 1 <= value <= 65535 else None
    variable = port_placeholder(value)
    if variable is None:
        return None
    raw = str((env or {}).get(variable, "")).strip()
    if re.fullmatch(r"[0-9]{1,5}", raw):
        number = int(raw)
        if 1 <= number <= 65535:
            return number
    return None


def _edition_entries(template: dict[str, Any]) -> list[tuple[str, list[str]]]:
    entries: list[tuple[str, list[str]]] = []
    for edition in template.get("edition") or []:
        if not isinstance(edition, dict):
            continue
        dist = edition.get("dist")
        versions = edition.get("version")
        if isinstance(dist, str) and isinstance(versions, list):
            entries.append((dist, [str(item) for item in versions if item is not None]))
    return entries


def _version_env_values(template: dict[str, Any], env: dict[str, str]) -> list[tuple[str, str]]:
    values: list[tuple[str, str]] = []
    services = template.get("services") if isinstance(template.get("services"), dict) else {}
    for declaration in services.values():
        if not isinstance(declaration, dict):
            continue
        variable = declaration.get("versionEnv")
        if isinstance(variable, str) and variable:
            value = str(env.get(variable, "")).strip()
            if value:
                values.append((variable, value))
    return values


def _compose_images(compose: dict[str, Any] | None) -> dict[str, str]:
    services = compose.get("services") if isinstance(compose, dict) else None
    images: dict[str, str] = {}
    if not isinstance(services, dict):
        return images
    for name, definition in services.items():
        if isinstance(definition, dict) and isinstance(definition.get("image"), str):
            images[name] = definition["image"].strip()
    return images


def _expected_image(image: str, version: str, rule: dict[str, Any]) -> str:
    template = rule.get("template", "{version}")
    if not isinstance(template, str) or "{version}" not in template:
        template = "{version}"
    tag = template.replace("{version}", version)
    registry, separator, name = image.rpartition("/")
    return f"{registry}{separator}{name.split(':', 1)[0]}:{tag}"


def derive_identity(
    app_id: str,
    *,
    template: dict[str, Any] | None = None,
    env: dict[str, str] | None = None,
    compose: dict[str, Any] | None = None,
    container_env: dict[str, str] | None = None,
    snapshot: InstalledAppSnapshot | None = None,
) -> dict[str, str | None]:
    """Return ``app_name``, ``dist`` and ``version`` for an installed app.

    V3 declarations are authoritative. The displayed version always comes from
    the declaration's edition list; image tags are only used to match one of
    those declared versions. Pre-V3 legacy applications keep reading the old
    ``W9_*`` variables for compatibility.
    """
    if snapshot is not None:
        pending = []
        if template is None:
            pending.append("variables.json")
        if env is None:
            pending.append(".env")
        if compose is None:
            pending.append("docker-compose.yml")
        if pending:
            snapshot.prefetch(pending)
    template = template if template is not None else (
        read_installed_template(app_id, snapshot) if snapshot is not None
        else read_installed_template(app_id)
    )
    effective_env = dict(env if env is not None else (
        read_installed_env(app_id, snapshot) if snapshot is not None
        else read_installed_env(app_id)
    ))
    if container_env:
        effective_env.update({key: str(value) for key, value in container_env.items() if value is not None})

    if not is_declared_template(template):
        name = effective_env.get("W9_APP_NAME") or None
        dist = effective_env.get("W9_DIST") or None
        version = effective_env.get("W9_VERSION") or None
        return {"app_name": name, "dist": dist, "version": version}

    name = template.get("name") if isinstance(template.get("name"), str) else None
    editions = _edition_entries(template)
    candidates = [(dist, version) for dist, versions in editions for version in versions]

    for variable, value in _version_env_values(template, effective_env):
        for dist, version in candidates:
            if value == version:
                return {"app_name": name, "dist": dist, "version": version}

    images = _compose_images(
        compose if compose is not None else (
            read_installed_compose(app_id, snapshot) if snapshot is not None
            else read_installed_compose(app_id)
        )
    )
    matched: set[tuple[str, str]] = set()
    services = template.get("services") if isinstance(template.get("services"), dict) else {}
    for service_name, declaration in services.items():
        if not isinstance(declaration, dict):
            continue
        rule = declaration.get("image")
        installed_image = images.get(service_name)
        if not isinstance(rule, dict) or rule.get("tagFrom") != "edition" or not installed_image:
            continue
        service_matches = {
            (dist, version)
            for dist, version in candidates
            if _expected_image(installed_image, version, rule).lower() == installed_image.lower()
        }
        if matched:
            matched &= service_matches
        else:
            matched = service_matches
    if len(matched) == 1:
        dist, version = next(iter(matched))
        return {"app_name": name, "dist": dist, "version": version}

    versions = list(dict.fromkeys(version for _, version in candidates))
    if len(versions) == 1:
        version = versions[0]
        dist = next((item_dist for item_dist, item_version in candidates if item_version == version), None)
        return {"app_name": name, "dist": dist, "version": version}

    return {"app_name": name, "dist": editions[0][0] if editions else None, "version": None}
