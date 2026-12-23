import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.services.access_port_update import (
    PortChange,
    list_published_ports,
    rewrite_group_ports,
)

COMPOSE = """services:
  app:
    image: demo
    ports:
      - "9002:80"  # Web Console
      - "9003:443"
  db:
    image: mariadb
    ports:
      - "9004:3306"
"""


def test_rewrite_batch_moves_and_closes_ports():
    result = rewrite_group_ports(
        COMPOSE,
        [
            PortChange("app", 80, "tcp", 9100),
            PortChange("db", 3306, "tcp", None),
        ],
    )
    assert '"9100:80/tcp"' in result
    assert "9002:80" not in result
    assert "9004:3306" not in result
    # Other mappings of the same service and of other services stay untouched.
    assert '"9003:443"' in result
    assert "ports" not in result.split("db:", 1)[1]


def test_rewrite_batch_swaps_ports_without_duplicates():
    compose = """services:
  app:
    image: demo
    ports:
      - "9001:80/tcp"
      - "9002:443/tcp"
"""
    result = rewrite_group_ports(
        compose,
        [
            PortChange("app", 80, "tcp", 9002),
            PortChange("app", 443, "tcp", 9001),
        ],
    )
    assert '"9002:80/tcp"' in result
    assert '"9001:443/tcp"' in result
    assert list_published_ports(result) == [
        {"service": "app", "container_port": 80, "protocol": "tcp", "host_port": 9002},
        {"service": "app", "container_port": 443, "protocol": "tcp", "host_port": 9001},
    ]


def test_rewrite_adds_ports_block_when_service_publishes_nothing():
    compose = """services:
  app:
    image: demo
"""
    result = rewrite_group_ports(compose, [PortChange("app", 9000, "tcp", 9001)])
    assert '"9001:9000/tcp"' in result
    assert "ports:" in result


def test_rewrite_preserves_long_scalar_and_inserts_ports_after_service_name():
    compose = """services:
  mysql:
    image: mysql:8.4
    container_name: demo-mysql
    command: --character-set-server=utf8mb4 --collation-server=utf8mb4_unicode_ci --innodb_log_buffer_size=30M
    environment:
      MYSQL_DATABASE: wordpress

volumes:
  data:
"""
    result = rewrite_group_ports(compose, [PortChange("mysql", 3306, "tcp", 9003)])
    assert (
        "command: --character-set-server=utf8mb4 --collation-server=utf8mb4_unicode_ci --innodb_log_buffer_size=30M\n"
    ) in result
    assert ('container_name: demo-mysql\n    ports:\n      - "9003:3306/tcp"\n    command:') in result
    assert "\n\nvolumes:\n" in result


def test_rewrite_normalizes_ports_position_and_block_spacing():
    compose = """services:
  app:
    image: demo
    restart: unless-stopped
    ports:
      - "9002:80"
    environment:
      MODE: test
  db:
    image: mariadb
volumes:
  data:
"""
    result = rewrite_group_ports(compose, [PortChange("app", 80, "tcp", 9100)])
    assert (
        "  app:\n"
        "    image: demo\n"
        "    ports:\n"
        '      - "9100:80/tcp"\n'
        "    restart: unless-stopped\n"
        "    environment:\n"
        "      MODE: test\n"
    ) in result
    assert "\n\n  db:\n" in result
    assert "\n\nvolumes:\n" in result


def test_rewrite_drops_empty_ports_block():
    compose = """services:
  app:
    image: demo
    ports:
      - "9002:80"
"""
    result = rewrite_group_ports(compose, [PortChange("app", 80, "tcp", None)])
    assert "ports" not in result


def test_rewrite_skips_variable_mappings_of_other_ports():
    result = rewrite_group_ports(COMPOSE, [PortChange("db", 3306, "tcp", 9300)])
    assert '"9300:3306/tcp"' in result
    assert "9004" not in result


def test_rewrite_rejects_unknown_service():
    with pytest.raises(ValueError):
        rewrite_group_ports(COMPOSE, [PortChange("missing", 80, "tcp", 9100)])


def test_rewrite_rejects_duplicate_group_in_batch():
    with pytest.raises(ValueError):
        rewrite_group_ports(
            COMPOSE,
            [
                PortChange("app", 80, "tcp", 9100),
                PortChange("app", 80, "tcp", 9101),
            ],
        )


def test_rewrite_keeps_comments_of_other_entries():
    result = rewrite_group_ports(COMPOSE, [PortChange("app", 443, "tcp", None)])
    assert "9002:80" in result
    assert "Web Console" in result


def test_list_published_ports_reads_long_syntax():
    compose = """services:
  app:
    image: demo
    ports:
      - target: 80
        published: 9001
        protocol: tcp
      - "127.0.0.1:9002:443/udp"
      - "9000-9001:8000-8001"
"""
    assert list_published_ports(compose) == [
        {"service": "app", "container_port": 80, "protocol": "tcp", "host_port": 9001},
        {"service": "app", "container_port": 443, "protocol": "udp", "host_port": 9002},
    ]
