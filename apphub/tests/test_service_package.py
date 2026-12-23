import base64
import hmac
import json
from copy import deepcopy

import pytest
import yaml
from dotenv import dotenv_values

from src.core.exception import CustomException
from src.schemas.appInstall import ExternalDatabaseConfig, InstallPortGroup, appInstall
from src.services.service_package import (
    copy_service_template,
    format_service_compose,
    plan_service_install_inputs,
    plan_service_package,
    prepare_service_package,
    read_service_compose,
    resolve_service_package,
    service_access_capability,
    service_catalog_fields,
    service_external_database_options,
    service_install_fields,
    service_install_inventory,
    service_preview_fields,
    service_template_env_path,
    service_url_binding,
)


@pytest.mark.parametrize(
    "scope,scheme,expected",
    [
        ("public", "mysql", True),
        ("public", "http", True),
        ("internal", "mysql", False),
        ("none", None, False),
        ("public", None, False),
    ],
)
def test_service_access_uses_public_declaration_not_default_port_mapping(scope, scheme, expected):
    ports = [{"port": 3306, "public": False, "endpoints": [{"scheme": scheme}]}] if scheme else []
    assert (
        service_access_capability(
            {
                "name": "package",
                "services": {
                    "different-service-name": {"scope": scope, "ports": ports},
                },
            }
        )
        is expected
    )


def test_missing_services_leaves_access_to_legacy_rules():
    assert service_access_capability({}) is None


def test_install_selects_distribution_and_complete_version_template(tmp_path):
    editions = [{"dist": "community", "version": ["2.9"]}, {"dist": "enterprise", "version": ["3-core"]}]
    (tmp_path / "variables.json").write_text(json.dumps({"name": "demo", "edition": editions}))
    package = tmp_path / "enterprise"
    version_dir = package / "versions" / "3-core"
    version_dir.mkdir(parents=True)
    new_services = {
        "core": {
            "scope": "public",
            "ports": [
                {"port": 8181, "public": True, "endpoints": [{"scheme": "http", "roles": ["api"]}]},
            ],
        }
    }
    (package / "variables.json").write_text(
        json.dumps(
            {
                "name": "demo",
                "edition": editions[1:],
                "services": {"old": {"scope": "none"}},
                "versionServices": {"3-core": new_services},
            }
        )
    )
    (version_dir / "docker-compose.yml").write_text("services:\n  core:\n    image: demo:3-core\n")
    (version_dir / ".env").write_text("DEMO_MODE=core\n")
    (package / "src").mkdir()
    (package / "src" / "root-only.conf").write_text("root edition asset")
    (version_dir / "src").mkdir()
    (version_dir / "src" / "version-only.conf").write_text("selected version asset")
    request = appInstall(
        app_name="demo",
        app_id="demo1",
        proxy_enabled=False,
        domain_names=["192.0.2.10"],
        edition={"dist": "enterprise", "version": "3-core"},
        settings={"W9_HTTP_PORT_SET": "19081"},
    )
    runtime = {}
    plan = prepare_service_package(str(tmp_path), request, request.app_id, runtime=runtime)
    assert runtime["template_path"] == version_dir
    assert runtime["variables"]["services"] == new_services
    assert set(plan["services"]) == {"core"}
    assert plan["services"]["core"]["image"] == "demo:3-core"
    assert plan["services"]["core"]["ports"] == ["19081:8181/tcp"]
    instance = tmp_path / "instance"
    copy_service_template(runtime["template_path"], runtime["variables"], request.edition.version, instance)
    assert (instance / ".env").read_text() == "DEMO_MODE=core\n"
    assert (instance / "src" / "version-only.conf").is_file()
    assert not (instance / "src" / "root-only.conf").exists()
    assert json.loads((instance / "variables.json").read_text())["services"] == new_services


def test_shared_version_directory_resolves_assets_and_keeps_selected_version_tag(tmp_path):
    editions = [{"dist": "community", "version": ["19", "18", "17"]}]
    services = {
        "main": {
            "scope": "public",
            "image": {"tagFrom": "edition"},
            "ports": [{"port": 80, "public": True, "endpoints": [{"scheme": "http", "roles": ["web"], "path": "/"}]}],
        },
    }
    (tmp_path / "variables.json").write_text(
        json.dumps(
            {
                "name": "demo",
                "edition": editions,
                "versionDirs": [{"directory": "19", "versions": ["18"]}],
                "services": services,
            }
        )
    )
    (tmp_path / "docker-compose.yml").write_text("services:\n  main:\n    image: demo:17\n")
    (tmp_path / ".env").write_text("DEMO_MODE=root\n")
    shared = tmp_path / "versions" / "19"
    shared.mkdir(parents=True)
    (shared / "docker-compose.yml").write_text("services:\n  main:\n    image: demo:19\n")
    (shared / ".env").write_text("DEMO_MODE=shared\n")

    for version in ("19", "18"):
        template, _ = resolve_service_package(tmp_path, "community", version)
        assert template == shared
    template, _ = resolve_service_package(tmp_path, "community", "17")
    assert template == tmp_path

    request = appInstall(
        app_name="demo",
        app_id="demo1",
        proxy_enabled=False,
        domain_names=["192.0.2.10"],
        edition={"dist": "community", "version": "18"},
        settings={"W9_HTTP_PORT_SET": "19081"},
    )
    runtime = {}
    plan = prepare_service_package(str(tmp_path), request, request.app_id, runtime=runtime)
    assert runtime["template_path"] == shared
    assert plan["services"]["main"]["image"] == "demo:18"

    instance = tmp_path / "instance"
    copy_service_template(runtime["template_path"], runtime["variables"], request.edition.version, instance)
    assert (instance / ".env").read_text() == "DEMO_MODE=shared\n"
    copied_variables = json.loads((instance / "variables.json").read_text())
    assert "versionDirs" not in copied_variables
    assert "versionServices" not in copied_variables
    entry = service_install_fields(
        json.loads((tmp_path / "variables.json").read_text()),
        tmp_path,
    )["service_install"]
    assert entry is not None
    assert entry["ports"][0]["setting"] == "W9_HTTP_PORT_SET"
    catalog = service_catalog_fields(json.loads((tmp_path / "variables.json").read_text()), tmp_path)
    assert "service_install_errors" not in catalog
    assert all(catalog["service_install_versions"]["community"][version] for version in ("19", "18", "17"))


def test_internal_service_optional_port_stays_publicly_closed(tmp_path):
    services = {
        "web": {
            "scope": "public",
            "ports": [{"port": 80, "public": True, "endpoints": [{"scheme": "http", "roles": ["web"], "path": "/"}]}],
        },
        "store": {
            "scope": "internal",
            "purpose": "object-storage",
            "ports": [{"port": 9000, "public": False, "usage": "api-access"}],
        },
    }
    variables = {
        "name": "demo",
        "edition": [{"dist": "community", "version": ["1"]}],
        "services": services,
    }
    (tmp_path / "variables.json").write_text(json.dumps(variables))
    (tmp_path / "docker-compose.yml").write_text("services:\n  web:\n    image: demo:1\n  store:\n    image: store:1\n")
    entry = service_install_fields(variables, tmp_path, dist="community", version="1")["service_install"]
    assert entry is not None
    internal = next(row for row in entry["ports"] if row["service"] == "store")
    assert internal["scope"] == "internal"
    assert internal["public"] is False
    assert internal["setting"] == "W9_store_9000_tcp_PORT_SET"
    assert service_preview_fields(variables) == {"is_web_app": True, "default_scheme": "http"}


def test_same_topology_can_override_compose_and_env_independently(tmp_path):
    (tmp_path / "variables.json").write_text(
        json.dumps(
            {
                "name": "demo",
                "edition": [{"dist": "community", "version": ["compose-only", "env-only"]}],
                "services": {"demo": {"scope": "none"}},
            }
        )
    )
    (tmp_path / "docker-compose.yml").write_text("services:\n  demo:\n    image: demo:base\n    restart: always\n")
    (tmp_path / ".env").write_text("DEMO_MODE=base\n")
    compose_dir = tmp_path / "versions" / "compose-only"
    compose_dir.mkdir(parents=True)
    (compose_dir / "compose.override.yml").write_text("services:\n  demo:\n    image: demo:override\n")
    env_dir = tmp_path / "versions" / "env-only"
    env_dir.mkdir()
    (env_dir / ".env").write_text("DEMO_MODE=override\n")

    template, _ = resolve_service_package(tmp_path, "community", "compose-only")
    assert read_service_compose(template)["services"]["demo"] == {"image": "demo:override", "restart": "always"}
    assert service_template_env_path(template) == tmp_path / ".env"
    template, _ = resolve_service_package(tmp_path, "community", "env-only")
    assert read_service_compose(template)["services"]["demo"]["image"] == "demo:base"
    assert service_template_env_path(template) == env_dir / ".env"


def test_required_tls_is_planned_per_domain_and_rejects_plaintext_publication(tmp_path):
    (tmp_path / "variables.json").write_text(
        json.dumps(
            {
                "name": "demo",
                "edition": [{"dist": "community", "version": ["1"]}],
                "services": {
                    "demo": {
                        "scope": "public",
                        "ports": [
                            {
                                "port": 80,
                                "public": False,
                                "requireDomain": True,
                                "requireHttps": True,
                                "endpoints": [{"scheme": "http", "roles": ["web"], "path": "/"}],
                                "bindings": [{"name": "APP_URL", "value": "{url}"}],
                            }
                        ],
                    }
                },
            }
        )
    )
    (tmp_path / "docker-compose.yml").write_text("services:\n  demo:\n    image: demo:1\n")
    request = appInstall(
        app_name="demo",
        app_id="demo1",
        proxy_enabled=True,
        domain_names=["app.example.test"],
        edition={"dist": "community", "version": "1"},
        port_groups=[
            {"id": "demo:80/tcp", "domains": ["app.example.test"], "primary_domain": "app.example.test"},
        ],
    )
    runtime = {}
    prepare_service_package(str(tmp_path), request, request.app_id, runtime=runtime)
    assert runtime["tls_routes"] == {("demo1", 80)}
    assert runtime["route_schemes"][("demo1", 80)] == "http"
    assert runtime["environment"]["APP_URL"] == "https://app.example.test"
    request.port_groups[0].mapped_port = 19080
    with pytest.raises(CustomException) as error:
        prepare_service_package(str(tmp_path), request, request.app_id)
    assert error.value.status_code == 409


