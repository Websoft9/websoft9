"""One formatting path for every Compose write.

Installed stacks are edited by the installer, the port editor and the domain
flows. They all share the same layout rules here so a saved file keeps its
comments, quotes and blank lines instead of drifting between operations.
"""

from __future__ import annotations

from collections.abc import Mapping
from io import StringIO

import yaml
from ruamel.yaml import YAML
from yaml.nodes import MappingNode

SERVICE_KEY_PREFIX = ("image", "container_name", "ports")


def compose_yaml() -> YAML:
    """Return the round-trip YAML codec used for repository Compose files."""
    codec = YAML()
    codec.preserve_quotes = True
    # Long command lines in templates must never be folded by a save.
    codec.width = 4096
    codec.indent(mapping=2, sequence=4, offset=2)
    return codec


def load_compose_document(content: str):
    return compose_yaml().load(content)


def _canonical_service_keys(definition: Mapping) -> None:
    if not hasattr(definition, "insert") or not hasattr(definition, "pop"):
        return
    ordered = []
    for key in SERVICE_KEY_PREFIX:
        if key in definition:
            ordered.append((key, definition.pop(key)))
    for index, (key, value) in enumerate(ordered):
        definition.insert(index, key, value)


def normalize_compose_layout(text: str) -> str:
    """Keep one blank line between top-level sections and between services."""
    document = yaml.compose(text, Loader=yaml.SafeLoader)
    if not isinstance(document, MappingNode):
        return text.rstrip("\n") + "\n" if text else ""
    separators: set[int] = set()
    for index, (key_node, value_node) in enumerate(document.value):
        if index > 0:
            separators.add(key_node.start_mark.line)
        if key_node.value == "services" and isinstance(value_node, MappingNode):
            for service_index, (service_key, _) in enumerate(value_node.value):
                if service_index > 0:
                    separators.add(service_key.start_mark.line)
    result: list[str] = []
    for index, line in enumerate(text.splitlines()):
        if index in separators:
            while result and not result[-1].strip():
                result.pop()
            if result:
                result.append("")
        result.append(line)
    return "\n".join(result).rstrip("\n") + "\n"


def format_compose_document(document) -> str:
    services = document.get("services") if isinstance(document, Mapping) else None
    if isinstance(services, Mapping):
        for definition in services.values():
            if isinstance(definition, Mapping):
                _canonical_service_keys(definition)
    stream = StringIO()
    compose_yaml().dump(document, stream)
    return normalize_compose_layout(stream.getvalue())


def format_compose_text(content: str) -> str:
    return format_compose_document(load_compose_document(content) or {})
