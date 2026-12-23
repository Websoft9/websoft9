import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.services.installed_app_state import (
    derive_identity,
    invalidate_installed_app_reads,
    load_installed_app_snapshot,
    parse_env_text,
    read_installed_compose,
    read_installed_env,
    read_installed_template,
    resolve_declared_port,
    share_installed_app_reads,
)


def test_shared_reads_coalesce_and_isolate_writes():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    started, release = Event(), Event()
    calls = []

    class Repository:
        def get_file_raw_from_repo(self, app_id, path):
            calls.append(path)
            started.set()
            assert release.wait(3)
            return '{}'

    def load():
        return load_installed_app_snapshot('sample', prefetch=False, repository_factory=Repository)

    with share_installed_app_reads(None):
        snapshot = load()
        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(snapshot.raw, 'variables.json')
            assert started.wait(3)
            second = executor.submit(load().raw, 'variables.json')
            release.set()
            assert first.result() == second.result() == '{}'
        assert calls == ['variables.json']
        invalidate_installed_app_reads('sample')
        assert load() is not snapshot
    assert load() is not load()


def test_missing_file_is_retried_in_shared_snapshot():
    from unittest.mock import Mock

    from src.services.installed_app_state import InstalledAppSnapshot

    factory = Mock()
    factory.return_value.get_file_raw_from_repo.side_effect = [None, "ready"]
    snapshot = InstalledAppSnapshot("demo", factory)
    assert snapshot.raw("variables.json") == ""
    assert snapshot.raw("variables.json") == "ready"
    assert snapshot.raw("variables.json") == "ready"


def test_failed_read_can_retry():
    class Repository:
        failed = False

        def get_file_raw_from_repo(self, app_id, path):
            if not Repository.failed:
                Repository.failed = True
                raise RuntimeError('temporarily unavailable')
            return '{}'

    snapshot = load_installed_app_snapshot('sample', prefetch=False, repository_factory=Repository)
    assert snapshot.raw('variables.json') == ''
    assert snapshot.raw('variables.json') == '{}'


def _template(name, versions, services, dist="community"):
    return {
        "name": name,
        "edition": [{"dist": dist, "version": versions}],
        "services": services,
    }


def test_identity_matches_declared_edition_from_image_rule():
    template = _template(
        "kafka",
        ["4.4.0", "4.3.2", "latest"],
        {
            "kafka": {"image": {"tagFrom": "edition"}},
        },
    )

    identity = derive_identity(
        "kafka-demo",
        template=template,
        env={},
        compose={"services": {"kafka": {"image": "apache/kafka:4.3.2"}}},
    )

    assert identity == {"app_name": "kafka", "dist": "community", "version": "4.3.2"}


def test_identity_supports_image_tag_template():
    template = _template(
        "sqlserver",
        ["2022"],
        {
            "sqlserver": {"image": {"tagFrom": "edition", "template": "{version}-latest"}},
        },
    )

    identity = derive_identity(
        "sqlserver-demo",
        template=template,
        env={},
        compose={"services": {"sqlserver": {"image": "mcr.microsoft.com/mssql/server:2022-latest"}}},
    )

    assert identity["version"] == "2022"


def test_identity_reads_version_env_and_dist():
    template = _template(
        "django",
        ["5.2.17", "6.1.1"],
        {
            "django": {"versionEnv": "DJANGO_VERSION"},
        },
        dist="enterprise",
    )

    identity = derive_identity(
        "django-demo",
        template=template,
        env={"DJANGO_VERSION": "6.1.1"},
        compose={"services": {"django": {"image": "alpine:3.21"}}},
    )

    assert identity == {"app_name": "django", "dist": "enterprise", "version": "6.1.1"}


def test_identity_uses_single_declared_version_when_no_carrier_exists():
    template = _template(
        "supabase",
        ["0.8.1"],
        {
            "studio": {"scope": "internal"},
        },
    )

    identity = derive_identity(
        "supabase-demo",
        template=template,
        env={},
        compose={"services": {"studio": {"image": "supabase/studio:2026.09.07"}}},
    )

    assert identity["version"] == "0.8.1"


def test_identity_does_not_return_raw_image_tag_for_ambiguous_versions():
    template = _template(
        "demo",
        ["1.0", "1.1"],
        {
            "app": {"scope": "public"},
        },
    )

    identity = derive_identity(
        "demo-ab123",
        template=template,
        env={},
        compose={"services": {"app": {"image": "example/app:latest"}}},
    )

    assert identity["app_name"] == "demo"
    assert identity["version"] is None


def test_identity_keeps_legacy_w9_variables_for_pre_v3_apps():
    identity = derive_identity(
        "legacy-demo",
        template={"name": "legacy", "database": []},
        env={"W9_APP_NAME": "legacy", "W9_DIST": "community", "W9_VERSION": "1.2"},
        compose={},
    )

    assert identity == {"app_name": "legacy", "dist": "community", "version": "1.2"}


def test_port_placeholder_uses_env_value():
    assert resolve_declared_port("${JVB_PORT}", {"JVB_PORT": "10001"}) == 10001
    assert resolve_declared_port("${JVB_PORT}", {}) is None
    assert parse_env_text("JVB_PORT=10000\n# comment\n")["JVB_PORT"] == "10000"


def test_snapshot_reads_each_repo_file_once_across_helpers():
    calls = []
    files = {
        "variables.json": json.dumps({"name": "demo", "services": {"app": {}}}),
        ".env": "DEMO_VERSION=1.0\n",
        "docker-compose.yml": "services:\n  app:\n    image: example/app:1.0\n",
    }

    class Repository:
        def get_file_raw_from_repo(self, app_id, path):
            calls.append(path)
            return files.get(path)

    snapshot = load_installed_app_snapshot("demo", repository_factory=Repository)

    assert read_installed_template("demo", snapshot)["name"] == "demo"
    assert read_installed_template("demo", snapshot)["name"] == "demo"
    assert read_installed_env("demo", snapshot)["DEMO_VERSION"] == "1.0"
    assert read_installed_env("demo", snapshot)["DEMO_VERSION"] == "1.0"
    assert read_installed_compose("demo", snapshot)["services"]["app"]["image"] == "example/app:1.0"
    assert calls.count("variables.json") == 1
    assert calls.count(".env") == 1
    assert calls.count("docker-compose.yml") == 1
    assert len(calls) == 3


def test_snapshot_is_shared_by_identity_derivation():
    calls = []
    template = _template(
        "kafka",
        ["4.4.0", "4.3.2"],
        {
            "kafka": {"image": {"tagFrom": "edition"}},
        },
    )
    files = {
        "variables.json": json.dumps(template),
        ".env": "KAFKA_VERSION=4.3.2\n",
        "docker-compose.yml": "services:\n  kafka:\n    image: apache/kafka:4.3.2\n",
    }

    class Repository:
        def get_file_raw_from_repo(self, app_id, path):
            calls.append(path)
            return files.get(path)

    snapshot = load_installed_app_snapshot("kafka-demo", prefetch=False, repository_factory=Repository)
    identity = derive_identity("kafka-demo", snapshot=snapshot)

    assert identity == {"app_name": "kafka", "dist": "community", "version": "4.3.2"}
    assert len(calls) == 3
    assert set(calls) == {"variables.json", ".env", "docker-compose.yml"}