def test_declared_install_prepares_independent_proxy_targets_and_database(tmp_path):
    ports = [
        {"port": port, "public": True, "endpoints": [{"scheme": "http", "roles": ["admin"], "path": "/"}]}
        for port in (8002, 8000, 8001)
    ]
    ports[-1]["bindings"] = [{"name": "ADMIN_API_URL", "value": "{url}"}]
    variables = {
        "name": "multiproxy",
        "edition": [{"dist": "community", "version": ["3.9"]}],
        "services": {
            "gateway": {"scope": "public", "ports": ports},
            "db": {
                "scope": "internal",
                "providers": [{"type": "internal", "driver": "postgresql"}],
                "bindings": [{"name": "APP_DB_PASSWORD", "value": "{password}"}],
            },
            "migrate": {"scope": "none"},
        },
    }
    dependency = {"migrate": {"condition": "service_completed_successfully"}}
    compose = {
        "services": {
            "gateway": {"image": "kong:3.9", "depends_on": dependency, "ports": ["8010:8000"]},
            "db": {"image": "postgres:13"},
            "migrate": {"image": "kong:3.9", "depends_on": ["db"]},
        }
    }
    (tmp_path / "variables.json").write_text(json.dumps(variables))
    (tmp_path / "docker-compose.yml").write_text(yaml.safe_dump(compose))
    (tmp_path / ".env").write_text("POSTGRES_DB=app\nPOSTGRES_USER=app\nPOSTGRES_PASSWORD=template\n")
    manifest = service_install_fields(variables, tmp_path)["service_install"]
    assert manifest["declared"]
    domains = [f"entry-{port['port']}.example.test" for port in ports]
    request = appInstall(
        app_name="multiproxy",
        app_id="multiproxy1",
        proxy_enabled=True,
        domain_names=domains,
        edition={"dist": "community", "version": "3.9"},
        port_groups=[
            {"id": f"gateway:{port['port']}/tcp", "domains": [domain], "primary_domain": domain}
            for port, domain in zip(ports, domains, strict=True)
        ],
    )
    runtime = {}
    rendered = prepare_service_package(str(tmp_path), request, request.app_id, runtime=runtime)
    assert [route[1:] for route in runtime["routes"]] == [
        ([domain], request.app_id, port["port"]) for port, domain in zip(ports, domains, strict=True)
    ]
    assert runtime["environment"]["ADMIN_API_URL"] == f"http://{domains[-1]}"
    assert runtime["environment"]["APP_DB_PASSWORD"] == runtime["environment"]["POSTGRES_PASSWORD"] != "template"
    assert rendered["services"]["gateway"]["depends_on"] == dependency
    assert "ports" not in rendered["services"]["gateway"]
    assert "networks" not in rendered["services"]["db"]
    mixed = request.model_copy(
        update={
            "domain_names": domains[:1],
            "direct_host": "192.0.2.10",
            "port_groups": [
                request.port_groups[0],
                request.port_groups[2].model_copy(update={"domains": [], "primary_domain": None, "mapped_port": 19081}),
            ],
        }
    )
    mixed_runtime = {}
    mixed_compose = prepare_service_package(str(tmp_path), mixed, mixed.app_id, runtime=mixed_runtime)
    assert mixed_compose["services"]["gateway"]["ports"] == ["19081:8001/tcp"]
    assert mixed_runtime["environment"]["ADMIN_API_URL"] == "http://192.0.2.10:19081"
    request.port_groups.pop()
    with pytest.raises(CustomException) as error:
        prepare_service_package(str(tmp_path), request, request.app_id)
    assert error.value.status_code == 409


def test_variable_port_declares_access_before_its_value_is_known():
    assert (
        service_access_capability(
            {
                "services": {
                    "frontend": {
                        "scope": "public",
                        "ports": [
                            {"port": "${PORT}", "endpoints": [{"scheme": "http"}]},
                        ],
                    }
                }
            }
        )
        is True
    )


def test_install_inventory_preserves_protocols_and_internal_and_non_listening_services():
    inventory = service_install_inventory(
        {
            "services": {
                "collector": {
                    "scope": "public",
                    "purpose": "log-management",
                    "ports": [
                        {"port": 5140, "protocol": "tcp", "usage": "syslog", "public": False},
                        {
                            "port": 5140,
                            "protocol": "udp",
                            "usage": "syslog",
                            "public": False,
                            "endpoints": [
                                {"roles": ["api"], "scheme": "syslog", "credentials": [{"secret": "hidden"}]},
                            ],
                        },
                    ],
                },
                "storage": {"scope": "internal", "providers": [{"type": "internal", "driver": "postgresql"}]},
                "migration": {"scope": "none"},
            }
        }
    )

    assert [(row["service"], row["container_port"], row["protocol"]) for row in inventory] == [
        ("collector", 5140, "tcp"),
        ("collector", 5140, "udp"),
        ("storage", 5432, "tcp"),
        ("migration", None, "tcp"),
    ]
    assert inventory[1]["endpoints"] == [{"roles": ["api"], "scheme": "syslog"}]
    assert [(row.get("purpose"), row.get("usage")) for row in inventory] == [
        ("log-management", "syslog"),
        ("log-management", "syslog"),
        ("database", None),
        (None, None),
    ]


def test_mysql_install_publishes_requested_port_and_initializes_a_fresh_password(tmp_path):
    variables = {
        "name": "mysql",
        "edition": [{"dist": "community", "version": ["8.4"]}],
        "services": {
            "mysql": {
                "scope": "public",
                "image": {"tagFrom": "edition"},
                "ports": [
                    {
                        "port": 3306,
                        "public": True,
                        "endpoints": [
                            {
                                "roles": ["db"],
                                "scheme": "mysql",
                                "credentials": [
                                    {
                                        "type": "login",
                                        "username": {"source": "literal", "value": "root"},
                                        "password": {"source": "env", "value": "MYSQL_ROOT_PASSWORD"},
                                    }
                                ],
                            }
                        ],
                    }
                ],
                "secrets": [{"name": "MYSQL_ROOT_PASSWORD", "generator": "password"}],
            }
        },
    }
    (tmp_path / "variables.json").write_text(json.dumps(variables))
    compose_path = tmp_path / "docker-compose.yml"
    compose_path.write_text(
        yaml.safe_dump(
            {
                "services": {
                    "mysql": {
                        "image": "mysql:9.7",
                        "ports": ["3306:3306"],
                        "env_file": ".env",
                        "volumes": ["mysql_data:/var/lib/mysql"],
                    }
                },
                "volumes": {"mysql_data": None},
            }
        )
    )
    env_path = tmp_path / ".env"
    env_path.write_text("MYSQL_ROOT_PASSWORD=template-password\n")
    request = appInstall(
        app_name="mysql",
        app_id="mysqlpilot",
        edition={"dist": "community", "version": "8.4"},
        proxy_enabled=False,
        domain_names=[],
    )

    fields = service_install_fields(variables, tmp_path)["service_install"]
    assert "internal_only" not in fields
    assert fields["ports"][0]["setting"] == "W9_mysql_3306_tcp_PORT_SET"

    closed = request.model_copy(
        update={
            "port_groups": [
                InstallPortGroup(id="mysql:3306/tcp", mapped_port=None),
            ]
        }
    )
    runtime = {}
    rendered = prepare_service_package(str(tmp_path), closed, "mysql-pilot", runtime=runtime)
    assert rendered["services"]["mysql"] == {
        "container_name": "mysql-pilot",
        "image": "mysql:8.4",
        "env_file": ".env",
        "volumes": ["mysql_data:/var/lib/mysql"],
    }
    assert rendered["networks"]["default"]["external"] is True
    assert runtime["environment"]["MYSQL_ROOT_PASSWORD"] not in {None, "", "template-password"}
    assert dotenv_values(env_path)["MYSQL_ROOT_PASSWORD"] == "template-password"

    opened = request.model_copy(
        update={
            "settings": {"W9_mysql_3306_tcp_PORT_SET": "19006"},
            "port_groups": [InstallPortGroup(id="mysql:3306/tcp", mapped_port=19006)],
        }
    )
    rendered_open = prepare_service_package(str(tmp_path), opened, "mysql-pilot")
    assert rendered_open["services"]["mysql"]["ports"] == ["19006:3306/tcp"]


@pytest.mark.parametrize(
    "host,proxy,port,expected",
    [
        ("wordpress.example.test", True, 9003, "http://wordpress.example.test"),
        ("wordpress.example.test", False, 9003, "http://wordpress.example.test:9003"),
        ("192.0.2.10", False, 9003, "http://192.0.2.10:9003"),
        ("2001:db8::10", False, 9003, "http://[2001:db8::10]:9003"),
        ("[2001:db8::10]", False, 9003, "http://[2001:db8::10]:9003"),
        ("2001:db8::10", False, 80, "http://[2001:db8::10]"),
        (None, False, 9003, None),
    ],
)
def test_service_url_binding_returns_full_url(host, proxy, port, expected):
    if expected is None:
        with pytest.raises(CustomException):
            service_url_binding(appInstall.model_construct(domain_names=None), port)
        return
    request = appInstall(
        app_name="wordpress",
        app_id="wordpress",
        edition={"dist": "community", "version": "7.1"},
        proxy_enabled=proxy,
        domain_names=[host],
    )
    assert service_url_binding(request, port) == expected


