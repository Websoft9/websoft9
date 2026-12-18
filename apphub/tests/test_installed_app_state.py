import json
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.services.installed_app_state import derive_identity, parse_env_text, resolve_declared_port


def _template(name, versions, services, dist="community"):
    return {
        "name": name,
        "edition": [{"dist": dist, "version": versions}],
        "services": services,
    }


def test_identity_matches_declared_edition_from_image_rule():
    template = _template("kafka", ["4.4.0", "4.3.2", "latest"], {
        "kafka": {"image": {"tagFrom": "edition"}},
    })

    identity = derive_identity(
        "kafka-demo", template=template, env={},
        compose={"services": {"kafka": {"image": "apache/kafka:4.3.2"}}},
    )

    assert identity == {"app_name": "kafka", "dist": "community", "version": "4.3.2"}


def test_identity_supports_image_tag_template():
    template = _template("sqlserver", ["2022"], {
        "sqlserver": {"image": {"tagFrom": "edition", "template": "{version}-latest"}},
    })

    identity = derive_identity(
        "sqlserver-demo", template=template, env={},
        compose={"services": {"sqlserver": {"image": "mcr.microsoft.com/mssql/server:2022-latest"}}},
    )

    assert identity["version"] == "2022"


def test_identity_reads_version_env_and_dist():
    template = _template("django", ["5.2.17", "6.1.1"], {
        "django": {"versionEnv": "DJANGO_VERSION"},
    }, dist="enterprise")

    identity = derive_identity(
        "django-demo", template=template, env={"DJANGO_VERSION": "6.1.1"},
        compose={"services": {"django": {"image": "alpine:3.21"}}},
    )

    assert identity == {"app_name": "django", "dist": "enterprise", "version": "6.1.1"}


def test_identity_uses_single_declared_version_when_no_carrier_exists():
    template = _template("supabase", ["0.8.1"], {
        "studio": {"scope": "internal"},
    })

    identity = derive_identity(
        "supabase-demo", template=template, env={},
        compose={"services": {"studio": {"image": "supabase/studio:2026.09.07"}}},
    )

    assert identity["version"] == "0.8.1"


def test_identity_does_not_return_raw_image_tag_for_ambiguous_versions():
    template = _template("demo", ["1.0", "1.1"], {
        "app": {"scope": "public"},
    })

    identity = derive_identity(
        "demo-ab123", template=template, env={},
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
