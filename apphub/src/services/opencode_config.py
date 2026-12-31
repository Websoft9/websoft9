from __future__ import annotations

import contextlib
import json
import os
import pwd
import uuid
from pathlib import Path
from typing import Any, Optional

from src.services.sqlite_store import resolve_data_root

CUSTOM_PROVIDER_ID = "custom"
CUSTOM_PROVIDER_PREFIX = "custom-"
DEFAULT_OPENCODE_TEMPLATE = "/websoft9/opencode/opencode.json"
DEFAULT_MODEL_LIMIT = {"context": 32000, "output": 4096}
CUSTOM_PROVIDER_PROTOCOLS = {
    "openai-compatible": "@opencode/ai/providers/openai-compatible",
    "openai-responses": "@opencode/ai/providers/openai-compatible-responses",
    "anthropic-compatible": "@opencode/ai/providers/anthropic-compatible",
}
CUSTOM_PROVIDER_PACKAGE_TO_PROTOCOL = {package: protocol for protocol, package in CUSTOM_PROVIDER_PROTOCOLS.items()}


def _positive_int(value: Any, default: int) -> int:
    try:
        numeric = int(value)
    except (TypeError, ValueError):
        return default
    return numeric if numeric > 0 else default


class OpenCodeConfigError(Exception):
    pass


def _chown_opencode(path: Path) -> None:
    try:
        account = pwd.getpwnam("opencode")
    except KeyError:
        return
    with contextlib.suppress(OSError):
        os.chown(path, account.pw_uid, account.pw_gid)