WEB_SERVICE = {"scope": "public", "ports": [{"endpoints": [{"roles": ["web"], "scheme": "http"}]}]}
ADMIN_SERVICE = {"scope": "public", "ports": [{"endpoints": [{"roles": ["admin"], "scheme": "http"}]}]}


def _plan(services, compose_services, *, app="demo", version="7.1", dist="community", package_paths=frozenset(), env=None):
    variables = {"edition": [{"dist": "community", "version": ["7.1", "2025"]}], "services": services}
    return plan_service_package(
        variables,
        {"services": compose_services},
        dist=dist,
        version=version,
        instance_id=f"{app}-1uy84",
        package_paths=package_paths,
        env=env,
    )


def test_plan_wordpress_versions_and_names_without_mutating_package():
    services = {"wordpress": {**WEB_SERVICE, "image": {"tagFrom": "edition"}}, "mysql": {"scope": "internal"}}
    compose = {"wordpress": {"image": "wordpress:old"}, "mysql": {"image": "mysql:8.4"}}
    original = deepcopy((services, compose))
    expected = {
        "primary_service": "wordpress",
        "container_names": {"wordpress": "wordpress-1uy84", "mysql": "wordpress-1uy84-mysql"},
        "images": {"wordpress": "wordpress:7.1", "mysql": "mysql:8.4"},
        "version_env": {},
    }
    assert _plan(services, compose, app="wordpress") == expected
    assert _plan(services, compose, app="wordpress") == expected
    assert (services, compose) == original


def test_plan_uses_unique_web_service_not_declaration_order():
    services = {"api": {**WEB_SERVICE, "scope": "internal"}, "plugin_daemon": {"scope": "internal"}, "nginx": WEB_SERVICE}
    compose = {key: {"image": f"{key}:fixed"} for key in services}
    plan = _plan(services, compose, app="dify")
    assert plan == _plan(dict(reversed(list(services.items()))), compose, app="dify")
    assert plan["primary_service"] == "nginx"
    assert plan["container_names"] == {
        "api": "dify-1uy84-api",
        "plugin_daemon": "dify-1uy84-plugin-daemon",
        "nginx": "dify-1uy84",
    }


def test_plan_keeps_fixed_images_and_reports_native_version_for_build_service():
    services = {"django": {**ADMIN_SERVICE, "versionEnv": "DJANGO_VERSION"}, "permissions": {"scope": "none"}}
    plan = _plan(services, {"django": {"build": "./src"}, "permissions": {"image": "alpine:3.21"}})
    assert plan["primary_service"] == "django"
    assert plan["images"] == {"permissions": "alpine:3.21"}
    assert plan["version_env"] == {"DJANGO_VERSION": "7.1"}


def test_plan_handles_single_service_without_web_and_tag_templates():
    assert (
        _plan({"ffmpeg": {"scope": "none"}}, {"ffmpeg": {"image": "linuxserver/ffmpeg:fixed"}})["primary_service"] == "ffmpeg"
    )
    services = {"sqlserver": {"scope": "public", "image": {"tagFrom": "edition", "template": "{version}-latest"}}}
    compose = {"sqlserver": {"image": "registry.test:5000/mssql/server:old"}}
    assert _plan(services, compose, version="2025")["images"] == {"sqlserver": "registry.test:5000/mssql/server:2025-latest"}


@pytest.mark.parametrize(
    "extra_services,error",
    [
        ({"plugin_daemon": {}, "plugin-daemon": {}}, "Duplicate container name"),
        ({"worker": {"scope": "public", "ports": None}}, "Invalid ports"),
        ({"worker": {"scope": "public", "ports": [{"endpoints": None}]}}, "Invalid endpoints"),
        ({"worker": {"scope": "public", "ports": [{"endpoints": [{"roles": [["web"]]}]}]}}, "Invalid endpoint roles"),
    ],
)
def test_plan_rejects_unsupported_service_layouts(extra_services, error):
    services = {"main": WEB_SERVICE, **extra_services}
    compose = {key: {"image": "image:fixed"} for key in services}
    with pytest.raises(ValueError, match=error):
        _plan(services, compose)


def test_plan_selects_first_primary_and_allows_multiple_or_missing_web_services():
    services = {"main": WEB_SERVICE, "other": WEB_SERVICE, "admin": ADMIN_SERVICE}
    compose = {key: {"image": "image:fixed"} for key in services}
    plan = _plan(services, compose)
    assert plan["primary_service"] == "main"
    assert plan["container_names"]["other"] == "demo-1uy84-other"

    no_web = {
        "elasticsearch": {
            "scope": "public",
            "ports": [
                {"port": 9200, "public": True, "endpoints": [{"roles": ["db"], "scheme": "https"}]},
            ],
        },
        "busybox": {"scope": "none"},
    }
    assert _plan(no_web, {key: {"image": "image:fixed"} for key in no_web})["primary_service"] == "elasticsearch"


def test_plan_normalizes_dotted_service_keys_for_container_names():
    services = {"main": WEB_SERVICE, "wazuh.indexer": {"scope": "internal"}}
    plan = _plan(services, {key: {"image": "image:fixed"} for key in services})
    assert plan["container_names"] == {
        "main": "demo-1uy84",
        "wazuh.indexer": "demo-1uy84-wazuh-indexer",
    }


def test_runtime_marks_only_compose_interpolated_bindings(tmp_path):
    variables = {
        "name": "kafka",
        "edition": [{"dist": "community", "version": ["4.4.0"]}],
        "services": {
            "kafka": {
                "scope": "public",
                "image": {"tagFrom": "edition"},
                "bindings": [
                    {
                        "name": "KAFKA_ADVERTISED_LISTENERS",
                        "value": "PLAINTEXT_HOST://${KAFKA_ADVERTISED_HOST}:${KAFKA_ADVERTISED_PORT},PLAINTEXT://{service.kafka}:19092",
                    }
                ],
                "ports": [
                    {
                        "port": 9092,
                        "public": True,
                        "bindings": [{"name": "KAFKA_ADVERTISED_PORT", "value": "{port}"}],
                        "endpoints": [{"scheme": "kafka", "roles": ["mq"]}],
                    }
                ],
            },
        },
    }
    (tmp_path / "variables.json").write_text(json.dumps(variables))
    (tmp_path / "docker-compose.yml").write_text("services:\n  kafka:\n    image: apache/kafka:4.4.0\n    env_file: .env\n")
    (tmp_path / ".env").write_text("KAFKA_ADVERTISED_HOST=localhost\nKAFKA_ADVERTISED_PORT=9092\n")
    fields = service_install_fields(variables, tmp_path)["service_install"]
    port_setting = fields["ports"][0]["setting"]
    request = appInstall(
        app_name="kafka",
        app_id="kafkademo",
        proxy_enabled=False,
        domain_names=["192.0.2.10"],
        edition={"dist": "community", "version": "4.4.0"},
        settings={port_setting: "19092"},
    )
    runtime = {}
    prepare_service_package(str(tmp_path), request, request.app_id, runtime=runtime)

    assert runtime["environment"]["KAFKA_ADVERTISED_LISTENERS"] == (
        "PLAINTEXT_HOST://${KAFKA_ADVERTISED_HOST}:${KAFKA_ADVERTISED_PORT},PLAINTEXT://kafkademo:19092"
    )
    assert runtime["environment_interpolation"] == ["KAFKA_ADVERTISED_LISTENERS"]


def test_plan_resolves_compose_image_environment_variables():
    services = {"main": WEB_SERVICE}
    compose = {"main": {"image": "redis:${REDIS_VERSION}"}}
    assert _plan(services, compose, env={"REDIS_VERSION": "7"})["images"] == {"main": "redis:7"}
    assert _plan(services, {"main": {"image": "redis:${REDIS_VERSION:-6}"}}, env={})["images"] == {"main": "redis:6"}
    with pytest.raises(ValueError, match="Missing Compose image variable REDIS_VERSION"):
        _plan(services, compose, env={})


@pytest.mark.parametrize("path", ["compose.override.yml", "docker-compose.yml"])
def test_plan_rejects_only_overrides_for_selected_version(path):
    services, compose = {"main": WEB_SERVICE}, {"main": {"image": "demo:fixed"}}
    with pytest.raises(ValueError, match="Compose version overrides"):
        _plan(services, compose, package_paths=frozenset({f"versions/7.1/{path}"}))
    assert _plan(services, compose, package_paths=frozenset({f"versions/2025/{path}"}))["primary_service"] == "main"


def test_plan_rejects_invalid_edition_and_compose_keys():
    services, compose = {"main": WEB_SERVICE}, {"main": {"image": "demo:fixed"}}
    with pytest.raises(ValueError, match="Unsupported edition"):
        _plan(services, compose, dist="enterprise")
    with pytest.raises(ValueError, match="Unsupported edition"):
        _plan(services, compose, version="7.2")
    with pytest.raises(ValueError, match="service keys must match"):
        _plan(services, {**compose, "other": {}})


def test_plan_ignores_declaration_and_compose_profile_services():
    services = {"main": WEB_SERVICE, "worker": {"profile": "optional"}, "chroma": {"scope": "internal"}}
    compose = {
        "main": {"image": "demo:fixed", "depends_on": ["worker", "chroma", "helper"]},
        "worker": {"image": "worker:1", "profiles": ["optional"]},
        "chroma": {"image": "chroma:1", "profiles": ["chroma"]},
        "helper": {"image": "helper:1"},
    }
    services["helper"] = {"scope": "internal"}
    plan = _plan(services, compose)
    assert plan["container_names"] == {"main": "demo-1uy84", "helper": "demo-1uy84-helper"}
    assert plan["images"] == {"main": "demo:fixed", "helper": "helper:1"}


