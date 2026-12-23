import sys
import types
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from support_module_stubs import restore_module_stubs, stub_module

stub_module('aiodocker', types.ModuleType('aiodocker'))
stub_module('jwt', types.ModuleType('jwt'))
stub_module('keyring', types.ModuleType('keyring'))

git_module = types.ModuleType('git')
git_module.Repo = object
stub_module('git', git_module)

from src.services import apps_stream_cache as apps_stream_cache_module
from src.services.apps_stream_cache import AppsStreamCache

restore_module_stubs()


def test_apps_stream_cache_reuses_snapshot_before_refresh_deadline(monkeypatch):
    calls: list[tuple[int | None, str]] = []

    class FakeAppManager:
        def get_apps(self, endpoint_id, locale):
            calls.append((endpoint_id, locale))
            return [{'app_id': 'wordpress', 'status': 1}]

    cache = AppsStreamCache()
    monkeypatch.setattr(apps_stream_cache_module, '_build_app_manager', FakeAppManager)

    first = cache.get_snapshot(None, 'zh', force_refresh=True)
    second = cache.get_snapshot(None, 'zh')

    assert first.apps == [{'app_id': 'wordpress', 'status': 1}]
    assert second.digest == first.digest
    assert calls == [(None, 'zh')]
    assert first.refresh_interval_seconds == 5.0


def test_apps_stream_cache_uses_fast_refresh_while_installing(monkeypatch):
    class FakeAppManager:
        def get_apps(self, endpoint_id, locale):
            return [{'app_id': 'wordpress', 'status': 3}]

    cache = AppsStreamCache()
    monkeypatch.setattr(apps_stream_cache_module, '_build_app_manager', FakeAppManager)

    snapshot = cache.get_snapshot(None, 'en', force_refresh=True)

    assert snapshot.refresh_interval_seconds == 3.0
    assert 'refresh_hint_ms' in snapshot.event_json


def test_apps_stream_cache_serves_stale_snapshot_on_refresh_failure(monkeypatch):
    responses = [
        [{'app_id': 'wordpress', 'status': 1}],
        RuntimeError('boom'),
    ]

    class FakeAppManager:
        def get_apps(self, endpoint_id, locale):
            response = responses.pop(0)
            if isinstance(response, Exception):
                raise response
            return response

    monotonic_values = iter([10.0, 40.0])
    cache = AppsStreamCache()
    monkeypatch.setattr(apps_stream_cache_module, '_build_app_manager', FakeAppManager)
    monkeypatch.setattr(apps_stream_cache_module.time, 'monotonic', lambda: next(monotonic_values))

    first = cache.get_snapshot(None, 'en', force_refresh=True)
    second = cache.get_snapshot(None, 'en')

    assert second.apps == first.apps
    assert second.digest == first.digest


def test_digest_ignores_only_mount_and_volume_order():
    volumes = [{'Name': 'z'}, {'Name': 'a'}]
    mounts = [{'Destination': '/z'}, {'Destination': '/a'}]
    apps = [{'status': 1, 'volumes': volumes, 'containers': [{'Mounts': mounts}]}]
    digest = AppsStreamCache._compute_digest(apps)
    assert volumes[0]['Name'] == 'z'
    volumes.reverse()
    mounts.reverse()
    assert AppsStreamCache._compute_digest(apps) == digest
    apps[0]['status'] = 2
    assert AppsStreamCache._compute_digest(apps) != digest


def test_invalidation_during_refresh_cannot_restore_old_list(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    started, release = Event(), Event()
    cache = AppsStreamCache()

    class Manager:
        def get_apps(self, endpoint_id, locale):
            if not started.is_set():
                started.set()
                assert release.wait(3)
                return [{'status': 1}]
            return [{'status': 2}]

    monkeypatch.setattr(apps_stream_cache_module, '_build_app_manager', Manager)
    with ThreadPoolExecutor(max_workers=1) as executor:
        previous = executor.submit(cache.get_snapshot, None, 'zh')
        assert started.wait(3)
        cache.invalidate('sample')
        try:
            assert cache.get_snapshot(None, 'zh').apps == [{'status': 2}]
        finally:
            release.set()
        assert previous.result().apps == [{'status': 2}]
    assert cache.get_snapshot(None, 'zh').apps == [{'status': 2}]
