from __future__ import annotations

import hashlib
import json
import threading
import time
from collections import OrderedDict
from concurrent.futures import Future
from dataclasses import dataclass
from typing import Any, Optional

from fastapi.encoders import jsonable_encoder

from src.core.logger import logger
from src.services.installed_app_state import invalidate_installed_app_reads, share_installed_app_reads


@dataclass(frozen=True)
class AppsStreamSnapshot:
    apps: list[dict[str, Any]]
    digest: str
    event_json: str
    refresh_interval_seconds: float


class AppsStreamCache:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._generation = 0
        self._entries: OrderedDict[tuple[int | None, str], tuple[float, AppsStreamSnapshot]] = OrderedDict()
        self._pending: dict[tuple[int | None, str], Future[AppsStreamSnapshot]] = {}

    def invalidate(self, app_id: str | None = None) -> None:
        with self._lock:
            invalidate_installed_app_reads(app_id)
            self._generation += 1
            self._entries.clear()
            self._pending.clear()

    def get_snapshot(
        self,
        endpoint_id: Optional[int],
        locale: str,
        *,
        force_refresh: bool = False,
        allow_stale: bool = True,
    ) -> AppsStreamSnapshot:
        while True:
            with self._lock:
                generation = self._generation
            try:
                snapshot = self._get_snapshot(endpoint_id, locale, force_refresh, allow_stale)
            except Exception:
                with self._lock:
                    if generation == self._generation:
                        raise
            else:
                with self._lock:
                    if generation == self._generation:
                        return snapshot
            force_refresh = False

    def _get_snapshot(
        self,
        endpoint_id: Optional[int],
        locale: str,
        force_refresh: bool,
        allow_stale: bool,
    ) -> AppsStreamSnapshot:
        cache_key = (endpoint_id, locale)
        with self._lock:
            entry = self._entries.get(cache_key)
            if not force_refresh and entry and time.monotonic() < entry[0]:
                return entry[1]
            pending = self._pending.get(cache_key)
            owner = pending is None
            if pending is None:
                pending = self._pending[cache_key] = Future()

        if owner:
            try:
                with share_installed_app_reads(endpoint_id):
                    apps = jsonable_encoder(_build_app_manager().get_apps(endpoint_id, locale))
                digest = self._compute_digest(apps)
                interval = self._resolve_refresh_interval_seconds(apps)
                payload = {'apps': apps, 'digest': digest, 'refresh_hint_ms': int(interval * 1000)}
                event = json.dumps(payload, ensure_ascii=False, separators=(',', ':'))
                snapshot = AppsStreamSnapshot(apps, digest, event, interval)
                with self._lock:
                    if self._pending.get(cache_key) is pending:
                        self._entries[cache_key] = (time.monotonic() + interval, snapshot)
                        self._entries.move_to_end(cache_key)
                        if len(self._entries) > 32:
                            self._entries.popitem(last=False)
                pending.set_result(snapshot)
            except Exception as exc:
                pending.set_exception(exc)
            finally:
                with self._lock:
                    if self._pending.get(cache_key) is pending:
                        del self._pending[cache_key]
        try:
            return pending.result()
        except Exception as exc:
            if not allow_stale or entry is None:
                raise
            logger.warning(f'Apps stream refresh failed, serving stale snapshot: {exc}')
            return entry[1]

    @staticmethod
    def _compute_digest(apps: list[dict[str, Any]]) -> str:
        normalized = []
        for app in apps:
            item = dict(app)
            if item.get('volumes'):
                item['volumes'] = sorted(item['volumes'], key=lambda volume: volume.get('Name') or '')
            if item.get('containers'):
                item['containers'] = [
                    dict(container, Mounts=sorted(container['Mounts'], key=lambda mount: mount.get('Destination') or ''))
                    if container.get('Mounts')
                    else container
                    for container in item['containers']
                ]
            normalized.append(item)
        payload = json.dumps(normalized, ensure_ascii=False, separators=(',', ':'), sort_keys=True)
        return hashlib.sha256(payload.encode('utf-8')).hexdigest()

    @staticmethod
    def _resolve_refresh_interval_seconds(apps: list[dict[str, Any]]) -> float:
        has_installing_app = any(isinstance(app, dict) and app.get('status') == 3 for app in apps)
        return 3.0 if has_installing_app else 5.0


def _build_app_manager():
    from src.services.app_manager import AppManger

    return AppManger()


apps_stream_cache = AppsStreamCache()