def test_plan_enforces_container_dns_label_boundary():
    def plan_with_name(length):
        service_key = "a" * (length - len("demo-1uy84-"))
        services = {"main": WEB_SERVICE, service_key: {"scope": "none"}}
        plan = _plan(services, {key: {"image": "demo:fixed"} for key in services})
        return plan["container_names"][service_key]

    assert len(plan_with_name(63)) == 63
    with pytest.raises(ValueError, match="Invalid container DNS label"):
        plan_with_name(64)


@pytest.mark.parametrize(
    "declaration,image",
    [
        ({"image": {"tagFrom": "edition"}}, "demo@sha256:" + "a" * 64),
        ({"image": {"tagFrom": "edition"}, "versionEnv": "DEMO_VERSION"}, "demo:fixed"),
    ],
)
def test_plan_does_not_replace_pinned_images_or_allow_conflicting_version_rules(declaration, image):
    with pytest.raises(ValueError, match="Unsupported edition image rule"):
        _plan({"main": {**WEB_SERVICE, **declaration}}, {"main": {"image": image}})


@pytest.mark.parametrize(
    "compose,error",
    [
        ({"include": ["other.yml"], "services": {"main": {"image": "demo:fixed"}}}, "Compose includes"),
        ({"services": {"main": {"image": "demo:fixed", "extends": "base"}}}, "Compose extends"),
    ],
)
def test_plan_rejects_compose_imports_that_could_hide_services_or_profiles(compose, error):
    variables = {"edition": [{"dist": "community", "version": ["7.1"]}], "services": {"main": WEB_SERVICE}}
    with pytest.raises(ValueError, match=error):
        plan_service_package(
            variables, compose, dist="community", version="7.1", instance_id="demo-1uy84", package_paths=frozenset()
        )


@pytest.mark.parametrize("variables", [{}, {"access": []}])
def test_plan_requires_services(variables):
    with pytest.raises(ValueError, match="A services package is required"):
        plan_service_package(
            variables, {}, dist="community", version="7.1", instance_id="demo-1uy84", package_paths=frozenset()
        )


@pytest.mark.parametrize(
    "external,password_length,publish", [(False, 16, True), (False, 19, True), (True, 16, True), (False, 16, False)]
)
def test_declared_web_package_consumes_database_environment_without_injecting_bootstrap(
    external,
    password_length,
    publish,
    tmp_path,
    monkeypatch,
):
    secret_rules = tmp_path / "secret-rules.json"
    secret_rules.write_text(json.dumps({"password": {**RULES["password"], "length": password_length}}))
    monkeypatch.setenv("WEBSOFT9_SECRET_RULES_PATH", str(secret_rules))
    variables = {
        "name": "wordpress",
        "edition": [{"dist": "community", "version": ["7.1"]}],
        "services": {
            "wordpress": {
                "scope": "public",
                "image": {"tagFrom": "edition"},
                "ports": [
                    {
                        "port": 80,
                        "public": True,
                        "bindings": [{"name": "WP_HOME", "value": "{url}"}, {"name": "WP_SITEURL", "value": "{url}"}],
                        "endpoints": [
                            {"roles": ["web"], "scheme": "http", "path": "/"},
                            {"roles": ["admin"], "scheme": "http", "path": "/wp-admin"},
                        ],
                    }
                ],
            },
            "mysql": {
                "scope": "internal",
                "providers": [{"type": "internal", "driver": "mysql"}, {"type": "external", "drivers": ["mysql"]}],
                "bindings": [
                    {"name": f"WORDPRESS_DB_{name}", "value": value}
                    for name, value in [
                        ("HOST", "{host}:{port}"),
                        ("NAME", "{database}"),
                        ("USER", "{user}"),
                        ("PASSWORD", "{password}"),
                        ("URL", "{url}"),
                    ]
                ],
            },
        },
    }
    compose = {
        "services": {
            "wordpress": {"image": "wordpress:7.1", "ports": ["9001:80"], "depends_on": ["mysql"], "env_file": ".env"},
            "mysql": {
                "image": "mysql:8.4",
                "environment": {
                    "MYSQL_DATABASE": "site",
                    "MYSQL_USER": "site_user",
                    "MYSQL_PASSWORD": "template-password",
                    "MYSQL_ROOT_PASSWORD": "template-root",
                },
            },
        }
    }
    (tmp_path / "variables.json").write_text(json.dumps(variables))
    (tmp_path / ".env").write_text("WORDPRESS_CONFIG_EXTRA=template-config\n")
    (tmp_path / "docker-compose.yml").write_text(yaml.safe_dump(compose))
    ports = service_install_fields(variables, tmp_path)["service_install"]["ports"]
    assert [endpoint["roles"] for endpoint in ports[0]["endpoints"]] == [["web"], ["admin"]]
    assert (ports[1]["scope"], ports[1]["container_port"], ports[1]["endpoints"]) == ("internal", 3306, [])
    settings = {ports[0]["setting"]: "19002"} if publish else {}
    if external:
        settings.update(
            W9_DB_HOST_SET="2001:db8::2",
            W9_DB_PORT_SET="3307",
            W9_DB_NAME_SET="external_site",
            W9_DB_USER_SET="external_user",
            W9_DB_PASSWORD_SET="placeholder@:/",
        )
    request = appInstall(
        app_name="wordpress",
        app_id="wordpresstest",
        proxy_enabled=False,
        domain_names=["127.0.0.1"],
        edition={"dist": "community", "version": "7.1"},
        settings=settings,
        profile="external-db" if external else None,
    )
    runtime = {}
    rendered = prepare_service_package(str(tmp_path), request, request.app_id, runtime=runtime)
    env = runtime["environment"]
    web = rendered["services"]["wordpress"]
    assert rendered["networks"] == {"default": {"name": "websoft9", "external": True}}
    assert all("networks" not in service for service in rendered["services"].values())
    assert web["env_file"] == ".env"
    if publish:
        assert web["ports"] == ["127.0.0.1:19002:80/tcp"]
        assert env["WP_HOME"] == env["WP_SITEURL"] == "http://127.0.0.1:19002"
    else:
        assert "ports" not in web
        assert {"WP_HOME", "WP_SITEURL"}.isdisjoint(env)
        assert "service_access" not in runtime and runtime["routes"] == []
        variables["services"]["wordpress"]["ports"][0]["requireDomain"] = True
        (tmp_path / "variables.json").write_text(json.dumps(variables))
        with pytest.raises(CustomException) as exc:
            prepare_service_package(str(tmp_path), request, request.app_id)
        assert exc.value.code == "DOMAIN_REQUIRED"
        assert "domain is required" in exc.value.details.lower()
    assert "WORDPRESS_CONFIG_EXTRA" not in env
    if external:
        assert set(rendered["services"]) == {"wordpress"}
        assert "depends_on" not in web
        assert env["WORDPRESS_DB_PASSWORD"] == "placeholder@:/"
        assert env["WORDPRESS_DB_URL"] == "mysql://external_user:placeholder%40%3A%2F@[2001:db8::2]:3307/external_site"
    else:
        database = rendered["services"]["mysql"]
        password = database["environment"]["MYSQL_PASSWORD"]
        root_password = database["environment"]["MYSQL_ROOT_PASSWORD"]
        assert env["WORDPRESS_DB_PASSWORD"] == password != "template-password"
        assert env["WORDPRESS_DB_URL"] == f"mysql://site_user:{password}@wordpresstest-mysql:3306/site"
        assert len(password) == len(root_password) == password_length
        assert password.isalnum() and root_password.isalnum() and password != root_password
        assert "MYSQL_PASSWORD" not in env and "MYSQL_ROOT_PASSWORD" not in env
        assert env["WORDPRESS_DB_USER"] == "site_user"
        assert env["WORDPRESS_DB_NAME"] == "site"
        assert env["WORDPRESS_DB_HOST"] == "wordpresstest-mysql:3306"
        assert "ports" not in database


@pytest.fixture
def caddy_package():
    return {
        "name": "caddy",
        "edition": [{"dist": "community", "version": ["2.11", "latest"]}],
        "services": {
            "caddy": {
                "scope": "public",
                "image": {"tagFrom": "edition"},
                "ports": [{"port": 80, "public": True, "endpoints": [{"roles": ["gateway"], "scheme": "http", "path": "/"}]}],
            }
        },
    }, {"services": {"caddy": {"image": "caddy:2.11", "ports": ["9001:80"], "env_file": [".env"]}}}


@pytest.mark.parametrize("host_port", [None, 19001])
def test_caddy_render_joins_gateway_network_and_only_publishes_requested_port(caddy_package, host_port, monkeypatch, tmp_path):
    monkeypatch.setenv("W9_NETWORK", "test-platform-network")
    variables, compose = caddy_package
    if host_port:
        compose["networks"] = {"private": {"internal": True}}
        compose["services"]["caddy"]["networks"] = ["default", "private"]
    (tmp_path / "variables.json").write_text(json.dumps(variables))
    (tmp_path / "docker-compose.yml").write_text(yaml.safe_dump(compose))
    request = appInstall(
        app_name="caddy",
        app_id="caddytest",
        edition={"dist": "community", "version": "latest"},
        proxy_enabled=True,
        domain_names=["caddy.example.test"],
        settings={"W9_HTTP_PORT_SET": str(host_port)} if host_port else None,
    )
    runtime = {}
    rendered = prepare_service_package(str(tmp_path), request, request.app_id, runtime=runtime)

    service = rendered["services"]["caddy"]
    assert service["image"] == "caddy:latest"
    assert service["container_name"] == "caddytest"
    assert list(service).index("container_name") == list(service).index("image") + 1
    assert service.get("ports") == (["19001:80/tcp"] if host_port else None)
    assert rendered["networks"] == {**compose.get("networks", {}), "default": {"name": "websoft9", "external": True}}
    assert service.get("networks") == compose["services"]["caddy"].get("networks")
    assert runtime["routes"] == [("caddy", ["caddy.example.test"], "caddytest", 80)]
    assert compose["services"]["caddy"]["ports"] == ["9001:80"]


