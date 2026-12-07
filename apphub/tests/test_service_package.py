import pytest
import yaml

from dotenv import dotenv_values

from src.services.service_package import render_caddy_package, render_wordpress_package, service_install_fields, service_preview_fields, write_wordpress_runtime


@pytest.mark.parametrize("host_port,domain,mysql_host_port", [(None, "wordpress.example.test", None), (19002, "", 19003)])
def test_wordpress_render_isolates_mysql_and_configures_access(host_port, domain, mysql_host_port, monkeypatch, tmp_path):
    monkeypatch.setenv("W9_NETWORK", "test-platform-network")
    variables = {"name": "wordpress", "services": {
        "wordpress": {"scope": "public", "image": {"tagFrom": "edition"}, "ports": [{
            "port": 80, "public": True,
            "bindings": [{"name": "WP_HOME", "value": "{url}"}, {"name": "WP_SITEURL", "value": "{url}"}],
            "endpoints": [
                {"roles": ["web"], "scheme": "http", "path": "/"},
                {"roles": ["admin"], "scheme": "http", "path": "/wp-admin"},
            ],
        }]},
        "mysql": {"scope": "internal", "providers": [{"type": "internal", "driver": "mysql"}], "bindings": [
            {"name": f"WORDPRESS_DB_{name}", "value": value} for name, value in
            [("HOST", "{host}:{port}"), ("NAME", "{database}"), ("USER", "{user}"), ("PASSWORD", "{password}")]
        ]},
    }}
    compose = {"services": {
        "wordpress": {"image": "wordpress:7.1", "ports": ["9001:80"], "depends_on": ["mysql"], "env_file": ".env"},
        "mysql": {"image": "mysql:8.4", "environment": {
            "MYSQL_DATABASE": "site", "MYSQL_USER": "site_user", "MYSQL_PASSWORD": "template-password",
        }},
    }}
    (tmp_path / "docker-compose.yml").write_text(yaml.safe_dump(compose))
    ports = service_install_fields(variables, tmp_path)["service_install"]["ports"]
    assert [endpoint["roles"] for endpoint in ports[0]["endpoints"]] == [["web"], ["admin"]]
    assert (ports[1]["scope"], ports[1]["container_port"], ports[1]["endpoints"]) == ("internal", 3306, [])
    rendered = render_wordpress_package(variables, compose, app_id="wordpress_test", version="7.1",
                                        host_port=host_port, domain=domain, mysql_host_port=mysql_host_port)
    web, database = (rendered["services"][name] for name in ("wordpress", "mysql"))
    assert web["container_name"] == "wordpress_test"
    assert web.get("ports") == (["19002:80"] if host_port else None)
    assert web["networks"] == ["gateway", "database"]
    assert web["environment"]["WP_HOME"] == web["environment"]["WP_SITEURL"] == domain
    assert "env_file" not in web
    assert database["networks"] == ["database"]
    assert database.get("ports") == (["19003:3306"] if mysql_host_port else None)
    assert rendered["networks"]["database"] == {"internal": mysql_host_port is None}
    password = database["environment"]["MYSQL_PASSWORD"]
    assert password == web["environment"]["WORDPRESS_DB_PASSWORD"]
    assert password != "template-password" and password != database["environment"]["MYSQL_ROOT_PASSWORD"]
    assert compose["services"]["mysql"]["environment"]["MYSQL_PASSWORD"] == "template-password"
    write_wordpress_runtime(str(tmp_path), rendered)
    runtime = yaml.safe_load((tmp_path / "docker-compose.yml").read_text())
    assert runtime["services"]["wordpress"]["env_file"] == ".env"
    assert "environment" not in runtime["services"]["wordpress"]
    env = dotenv_values(tmp_path / ".env")
    assert env == web["environment"]
    assert env["WORDPRESS_DB_NAME"] == "site"
    assert env["WORDPRESS_DB_USER"] == "site_user"
    assert not any(key.startswith("W9_") for key in env)


@pytest.fixture
def caddy_package():
    return {"name": "caddy", "services": {"caddy": {
        "scope": "public", "image": {"tagFrom": "edition"},
        "ports": [{"port": 80, "public": True,
                   "endpoints": [{"roles": ["gateway"], "scheme": "http", "path": "/"}]}],
    }}}, {"services": {"caddy": {"image": "caddy:2.11", "ports": ["9001:80"], "env_file": [".env"]}}}


@pytest.mark.parametrize("host_port", [None, 19001])
def test_caddy_render_joins_gateway_network_and_only_publishes_requested_port(caddy_package, host_port, monkeypatch):
    monkeypatch.setenv("W9_NETWORK", "test-platform-network")
    variables, compose = caddy_package
    rendered = render_caddy_package(variables, compose, app_id="caddy-test", version="latest", host_port=host_port)

    service = rendered["services"]["caddy"]
    assert service["image"] == "caddy:latest"
    assert service["container_name"] == "caddy-test"
    assert service.get("ports") == (["19001:80"] if host_port else None)
    assert rendered["networks"] == {"default": {"name": "test-platform-network", "external": True}}
    assert compose["services"]["caddy"]["ports"] == ["9001:80"]


def test_install_fields_distinguish_supported_packages_from_legacy(caddy_package, tmp_path):
    variables, compose = caddy_package
    (tmp_path / "docker-compose.yml").write_text(yaml.safe_dump(compose))
    assert service_install_fields(variables, tmp_path) == {"service_install": {
        "service": "caddy", "container_port": 80, "protocol": "tcp", "role": "gateway",
    }}
    assert service_install_fields({"access": []}, tmp_path) == {"service_install": None}
    assert service_install_fields({"access": {}}, tmp_path) == {}


def test_caddy_render_rejects_an_additional_service(caddy_package):
    variables, compose = caddy_package
    compose["services"]["other"] = {"image": "alpine"}
    with pytest.raises(ValueError, match="Compose services"):
        render_caddy_package(variables, compose, app_id="caddy-test", version="2.11", host_port=None)


def test_http_service_with_no_host_port_can_use_a_domain():
    variables = {"services": {"caddy": {"scope": "public", "ports": [
        {"port": 80, "public": False, "requireHttps": True,
         "endpoints": [{"scheme": "http", "path": "/"}]},
    ]}}}

    assert service_preview_fields(variables) == {"is_web_app": True, "default_scheme": "https"}


def test_no_port_service_is_not_a_web_app():
    assert service_preview_fields({"services": {"ffmpeg": {"scope": "none"}}}) == {
        "is_web_app": False, "default_scheme": "http",
    }


def test_legacy_metadata_is_left_to_existing_consumers():
    assert service_preview_fields({"access": {"defaultScheme": "https"}}) == {}


@pytest.mark.parametrize("variables", [
    {"services": []},
    {"services": {"caddy": {"scope": "public"}}, "access": []},
    {"services": {"caddy": {"scope": "public", "ports": [
        {"port": 80, "public": True, "endpoints": [{"scheme": "http"}]},
    ]}}},
])
def test_invalid_services_cannot_fall_back_to_legacy(variables):
    with pytest.raises(ValueError):
        service_preview_fields(variables)