class OpenCodeConfigManager:
    """Manages the small custom-provider section of the OpenCode config file.

    The static agent, permissions and skills live in the image template. The
    custom provider definition is kept in OpenCode's config directory while its
    API key is stored through OpenCode's credential API.
    """

    def __init__(
        self,
        *,
        config_path: Optional[str | Path] = None,
        template_path: Optional[str | Path] = None,
    ):
        data_root = resolve_data_root()
        opencode_data_dir = Path(os.getenv("WEBSOFT9_OPENCODE_DATA_DIR") or data_root / "opencode")
        self.config_path = Path(
            config_path
            or os.getenv("WEBSOFT9_OPENCODE_CONFIG_PATH")
            or opencode_data_dir / "config" / "opencode" / "opencode.json"
        )
        self.template_path = Path(template_path or os.getenv("WEBSOFT9_OPENCODE_CONFIG_TEMPLATE") or DEFAULT_OPENCODE_TEMPLATE)

    def _read_json(self, path: Path) -> dict[str, Any]:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise OpenCodeConfigError(f"Unable to read OpenCode config: {path}") from exc
        if not isinstance(payload, dict):
            raise OpenCodeConfigError("OpenCode config must be a JSON object")
        return payload

    def _write_config(self, config: dict[str, Any]) -> None:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        opencode_dir = self.config_path.parent
        os.chmod(opencode_dir, 0o700)
        _chown_opencode(opencode_dir)
        temporary = self.config_path.with_name(f".{self.config_path.name}.tmp")
        temporary.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.chmod(temporary, 0o600)
        _chown_opencode(temporary)
        os.replace(temporary, self.config_path)

    def read_config(self) -> dict[str, Any]:
        if self.config_path.is_file():
            return self._read_json(self.config_path)
        if not self.template_path.is_file():
            raise OpenCodeConfigError("OpenCode config template is unavailable")
        config = self._read_json(self.template_path)
        self._write_config(config)
        return config

    @staticmethod
    def is_custom_provider_id(provider_id: str) -> bool:
        return provider_id == CUSTOM_PROVIDER_ID or provider_id.startswith(CUSTOM_PROVIDER_PREFIX)

    def _parse_custom_provider(self, provider_id: str, provider: Any) -> Optional[dict[str, Any]]:
        if not isinstance(provider, dict):
            return None
        package = str(provider.get("package") or "").strip()
        protocol = CUSTOM_PROVIDER_PACKAGE_TO_PROTOCOL.get(package)
        if protocol is None:
            return None
        raw_settings = provider.get("settings")
        settings: dict[str, Any] = raw_settings if isinstance(raw_settings, dict) else {}
        raw_models_value = provider.get("models")
        raw_models: dict[str, Any] = raw_models_value if isinstance(raw_models_value, dict) else {}
        models: list[dict[str, Any]] = []
        for raw_id, raw_config in raw_models.items():
            model_id = str(raw_id or "").strip()
            if not model_id:
                continue
            model_config: dict[str, Any] = raw_config if isinstance(raw_config, dict) else {}
            raw_limit = model_config.get("limit")
            limit: dict[str, Any] = raw_limit if isinstance(raw_limit, dict) else {}
            models.append(
                {
                    "id": model_id,
                    "name": str(model_config.get("name") or model_id),
                    "context": _positive_int(limit.get("context"), DEFAULT_MODEL_LIMIT["context"]),
                    "output": _positive_int(limit.get("output"), DEFAULT_MODEL_LIMIT["output"]),
                }
            )
        return {
            "id": provider_id,
            "name": str(provider.get("name") or provider_id),
            "protocol": protocol,
            "base_url": str(settings.get("baseURL") or ""),
            "models": models,
        }

    def list_custom_providers(self) -> list[dict[str, Any]]:
        config = self.read_config()
        providers = config.get("providers")
        if not isinstance(providers, dict):
            return []
        result: list[dict[str, Any]] = []
        for provider_id, provider in providers.items():
            if not isinstance(provider_id, str) or not self.is_custom_provider_id(provider_id):
                continue
            parsed = self._parse_custom_provider(provider_id, provider)
            if parsed is not None:
                result.append(parsed)
        result.sort(key=lambda item: str(item.get("name") or item.get("id") or "").lower())
        return result

    def get_custom_provider(self, provider_id: str = CUSTOM_PROVIDER_ID) -> Optional[dict[str, Any]]:
        config = self.read_config()
        providers = config.get("providers")
        if not isinstance(providers, dict):
            return None
        return self._parse_custom_provider(provider_id, providers.get(provider_id))

    def ensure_platform_config(self) -> bool:
        """Apply the platform-managed MCP, prompts and permissions to runtime config.

        Existing skill visibility choices are preserved; all other platform
        capabilities (MCP server, system prompt, step limit and MCP permissions)
        are synchronized from the image template so upgrades pick them up.
        """
        if not self.template_path.is_file():
            return False
        try:
            template = self._read_json(self.template_path)
        except OpenCodeConfigError:
            return False
        config = self.read_config()
        before = json.dumps(config, sort_keys=True, ensure_ascii=False)

        raw_template_mcp = template.get("mcp")
        template_mcp: dict[str, Any] = raw_template_mcp if isinstance(raw_template_mcp, dict) else {}
        raw_template_servers = template_mcp.get("servers")
        template_servers: dict[str, Any] = raw_template_servers if isinstance(raw_template_servers, dict) else {}
        has_platform_mcp = "websoft9" in template_servers
        if isinstance(raw_template_mcp, dict):
            config["mcp"] = template_mcp
        template_permissions = template.get("permissions")
        if isinstance(template_permissions, list) and template_permissions:
            config["permissions"] = template_permissions
        for key in ("skills", "default_agent"):
            if key in template and not config.get(key):
                config[key] = template[key]

        raw_template_agents = template.get("agents")
        template_agents: dict[str, Any] = raw_template_agents if isinstance(raw_template_agents, dict) else {}
        agents = config.get("agents")
        if not isinstance(agents, dict):
            agents = {}
            config["agents"] = agents
        for agent_id in ("websoft9", "opencode"):
            template_agent = template_agents.get(agent_id)
            if not isinstance(template_agent, dict):
                continue
            current = agents.get(agent_id)
            if not isinstance(current, dict):
                current = dict(template_agent)
                agents[agent_id] = current
                continue
            for field in ("description", "mode", "system", "steps"):
                if field in template_agent:
                    current[field] = template_agent[field]
            if not has_platform_mcp:
                continue
            raw_permissions = current.get("permissions")
            permissions = (
                [dict(item) for item in raw_permissions if isinstance(item, dict)] if isinstance(raw_permissions, list) else []
            )
            permissions = [item for item in permissions if not str(item.get("action") or "").startswith("websoft9_")]
            template_permissions = template_agent.get("permissions")
            existing_skill_resources = {
                str(item.get("resource") or "")
                for item in permissions
                if item.get("action") == "skill" and item.get("resource") not in (None, "", "*")
            }
            template_skill_rules = (
                [
                    dict(item)
                    for item in template_permissions
                    if isinstance(item, dict) and item.get("action") == "skill" and item.get("resource") not in (None, "", "*")
                ]
                if isinstance(template_permissions, list)
                else []
            )
            for rule in template_skill_rules:
                resource = str(rule.get("resource") or "")
                if resource and resource not in existing_skill_resources:
                    permissions.append(rule)
                    existing_skill_resources.add(resource)
            template_platform_rules = (
                [
                    dict(item)
                    for item in template_permissions
                    if isinstance(item, dict) and str(item.get("action") or "").startswith("websoft9_")
                ]
                if isinstance(template_permissions, list)
                else []
            )
            if not template_platform_rules:
                template_platform_rules = [
                    {
                        "action": "websoft9_*",
                        "resource": "*",
                        "effect": "allow",
                    }
                ]
            permissions.extend(template_platform_rules)
            current["permissions"] = permissions

        after = json.dumps(config, sort_keys=True, ensure_ascii=False)
        if after == before:
            return False
        self._write_config(config)
        return True

    def ensure_agent_from_template(self, agent_id: str) -> bool:
        """Ensure a built-in agent exists in the runtime OpenCode config."""
        config = self.read_config()
        agents = config.get("agents")
        if isinstance(agents, dict) and isinstance(agents.get(agent_id), dict):
            return False
        if not self.template_path.is_file():
            return False
        try:
            template = self._read_json(self.template_path)
        except OpenCodeConfigError:
            return False
        template_agents = template.get("agents")
        if not isinstance(template_agents, dict) or not isinstance(template_agents.get(agent_id), dict):
            return False
        if not isinstance(agents, dict):
            agents = {}
            config["agents"] = agents
        agents[agent_id] = template_agents[agent_id]
        self._write_config(config)
        return True

    def set_agent_skill_enabled(self, agent_id: str, skill_id: str, enabled: bool) -> None:
        """Allow or deny one skill for an agent in the runtime OpenCode config."""
        normalized_agent = str(agent_id or "").strip()
        normalized_skill = str(skill_id or "").strip()
        if not normalized_agent or not normalized_skill:
            raise OpenCodeConfigError("Invalid agent or skill")
        config = self.read_config()
        agents = config.get("agents")
        if not isinstance(agents, dict) or not isinstance(agents.get(normalized_agent), dict):
            if not self.ensure_agent_from_template(normalized_agent):
                raise OpenCodeConfigError("Agent is not configured")
            config = self.read_config()
            agents = config.get("agents")
        agent = agents.get(normalized_agent) if isinstance(agents, dict) else None
        if not isinstance(agent, dict):
            raise OpenCodeConfigError("Agent is not configured")
        raw_permissions = agent.get("permissions")
        permissions = (
            [dict(item) for item in raw_permissions if isinstance(item, dict)] if isinstance(raw_permissions, list) else []
        )
        permissions = [
            item for item in permissions if not (item.get("action") == "skill" and item.get("resource") == normalized_skill)
        ]
        permissions.append(
            {
                "action": "skill",
                "resource": normalized_skill,
                "effect": "allow" if enabled else "deny",
            }
        )
        agent["permissions"] = permissions
        self._write_config(config)

    def save_custom_provider(
        self,
        *,
        provider_id: Optional[str] = None,
        name: str,
        protocol: str,
        base_url: str,
        models: list[Any],
    ) -> dict[str, Any]:
        package = CUSTOM_PROVIDER_PROTOCOLS.get(protocol)
        if package is None:
            raise OpenCodeConfigError("Unsupported custom provider protocol")
        normalized_name = str(name or "").strip()
        normalized_url = str(base_url or "").strip().rstrip("/")
        if not normalized_name or not normalized_url:
            raise OpenCodeConfigError("Connection name and base URL are required")
        normalized_models: dict[str, dict[str, Any]] = {}
        for raw_model in models or []:
            if not isinstance(raw_model, dict):
                continue
            model_id = str(raw_model.get("id") or "").strip()
            if not model_id:
                raise OpenCodeConfigError("Model ID is required")
            if model_id in normalized_models:
                raise OpenCodeConfigError("Duplicate model ID")
            normalized_models[model_id] = {
                "name": str(raw_model.get("name") or "").strip() or model_id,
                "modelID": model_id,
                "capabilities": {"tools": True},
                "limit": {
                    "context": _positive_int(raw_model.get("context"), DEFAULT_MODEL_LIMIT["context"]),
                    "output": _positive_int(raw_model.get("output"), DEFAULT_MODEL_LIMIT["output"]),
                },
            }
        if not normalized_models:
            raise OpenCodeConfigError("At least one model is required")

        config = self.read_config()
        providers = config.get("providers")
        if not isinstance(providers, dict):
            providers = {}
            config["providers"] = providers
        if provider_id is None:
            for _ in range(10):
                candidate = f"{CUSTOM_PROVIDER_PREFIX}{uuid.uuid4().hex[:12]}"
                if candidate not in providers:
                    provider_id = candidate
                    break
            if provider_id is None:
                raise OpenCodeConfigError("Unable to allocate custom provider ID")
        else:
            provider_id = str(provider_id).strip()
            if not self.is_custom_provider_id(provider_id):
                raise OpenCodeConfigError("Invalid custom provider ID")
        providers[provider_id] = {
            "name": normalized_name,
            "package": package,
            "settings": {"baseURL": normalized_url},
            "models": normalized_models,
        }
        self._write_config(config)
        provider = self._parse_custom_provider(provider_id, providers[provider_id])
        if provider is None:
            raise OpenCodeConfigError("Custom provider was not saved")
        return provider

    def remove_custom_provider(self, provider_id: str = CUSTOM_PROVIDER_ID) -> bool:
        config = self.read_config()
        providers = config.get("providers")
        if not isinstance(providers, dict) or provider_id not in providers:
            return False
        providers.pop(provider_id, None)
        if not providers:
            config.pop("providers", None)
        self._write_config(config)
        return True


__all__ = [
    "CUSTOM_PROVIDER_ID",
    "CUSTOM_PROVIDER_PREFIX",
    "CUSTOM_PROVIDER_PROTOCOLS",
    "DEFAULT_MODEL_LIMIT",
    "OpenCodeConfigManager",
    "OpenCodeConfigError",
]