@pytest.mark.parametrize("ssh_port", [None, "19022"])
def test_port_bindings_use_only_their_own_external_address(caddy_package, tmp_path, ssh_port):
    variables, compose = caddy_package
    ports = variables["services"]["caddy"]["ports"]
    ports[0]["bindings"] = [{"name": "BASE_URL", "value": "{url}/"}, {"name": "WEB_HOST", "value": "{host}"}]
    ports.append(
        {
            "port": 22,
            "public": False,
            "endpoints": [{"roles": ["ssh"], "scheme": "ssh"}],
            "bindings": [
                {"name": "SSH_HOST", "value": "{host}"},
                {"name": "SSH_PORT", "value": "{port}"},
                {"name": "SSH_LABEL", "value": "${NATIVE}:{port}"},
            ],
        }
    )
    (tmp_path / "variables.json").write_text(json.dumps(variables))
    (tmp_path / "docker-compose.yml").write_text(yaml.safe_dump(compose))
    settings = {"W9_HTTP_PORT_SET": "19001"}
    if ssh_port:
        settings["W9_caddy_22_tcp_PORT_SET"] = ssh_port
    request = appInstall(
        app_name="caddy",
        app_id="caddytest",
        edition={"dist": "community", "version": "latest"},
        proxy_enabled=False,
        domain_names=["127.0.0.1"],
        settings=settings,
    )
    runtime = {}
    prepare_service_package(str(tmp_path), request, request.app_id, runtime=runtime)
    expected = {"BASE_URL": "http://127.0.0.1:19001/", "WEB_HOST": "127.0.0.1:19001"}
    if ssh_port:
        expected.update(SSH_HOST="127.0.0.1", SSH_PORT=ssh_port, SSH_LABEL=f"${{NATIVE}}:{ssh_port}")
    assert runtime["environment"] == expected


def test_service_compose_spacing_preserves_yaml_values():
    compose = {
        "services": {
            "web": {
                "image": "caddy:latest",
                "container_name": "web",
                "ports": ["19001:80"],
                "command": "first\n  second\n",
                "environment": {"SWITCH": "on", "DATE": "2026-12-10"},
            },
            "db": {"image": "mysql:8.4"},
        },
        "volumes": {"data": None},
        "networks": {"default": {"external": True}},
    }
    text = format_service_compose(compose)
    assert yaml.safe_load(text) == compose
    assert all(
        part in text
        for part in (
            "\n\n  db:",
            "\n\nvolumes:\n  data:\n",
            "\n\nnetworks:",
            "\n    image: caddy:latest\n    container_name: web",
            "\n    ports:\n      - ",
        )
    )


def test_install_generates_dictionary_bytes_and_signs_jwt(caddy_package, tmp_path, monkeypatch):
    variables, compose = caddy_package
    variables["services"]["caddy"]["secrets"] = [
        {"name": "TOKEN", "generator": "jwt", "from": "SIGNING_KEY"},
        {"name": "SIGNING_KEY", "generator": "hex", "bytes": 7},
        {"name": "ENCODED", "generator": "base64"},
        {"name": "FERNET", "generator": "fernet"},
        {"name": "URLSAFE", "generator": "base64url"},
    ]
    published = tmp_path / "secret-rules.v3.json"
    published.write_text(
        json.dumps(
            {
                **RULES,
                "base64": {**RULES["base64"], "bytes": 11},
                "base64url": {"type": "random_bytes", "encoding": "base64url", "bytes": 32, "padding": False},
            }
        )
    )
    monkeypatch.setenv("WEBSOFT9_V3_SECRET_RULES_PATH", str(published))
    (tmp_path / "variables.json").write_text(json.dumps(variables))
    (tmp_path / "docker-compose.yml").write_text(yaml.safe_dump(compose))
    template_header = base64.urlsafe_b64encode(b'{"alg":"HS256"}').decode().rstrip("=")
    template_payload = base64.urlsafe_b64encode(b'{"iat":1,"exp":101}').decode().rstrip("=")
    (tmp_path / ".env").write_text(f"TOKEN={template_header}.{template_payload}.placeholder\n")
    request = appInstall(
        app_name="caddy",
        app_id="caddytest",
        edition={"dist": "community", "version": "latest"},
        proxy_enabled=False,
        domain_names=["127.0.0.1"],
        settings={"W9_HTTP_PORT_SET": "19001"},
    )
    runtime = {}
    prepare_service_package(str(tmp_path), request, request.app_id, runtime=runtime)
    env = runtime["environment"]
    assert len(bytes.fromhex(env["SIGNING_KEY"])) == 7
    assert len(base64.b64decode(env["ENCODED"], validate=True)) == 11
    assert len(base64.urlsafe_b64decode(env["FERNET"])) == 32
    assert env["FERNET"].endswith("=")
    assert len(env["URLSAFE"]) == 43
    assert "=" not in env["URLSAFE"]
    assert len(base64.urlsafe_b64decode(env["URLSAFE"] + "=")) == 32
    message, signature = env["TOKEN"].rsplit(".", 1)
    digest = hmac.digest(env["SIGNING_KEY"].encode(), message.encode(), "sha256")
    assert signature == base64.urlsafe_b64encode(digest).decode().rstrip("=")


def test_https_web_port_requires_image_auth_and_creates_service_access(tmp_path):
    variables = {
        "name": "demo",
        "edition": [{"dist": "community", "version": ["1.0"]}],
        "services": {
            "demo": {
                "scope": "public",
                "image": {"tagFrom": "edition", "pullAuth": True},
                "ports": [
                    {
                        "port": 5500,
                        "public": True,
                        "endpoints": [{"scheme": "https", "roles": ["admin"], "path": "/em/"}],
                    }
                ],
            }
        },
    }
    (tmp_path / "variables.json").write_text(json.dumps(variables))
    (tmp_path / ".env").write_text("DEMO_PASSWORD=test\n")
    (tmp_path / "docker-compose.yml").write_text("services:\n  demo:\n    image: registry.example.test/demo:1.0\n")

    fields = service_install_fields(variables, tmp_path)
    assert fields["service_install"]["requires_image_auth"] is True
    assert fields["service_install"]["image_auth_registry"] == "registry.example.test"
    assert fields["service_install"]["default_scheme"] == "https"

    request = appInstall(
        app_name="demo",
        app_id="demo1",
        proxy_enabled=True,
        domain_names=["demo.example.test"],
        edition={"dist": "community", "version": "1.0"},
        settings={"W9_HTTP_PORT_SET": "19500"},
        direct_host="console.example.test",
    )
    with pytest.raises(CustomException) as exc:
        prepare_service_package(str(tmp_path), request, request.app_id)
    assert exc.value.status_code == 400
    assert "registry" in str(exc.value.details).lower()

    authenticated = request.model_copy(update={"registry_auth": {"username": "u", "password": "p"}})
    runtime = {}
    prepare_service_package(str(tmp_path), authenticated, authenticated.app_id, runtime=runtime)
    assert runtime["requires_image_auth"] is True
    assert runtime["image_auth_registry"] == "registry.example.test"
    assert runtime["service_access"]["service"] == "demo"
    assert runtime["service_access"]["container_port"] == 5500
    assert runtime["service_access"]["endpoints"] == [{"roles": ["admin"], "path": "/em/"}]
    assert runtime["routes"] == [("demo", ["demo.example.test"], runtime["service_access"]["forward_host"], 5500)]
    assert runtime["route_schemes"][(runtime["service_access"]["forward_host"], 5500)] == "https"


def test_placeholder_web_port_reports_effective_service_access_port(tmp_path):
    variables = {
        "name": "demo",
        "edition": [{"dist": "community", "version": ["1.0"]}],
        "services": {
            "demo": {
                "scope": "public",
                "ports": [
                    {
                        "port": "${PORT}",
                        "public": True,
                        "endpoints": [{"scheme": "http", "roles": ["web"], "path": "/"}],
                    }
                ],
            }
        },
    }
    (tmp_path / "variables.json").write_text(json.dumps(variables))
    (tmp_path / ".env").write_text("PORT=3000\n")
    (tmp_path / "docker-compose.yml").write_text(
        "services:\n  demo:\n    image: demo:1.0\n    environment:\n      PORT: ${PORT}\n"
    )
    request = appInstall(
        app_name="demo",
        app_id="demo1",
        proxy_enabled=False,
        domain_names=["192.0.2.10"],
        edition={"dist": "community", "version": "1.0"},
        settings={"W9_HTTP_PORT_SET": "19001"},
        direct_host="192.0.2.10",
        port_groups=[{"id": "demo:3000/tcp", "mapped_port": 19001, "domains": [], "primary_domain": None}],
    )
    runtime = {}
    rendered = prepare_service_package(str(tmp_path), request, request.app_id, runtime=runtime)

    assert runtime["environment"]["PORT"] == "19001"
    assert rendered["services"]["demo"]["ports"] == ["19001:19001/tcp"]
    assert runtime["service_access"]["container_port"] == 19001
    assert runtime["service_access"]["base_url"] == "http://192.0.2.10:19001"


