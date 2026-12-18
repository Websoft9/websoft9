import re
from io import StringIO

from dotenv.parser import parse_stream

from src.core.exception import CustomException


def format_env_assignment(key: str, value: str) -> str:
    escaped = (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("$", "$$")
        .replace("\r", "\\r")
        .replace("\n", "\\n")
        .replace("\t", "\\t")
    )
    return f'{key}="{escaped}"\n'


_COMPOSE_ENV_REFERENCE = re.compile(
    r"\$\{[A-Za-z_][A-Za-z0-9_]*(?::?[+\-?][^}]*)?\}|\$[A-Za-z_][A-Za-z0-9_]*"
)
_COMPOSE_ENV_REFERENCE_OR_DOLLAR = re.compile(
    r"\$\$|\$\{[A-Za-z_][A-Za-z0-9_]*(?::?[+\-?][^}]*)?\}|\$[A-Za-z_][A-Za-z0-9_]*"
)


def has_compose_env_reference(value: str) -> bool:
    return bool(_COMPOSE_ENV_REFERENCE.search(value or ""))


def quote_compose_interpolated_env_value(value: str) -> str:
    """Write a double-quoted value while keeping ``${VAR}`` for Compose interpolation."""
    parts: list[str] = []
    index = 0
    for match in _COMPOSE_ENV_REFERENCE_OR_DOLLAR.finditer(value):
        parts.append(value[index:match.start()].replace("$", "$$"))
        parts.append(match.group(0))
        index = match.end()
    parts.append(value[index:].replace("$", "$$"))
    escaped = "".join(parts)
    escaped = (
        escaped.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\r", "\\r")
        .replace("\n", "\\n")
        .replace("\t", "\\t")
    )
    return f'"{escaped}"'


def parse_env_values(content: str) -> dict[str, str]:
    values = {}
    for binding in parse_stream(StringIO(content)):
        if binding.error:
            raise CustomException(
                400,
                "Invalid Request",
                f"Invalid environment assignment at line {binding.original.line}.",
            )
        if binding.key is None or binding.value is None:
            continue
        value = binding.value
        raw_value = binding.original.string.partition("=")[2].lstrip()
        if raw_value.startswith("'"):
            quoted = re.match(r"'((?:\\.|[^'\\])*)'", raw_value, re.DOTALL)
            if quoted is None:
                raise CustomException(
                    400,
                    "Invalid Request",
                    f"Invalid environment assignment at line {binding.original.line}.",
                )
            # Compose preserves backslashes in single-quoted values.
            value = quoted.group(1).replace("\\'", "'")
        elif raw_value.startswith('"'):
            value = value.replace("$$", "$")
        values[binding.key] = value
    return values
