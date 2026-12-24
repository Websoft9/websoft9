from __future__ import annotations

import json
import os
import pwd
from pathlib import Path
from typing import Any, Optional

from src.services.sqlite_store import resolve_data_root

CUSTOM_PROVIDER_ID = "custom"
DEFAULT_OPENCODE_TEMPLATE = "/websoft9/opencode/opencode.json"
DEFAULT_MODEL_LIMIT = {"context": 32000, "output": 4096}


class OpenCodeConfigError(Exception):
    pass


def _chown_opencode(path: Path) -> None:
    try:
        account = pwd.getpwnam("opencode")
    except KeyError:
        return
    try:
        os.chown(path, account.pw_uid, account.pw_gid)
    except OSError:
        pass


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
        self.template_path = Path(
            template_path or os.getenv("WEBSOFT9_OPENCODE_CONFIG_TEMPLATE") or DEFAULT_OPENCODE_TEMPLATE
        )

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

    def get_custom_provider(self) -> Optional[dict[str, Any]]:
        config = self.read_config()
        providers = config.get("providers")
        if not isinstance(providers, dict):
            return None
        provider = providers.get(CUSTOM_PROVIDER_ID)
        if not isinstance(provider, dict):
            return None
        settings = provider.get("settings") if isinstance(provider.get("settings"), dict) else {}
        models = provider.get("models") if isinstance(provider.get("models"), dict) else {}
        model_id = next(iter(models.keys()), None)
        model_config = models.get(model_id) if isinstance(model_id, str) else {}
        model_name = model_config.get("name") if isinstance(model_config, dict) else None
        return {
            "provider_id": CUSTOM_PROVIDER_ID,
            "name": str(provider.get("name") or "Custom OpenAI Compatible"),
            "base_url": str(settings.get("baseURL") or ""),
            "model_id": model_id,
            "model_name": str(model_name or model_id or ""),
        }

    def set_custom_provider(
        self,
        *,
        base_url: str,
        model_id: str,
        model_name: Optional[str] = None,
    ) -> dict[str, Any]:
        config = self.read_config()
        providers = config.get("providers")
        if not isinstance(providers, dict):
            providers = {}
            config["providers"] = providers
        model_display_name = (model_name or model_id).strip()
        providers[CUSTOM_PROVIDER_ID] = {
            "name": "Custom OpenAI Compatible",
            "package": "@opencode/ai/providers/openai-compatible",
            "settings": {"baseURL": base_url},
            "models": {
                model_id: {
                    "name": model_display_name,
                    "modelID": model_id,
                    "capabilities": {"tools": True},
                    "limit": DEFAULT_MODEL_LIMIT,
                }
            },
        }
        self._write_config(config)
        provider = self.get_custom_provider()
        if provider is None:
            raise OpenCodeConfigError("Custom provider was not saved")
        return provider

    def remove_custom_provider(self) -> None:
        config = self.read_config()
        providers = config.get("providers")
        if not isinstance(providers, dict) or CUSTOM_PROVIDER_ID not in providers:
            return
        providers.pop(CUSTOM_PROVIDER_ID, None)
        if not providers:
            config.pop("providers", None)
        self._write_config(config)


__all__ = [
    "CUSTOM_PROVIDER_ID",
    "OpenCodeConfigManager",
    "OpenCodeConfigError",
]