def test_catalog_ignores_profile_services_and_keeps_package_installable(tmp_path):
    variables = {
        "name": "demo",
        "edition": [{"dist": "community", "version": ["1.0"]}],
        "services": {
            "demo": {
                "scope": "public",
                "ports": [
                    {
                        "port": 80,
                        "public": True,
                        "endpoints": [{"scheme": "http", "roles": ["web"], "path": "/"}],
                    }
                ],
                "bindings": [{"name": "DB_URL", "value": "http://{service.db}:3306"}],
            },
            "db": {"scope": "internal", "profile": "db"},
        },
    }
    (tmp_path / "variables.json").write_text(json.dumps(variables))
    (tmp_path / ".env").write_text("DEMO_MODE=base\n")
    (tmp_path / "docker-compose.yml").write_text(
        "services:\n  demo:\n    image: demo:1\n  db:\n    image: mariadb:11\n    profiles: [db]\n"
    )
    fields = service_catalog_fields(variables, tmp_path)
    assert fields["service_install_versions"] == {
        "community": {
            "1.0": {
                "declared": True,
                "service": "demo",
                "container_port": 80,
                "protocol": "tcp",
                "role": "web",
                "ports": [
                    {
                        "service": "demo",
                        "scope": "public",
                        "container_port": 80,
                        "protocol": "tcp",
                        "public": True,
                        "endpoints": [{"scheme": "http", "roles": ["web"], "path": "/"}],
                        "setting": "W9_HTTP_PORT_SET",
                    }
                ],
                "inventory": [
                    {
                        "service": "demo",
                        "scope": "public",
                        "container_port": 80,
                        "protocol": "tcp",
                        "public": True,
                        "endpoints": [{"scheme": "http", "roles": ["web"], "path": "/"}],
                    }
                ],
                "default_scheme": "http",
                "requires_image_auth": False,
            }
        }
    }
    assert "service_install_errors" not in fields

    request = appInstall(
        app_name="demo",
        app_id="demo1",
        proxy_enabled=False,
        domain_names=["192.0.2.10"],
        edition={"dist": "community", "version": "1.0"},
        settings={"W9_HTTP_PORT_SET": "19080"},
    )
    runtime = {}
    rendered = prepare_service_package(str(tmp_path), request, request.app_id, runtime=runtime)
    assert set(rendered["services"]) == {"demo"}
    assert set(runtime["variables"]["services"]) == {"demo"}
    assert runtime["environment"] == {}


def test_binding_using_only_host_skips_unreferenced_literal_dictionary_account(tmp_path):
    variables = {
        "name": "demo",
        "edition": [{"dist": "community", "version": ["1.0"]}],
        "services": {
            "main": {
                "scope": "public",
                "ports": [
                    {
                        "port": 80,
                        "public": True,
                        "endpoints": [{"roles": ["web"], "scheme": "http", "path": "/"}],
                    }
                ],
            },
            "cache": {
                "scope": "internal",
                "providers": [{"type": "internal", "driver": "redis"}],
                "bindings": [{"name": "CACHE_HOST", "value": "{host}:{port}"}],
            },
        },
    }
    (tmp_path / "variables.json").write_text(json.dumps(variables))
    (tmp_path / ".env").write_text("REDIS_PASSWORD=template-password\n")
    (tmp_path / "docker-compose.yml").write_text(
        yaml.safe_dump(
            {
                "services": {
                    "main": {"image": "demo:1", "env_file": ".env"},
                    "cache": {"image": "redis:7", "env_file": ".env"},
                }
            }
        )
    )
    request = appInstall(
        app_name="demo",
        app_id="democheck",
        proxy_enabled=False,
        domain_names=["192.0.2.10"],
        edition={"dist": "community", "version": "1.0"},
        settings={"W9_HTTP_PORT_SET": "19080"},
    )
    runtime = {}
    prepare_service_package(str(tmp_path), request, request.app_id, runtime=runtime)
    assert runtime["environment"]["CACHE_HOST"] == "democheck-cache:6379"


def test_install_fields_distinguish_supported_packages_from_legacy(caddy_package, tmp_path):
    variables, compose = caddy_package
    (tmp_path / "docker-compose.yml").write_text(yaml.safe_dump(compose))
    fields = service_install_fields(variables, tmp_path)["service_install"]
    assert fields["declared"] and fields["service"] == "caddy" and fields["role"] == "gateway"
    assert fields["ports"][0]["setting"] == "W9_HTTP_PORT_SET"
    assert service_install_fields({"access": []}, tmp_path) == {}
    assert service_install_fields({"access": {}}, tmp_path) == {}


def test_caddy_render_rejects_an_additional_service(caddy_package):
    variables, compose = caddy_package
    compose["services"]["other"] = {"image": "alpine"}
    with pytest.raises(ValueError, match="service keys must match"):
        plan_service_package(
            variables, compose, dist="community", version="2.11", instance_id="caddy-test", package_paths=frozenset()
        )


def test_http_service_with_no_host_port_can_use_a_domain():
    variables = {
        "services": {
            "caddy": {
                "scope": "public",
                "ports": [
                    {"port": 80, "public": False, "requireHttps": True, "endpoints": [{"scheme": "http", "path": "/"}]},
                ],
            }
        }
    }

    assert service_preview_fields(variables) == {"is_web_app": True, "default_scheme": "https"}


def test_no_port_service_is_not_a_web_app():
    assert service_preview_fields({"services": {"ffmpeg": {"scope": "none"}}}) == {
        "is_web_app": False,
        "default_scheme": "http",
    }


def test_top_level_access_does_not_supply_preview_fields():
    assert service_preview_fields({"access": {"defaultScheme": "https"}}) == {}


@pytest.mark.parametrize("obsolete_access", [[], {"defaultScheme": "https"}])
def test_services_determine_preview_even_if_top_level_access_is_present(obsolete_access):
    variables = {
        "access": obsolete_access,
        "services": {
            "main": {
                "scope": "public",
                "ports": [
                    {"port": 80, "public": True, "endpoints": [{"scheme": "http", "path": "/"}]},
                ],
            }
        },
    }

    assert service_preview_fields(variables) == {"is_web_app": True, "default_scheme": "http"}


@pytest.mark.parametrize(
    "variables",
    [
        {"services": []},
        {
            "services": {
                "caddy": {
                    "scope": "public",
                    "ports": [
                        {"port": 80, "public": True, "endpoints": [{"scheme": "http"}]},
                    ],
                }
            }
        },
    ],
)
def test_invalid_services_cannot_fall_back_to_legacy(variables):
    with pytest.raises(ValueError):
        service_preview_fields(variables)


def env(name):
    return {"source": "env", "value": name}


def literal(value):
    return {"source": "literal", "value": value}


DATABASES = {
    "mysql": {
        "port": 3306,
        "databases": [env("MYSQL_DATABASE")],
        "users": [
            {"user": literal("root"), "password": env("MYSQL_ROOT_PASSWORD"), "usage": ["administration"]},
            {"user": env("MYSQL_USER"), "password": env("MYSQL_PASSWORD"), "usage": ["application"]},
        ],
    },
    "mariadb": {"port": 3306},
    "mongodb": {
        "port": 27017,
        "users": [
            {"user": literal("root"), "password": env("MONGO_ROOT_PASSWORD"), "usage": ["administration"]},
        ],
    },
}
RULES = {
    "password": {"type": "random", "charset": "alphanumeric", "length": 16},
    "secretKey": {"type": "random", "charset": "alphanumeric", "length": 32},
    "hex": {"type": "random_bytes", "encoding": "hex", "bytes": 16},
    "base64": {"type": "random_bytes", "encoding": "base64", "bytes": 32},
    "fernet": {"type": "random_bytes", "encoding": "base64url", "bytes": 32},
    "jwt": {"type": "jwt", "algorithm": "HS256"},
    "sha256": {"type": "hash", "algorithm": "sha256"},
}
WORDPRESS = {
    "wordpress": {},
    "mysql": {
        "providers": [
            {"type": "internal", "driver": "mysql"},
            {"type": "external", "drivers": ["mysql", "mariadb"]},
        ],
        "bindings": [{"name": "WORDPRESS_DB_PASSWORD", "value": "{password}"}],
    },
}


def plan(services, *, external=None, parameters=None, template_names=("MYSQL_DATABASE", "MYSQL_USER"), rules=None):
    return plan_service_install_inputs(
        {"services": services},
        DATABASES,
        RULES if rules is None else rules,
        external_drivers=external or {},
        parameters=parameters or {},
        template_names=frozenset(template_names),
    )


def test_database_usage_accepts_initialization_and_future_values():
    result = plan(
        {
            "db": {
                "providers": [{"type": "internal", "driver": "mysql"}],
                "users": [
                    {"user": literal("init"), "password": env("INIT_PASSWORD"), "usage": ["initialization", "future-role"]},
                    {"user": literal("app"), "password": env("APP_PASSWORD"), "usage": ["application"]},
                ],
            }
        }
    )
    users = result["databases"]["db"]["users"]
    assert users[0]["usage"] == ["initialization", "future-role"]
    assert result["databases"]["db"]["connection"]["account"] == 1


def test_database_password_self_binding_is_not_a_conflict():
    result = plan(
        {
            "mysql": {
                "providers": [{"type": "internal", "driver": "mysql"}],
                "bindings": [{"name": "MYSQL_PASSWORD", "value": "{password}"}],
            }
        }
    )
    assert "MYSQL_PASSWORD" not in result["bindings"]
    assert "MYSQL_PASSWORD" in result["secrets"]


def test_database_user_password_is_optional_and_missing_database_name_is_ignored():
    result = plan(
        {
            "db": {
                "providers": [{"type": "internal", "driver": "mysql"}],
                "users": [{"user": literal("admin"), "usage": ["application"]}],
            }
        },
        template_names=(),
    )
    assert result["databases"]["db"]["users"][0]["password"]["source"] == "missing"
    assert result["secrets"] == {}

    with pytest.raises(ValueError, match="Missing database connection attribute"):
        plan(
            {
                "db": {
                    "providers": [{"type": "internal", "driver": "mysql"}],
                    "users": [{"user": literal("admin"), "usage": ["application"]}],
                    "bindings": [{"name": "DB_PASSWORD", "value": "{password}"}],
                }
            },
            template_names=(),
        )

    unnamed = plan_service_install_inputs(
        {
            "services": {
                "mongodb": {
                    "providers": [{"type": "internal", "driver": "mongodb"}],
                    "bindings": [{"name": "MONGO_HOST", "value": "{host}"}],
                }
            }
        },
        {"mongodb": {"port": 27017, "name": ["${MONGO_INITDB_DATABASE}"], "users": []}},
        RULES,
        template_names=frozenset(),
        parameters={},
        external_drivers={},
    )
    assert unnamed["databases"]["mongodb"]["databases"] == [
        {"source": "missing", "name": "MONGO_INITDB_DATABASE"},
    ]

    anonymous = plan_service_install_inputs(
        {"services": {"mongodb": {"providers": [{"type": "internal", "driver": "mongodb"}]}}},
        {
            "mongodb": {
                "port": 27017,
                "users": [
                    {
                        "user": "${MONGO_INITDB_ROOT_USERNAME}",
                        "password": "${MONGO_INITDB_ROOT_PASSWORD}",
                        "usage": ["application"],
                    },
                ],
            }
        },
        RULES,
        template_names=frozenset(),
        parameters={},
        external_drivers={},
    )
    account = anonymous["databases"]["mongodb"]["users"][0]
    assert account["user"]["source"] == "missing"
    assert account["password"]["source"] == "missing"
    assert anonymous["secrets"] == {}


def test_bundled_database_uses_application_account_and_plans_both_passwords():
    before = deepcopy((WORDPRESS, DATABASES))
    result = plan(WORDPRESS)
    mysql = result["databases"]["mysql"]
    assert mysql["port"] == 3306
    assert mysql["connection"]["account"] == 1
    assert mysql["databases"] == [{"source": "env", "name": "MYSQL_DATABASE"}]
    assert set(result["secrets"]) == {"MYSQL_ROOT_PASSWORD", "MYSQL_PASSWORD"}
    assert all(
        task["generator"] == "password" and task["length"] == RULES["password"]["length"]
        for task in result["secrets"].values()
    )
    assert (WORDPRESS, DATABASES) == before


def test_external_selection_marks_only_bundled_database_for_removal():
    result = plan(WORDPRESS, external={"mysql": "mariadb"}, template_names=())
    assert result["remove_services"] == ["mysql"]
    assert result["databases"]["mysql"]["driver"] == "mariadb"
    assert result["bindings"]["WORDPRESS_DB_PASSWORD"]["references"] == ["password"]
    assert not result["secrets"]


def test_install_inputs_do_not_require_a_primary_container():
    services = deepcopy(WORDPRESS)
    services["wordpress"]["scope"] = "internal"
    services["mysql"]["scope"] = "internal"
    compose = {key: {"image": f"{key}:fixed"} for key in services}

    assert _plan(services, compose)["primary_service"] == "wordpress"

    without_primary = plan(services)
    services["wordpress"].update(WEB_SERVICE)
    assert _plan(services, compose)["primary_service"] == "wordpress"
    assert plan(services) == without_primary
    assert without_primary["databases"]["mysql"]["connection"]["account"] == 1


def test_empty_users_overrides_dictionary_and_optional_external_has_no_default():
    mongo = {"providers": [{"type": "internal", "driver": "mongodb"}], "users": [], "databases": [literal("graylog")]}
    django = {
        "providers": [{"type": "external", "drivers": ["mysql"]}],
        "bindings": [{"name": "DATABASE_URL", "value": "{url}"}],
    }
    result = plan({"mongodb": mongo, "django": django})
    assert set(result["databases"]) == {"mongodb"}
    assert result["databases"]["mongodb"]["users"] == []
    assert result["databases"]["mongodb"]["connection"]["account"] is None
    assert not result["secrets"]
    assert "DATABASE_URL" not in result["bindings"]


def test_parameter_plan_keeps_only_presence_and_binding_references():
    services = {
        "frontend": {
            "parameters": [{"name": "API_KEY", "required": True}],
            "bindings": [
                {"name": "API_URL", "value": "http://{service.backend}:${PORT}/{instanceId}/$${ESCAPED}"},
            ],
        },
        "backend": {},
    }
    result = plan(services, parameters={"API_KEY": "sentinel-submitted-value"})
    assert result["parameters"] == {"API_KEY": {"service": "frontend", "required": True, "provided": True}}
    assert result["bindings"]["API_URL"] == {
        "service": "frontend",
        "index": 0,
        "references": ["service.backend", "instanceId"],
    }
    assert "sentinel-submitted-value" not in repr(result)
    with pytest.raises(ValueError, match="API_KEY"):
        plan(services, parameters={"API_KEY": " "})
    with pytest.raises(ValueError, match="Undeclared"):
        plan(services, parameters={"API_KEY": "present", "EXTRA": "not-declared"})


def test_binding_cannot_reference_removed_or_unknown_service():
    services = deepcopy(WORDPRESS)
    services["wordpress"]["bindings"] = [{"name": "DB_ADDRESS", "value": "{service.mysql}"}]
    with pytest.raises(ValueError, match="DB_ADDRESS"):
        plan(services, external={"mysql": "mariadb"})
    services["wordpress"]["bindings"][0]["value"] = "{service.nonexistent}"
    with pytest.raises(ValueError, match="DB_ADDRESS"):
        plan(services)


def test_bindings_and_parameters_cannot_overwrite_database_passwords():
    services = deepcopy(WORDPRESS)
    services["wordpress"]["parameters"] = [{"name": "MYSQL_PASSWORD", "required": False}]
    with pytest.raises(ValueError, match="Conflicting writes to MYSQL_PASSWORD"):
        plan(services)


def test_multiple_application_accounts_only_require_selection_when_binding_needs_it():
    services = {
        "db": {
            "providers": [{"type": "internal", "driver": "mysql"}],
            "databases": [],
            "users": [
                {"user": literal("first"), "password": env("FIRST_PASSWORD"), "usage": ["application"]},
                {"user": literal("second"), "password": env("SECOND_PASSWORD"), "usage": ["application"]},
            ],
        }
    }
    assert set(plan(services)["secrets"]) == {"FIRST_PASSWORD", "SECOND_PASSWORD"}
    services["db"]["bindings"] = [{"name": "APP_DB_URL", "value": "{url}"}]
    with pytest.raises(ValueError, match="Ambiguous application account.*APP_DB_URL"):
        plan(services)


def test_identical_password_tasks_share_one_environment_variable():
    service = {
        "providers": [{"type": "internal", "driver": "mysql"}],
        "databases": [],
        "users": [
            {"user": literal("first"), "password": env("DB_PASSWORD"), "usage": ["application"]},
            {"user": literal("second"), "password": env("DB_PASSWORD"), "usage": ["administration"]},
            {"user": literal("third"), "password": literal("sentinel-literal-password"), "usage": ["administration"]},
        ],
    }
    result = plan({"first": service})
    assert result["secret_order"] == ["DB_PASSWORD"]
    assert "sentinel-literal-password" not in repr(result)
    shared = plan(
        {
            "first": service,
            "second": service,
            "app": {
                "secrets": [
                    {"name": "DB_PASSWORD", "generator": "password", "length": 32},
                ]
            },
        }
    )
    assert shared["secret_order"] == ["DB_PASSWORD"]
    assert shared["secrets"]["DB_PASSWORD"]["length"] == 32
    assert all(database["users"][0]["password"]["name"] == "DB_PASSWORD" for database in shared["databases"].values())


def test_fernet_and_jwt_compile_without_reading_template_values():
    services = {
        "main": {
            "secrets": [
                {"name": "TOKEN", "generator": "jwt", "from": "SIGNER"},
                {"name": "SIGNER", "generator": "secretKey", "length": 40},
                {"name": "ENCRYPTION_KEY", "generator": "fernet"},
            ]
        }
    }
    result = plan(services, template_names=("TOKEN",))
    assert result["secrets"]["ENCRYPTION_KEY"]["bytes"] == 32
    assert result["secrets"]["TOKEN"]["algorithm"] == "HS256"
    assert result["secrets"]["SIGNER"]["length"] == 40
    assert result["secret_order"].index("SIGNER") < result["secret_order"].index("TOKEN")


def test_graylog_secret_order_and_no_mongodb_authentication():
    services = {
        "graylog": {
            "secrets": [
                {"name": "ROOT_HASH", "generator": "sha256", "from": "ROOT_PASSWORD"},
                {"name": "ROOT_PASSWORD", "generator": "password"},
                {"name": "SESSION_KEY", "generator": "secretKey"},
            ]
        },
        "mongodb": {
            "providers": [{"type": "internal", "driver": "mongodb"}],
            "databases": [literal("graylog")],
            "users": [],
            "bindings": [{"name": "MONGO_URI", "value": "mongodb://{host}:{port}/{database}"}],
        },
    }
    result = plan(services)
    assert result == plan(services)
    assert result["secret_order"].index("ROOT_PASSWORD") < result["secret_order"].index("ROOT_HASH")
    assert "MONGO_ROOT_PASSWORD" not in result["secrets"]
    assert result["secrets"]["ROOT_PASSWORD"]["length"] == 16
    assert result["secrets"]["SESSION_KEY"]["length"] == 32
    assert result["secrets"]["ROOT_HASH"]["algorithm"] == "sha256"


def test_explicit_password_rule_replaces_implicit_task_and_keeps_prefix_by_reference():
    services = deepcopy(WORDPRESS)
    services["mysql"]["secrets"] = [
        {"name": "MYSQL_PASSWORD", "generator": "hex", "bytes": 21, "prefix": "sentinel-prefix"},
    ]
    result = plan(services)
    task = result["secrets"]["MYSQL_PASSWORD"]
    assert task["bytes"] == 21
    assert task["declaration"] == {"service": "mysql", "index": 0}
    assert "sentinel-prefix" not in repr(result)
    assert result["secret_order"].count("MYSQL_PASSWORD") == 1


@pytest.mark.parametrize(
    "entries,message",
    [
        ([{"name": "KEY", "generator": "missing"}], "Unknown secret rule"),
        ([{"name": "KEY", "generator": "fernet", "bytes": 16}], "Invalid Fernet"),
        ([{"name": "KEY", "generator": "password", "bytes": 16}], "Incompatible secret options"),
        ([{"name": "KEY", "generator": "sha256", "from": "MISSING"}], "Missing secret dependency"),
        ([{"name": "KEY", "generator": "jwt", "from": "SIGNER"}], "Missing JWT template"),
        ([{"name": "KEY", "generator": "password"}, {"name": "KEY", "generator": "password"}], "Conflicting writes"),
        (
            [{"name": "KEY", "generator": "sha256", "from": "OTHER"}, {"name": "OTHER", "generator": "sha256", "from": "KEY"}],
            "Cyclic secret dependency",
        ),
    ],
)
def test_secret_rule_errors_are_detected_before_generation(entries, message):
    with pytest.raises(ValueError, match=message):
        plan({"main": {"secrets": entries}})


def _v3_external_package(
    tmp_path,
    *,
    name="wordpress",
    service="mysql",
    driver="mysql",
    drivers=("mysql", "mariadb"),
    bindings=None,
    compose_services=None,
    volumes=None,
    default_port=3306,
):
    bindings = bindings or [
        {"name": "APP_DB_HOST", "value": "{host}:{port}"},
        {"name": "APP_DB_NAME", "value": "{database}"},
        {"name": "APP_DB_USER", "value": "{user}"},
        {"name": "APP_DB_PASSWORD", "value": "{password}"},
    ]
    variables = {
        "name": name,
        "edition": [{"dist": "community", "version": ["1.0"]}],
        "services": {
            "app": {
                "scope": "public",
                "ports": [
                    {
                        "port": 80,
                        "public": True,
                        "usage": "web-access",
                        "endpoints": [{"roles": ["web"], "scheme": "http", "path": "/"}],
                    }
                ],
            },
            service: {
                "scope": "internal",
                "providers": [
                    {"type": "internal", "driver": driver},
                    {"type": "external", "drivers": list(drivers)},
                ],
                "bindings": bindings,
            },
        },
    }
    compose = {
        "services": {
            "app": {"image": "app:1.0", "ports": ["9001:80"], "depends_on": [service], "env_file": ".env"},
            service: {
                "image": f"{driver}:latest",
                "volumes": [f"{service}_data:/var/lib/data"],
                "environment": {
                    "MYSQL_DATABASE": "app",
                    "MYSQL_USER": "app",
                    "MYSQL_PASSWORD": "pw",
                    "MYSQL_ROOT_PASSWORD": "rootpw",
                }
                if driver == "mysql"
                else {},
            },
        },
        "volumes": {f"{service}_data": None},
    }
    compose["services"].update(compose_services or {})
    if volumes is not None:
        compose["volumes"] = volumes
    (tmp_path / "variables.json").write_text(json.dumps(variables))
    (tmp_path / "docker-compose.yml").write_text(yaml.safe_dump(compose))
    (tmp_path / ".env").write_text("APP_MODE=test\n")
    return variables


def test_v3_external_database_options_are_exposed_only_for_allowlisted_apps(tmp_path):
    variables = _v3_external_package(tmp_path)
    options = service_external_database_options(variables)
    assert options == [
        {
            "service": "mysql",
            "internal_driver": "mysql",
            "external_only": False,
            "drivers": [{"driver": "mysql", "default_port": 3306}, {"driver": "mariadb", "default_port": 3306}],
            "database_required": True,
        }
    ]
    entry = service_install_fields(variables, tmp_path)["service_install"]
    assert entry["database_options"] == options

    blocked = deepcopy(variables)
    blocked["name"] = "vaultwarden"
    assert service_external_database_options(blocked) == []


def test_v3_external_database_odoo_style_accepts_optional_database_name(tmp_path):
    variables = _v3_external_package(
        tmp_path,
        name="odoo",
        service="postgresql",
        driver="postgresql",
        drivers=("postgresql",),
        bindings=[
            {"name": "HOST", "value": "{host}"},
            {"name": "PORT", "value": "{port}"},
            {"name": "USER", "value": "{user}"},
            {"name": "PASSWORD", "value": "{password}"},
        ],
    )
    assert service_external_database_options(variables)[0]["database_required"] is False
    request = appInstall(
        app_name="odoo",
        app_id="odooext",
        proxy_enabled=False,
        domain_names=["127.0.0.1"],
        edition={"dist": "community", "version": "1.0"},
        settings={},
        external_databases={
            "postgresql": ExternalDatabaseConfig(
                driver="postgresql",
                host="db.example.test",
                port=5432,
                user="odoo",
                password="p",
            )
        },
    )
    runtime = {}
    rendered = prepare_service_package(str(tmp_path), request, request.app_id, runtime=runtime)
    assert set(rendered["services"]) == {"app"}
    assert "postgresql_data" not in (rendered.get("volumes") or {})
    assert "depends_on" not in rendered["services"]["app"]
    assert runtime["environment"]["HOST"] == "db.example.test"
    assert runtime["environment"]["PORT"] == "5432"
    assert runtime["environment"]["USER"] == "odoo"
    assert runtime["environment"]["PASSWORD"] == "p"


def test_v3_external_database_selection_prunes_bundled_service_and_named_volume(tmp_path):
    variables = _v3_external_package(tmp_path)
    assert service_external_database_options(variables)[0]["service"] == "mysql"
    request = appInstall(
        app_name="wordpress",
        app_id="wpext",
        proxy_enabled=False,
        domain_names=["127.0.0.1"],
        edition={"dist": "community", "version": "1.0"},
        settings={},
        external_databases={
            "mysql": ExternalDatabaseConfig(
                driver="mariadb",
                host="2001:db8::2",
                port=3307,
                database="wordpress_ext",
                user="wp_user",
                password="secret@:/",
            )
        },
    )
    runtime = {}
    rendered = prepare_service_package(str(tmp_path), request, request.app_id, runtime=runtime)
    assert set(rendered["services"]) == {"app"}
    assert "depends_on" not in rendered["services"]["app"]
    assert rendered.get("volumes") is None
    assert runtime["environment"]["APP_DB_HOST"] == "2001:db8::2:3307"
    assert runtime["environment"]["APP_DB_NAME"] == "wordpress_ext"
    assert runtime["environment"]["APP_DB_USER"] == "wp_user"
    assert runtime["environment"]["APP_DB_PASSWORD"] == "secret@:/"


def test_v3_external_database_requires_whitelist_and_declared_driver(tmp_path):
    _v3_external_package(tmp_path)
    rejected = appInstall(
        app_name="vaultwarden",
        app_id="vwext",
        proxy_enabled=False,
        domain_names=["127.0.0.1"],
        edition={"dist": "community", "version": "1.0"},
        settings={},
        external_databases={
            "mysql": ExternalDatabaseConfig(
                driver="mysql",
                host="db.example.test",
                port=3306,
                database="app",
                user="u",
                password="p",
            )
        },
    )
    with pytest.raises(CustomException):
        prepare_service_package(str(tmp_path), rejected, rejected.app_id)

    unsupported_driver = rejected.model_copy(
        update={
            "app_name": "wordpress",
            "app_id": "wpext",
            "external_databases": {
                "mysql": ExternalDatabaseConfig(
                    driver="postgresql",
                    host="db.example.test",
                    port=5432,
                    database="app",
                    user="u",
                    password="p",
                )
            },
        }
    )
    with pytest.raises(CustomException):
        prepare_service_package(str(tmp_path), unsupported_driver, unsupported_driver.app_id)


def test_placeholder_port_is_configurable_and_keeps_container_port_in_sync(tmp_path):
    variables = {
        "name": "jitsi",
        "edition": [{"dist": "community", "version": ["1.0"]}],
        "services": {
            "web": {
                "scope": "public",
                "image": {"tagFrom": "edition"},
                "ports": [
                    {
                        "port": 8443,
                        "usage": "web-access",
                        "public": True,
                        "endpoints": [{"roles": ["web"], "scheme": "https", "path": "/"}],
                    }
                ],
            },
            "jvb": {
                "scope": "public",
                "image": {"tagFrom": "edition"},
                "ports": [{"port": "${JVB_PORT}", "usage": "conference-media", "protocol": "udp", "public": True}],
            },
        },
    }
    compose = {
        "services": {
            "web": {"image": "jitsi/web:1.0", "ports": ["8443:8443"]},
            "jvb": {
                "image": "jitsi/jvb:1.0",
                "ports": ["${JVB_PORT}:${JVB_PORT}/udp"],
                "environment": ["JVB_PORT=${JVB_PORT}"],
            },
        },
    }
    (tmp_path / "variables.json").write_text(json.dumps(variables), encoding="utf-8")
    (tmp_path / "docker-compose.yml").write_text(yaml.safe_dump(compose), encoding="utf-8")
    (tmp_path / ".env").write_text("JVB_PORT=10000\n", encoding="utf-8")
    request = appInstall(
        app_name="jitsi",
        app_id="jitsidemo",
        proxy_enabled=True,
        domain_names=["jitsi.example.com"],
        edition={"dist": "community", "version": "1.0"},
        settings={"W9_jvb_10000_udp_PORT_SET": "9008"},
    )
    runtime = {}
    rendered = prepare_service_package(str(tmp_path), request, request.app_id, runtime=runtime)

    assert runtime["environment"]["JVB_PORT"] == "9008"
    assert rendered["services"]["jvb"]["ports"] == ["9008:9008/udp"]
    assert service_install_fields(variables, tmp_path)["service_install"]["ports"]
    port_rows = service_install_fields(variables, tmp_path)["service_install"]["ports"]
    jvb = next(row for row in port_rows if row["service"] == "jvb")
    assert (jvb["container_port"], jvb["protocol"], jvb["public"]) == (10000, "udp", True)
