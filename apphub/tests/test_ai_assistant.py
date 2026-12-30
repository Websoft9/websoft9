from __future__ import annotations

import json

import pytest

from src.core.exception import CustomException
from src.services.ai_assistant import AiAssistantService
from src.services.ai_context import AiContextBuilder
from src.services.ai_store import AiStore
from src.services.opencode_config import OpenCodeConfigManager


class FakeStream:
    def __init__(self, events: list[dict]):
        raw = b"".join(f"data: {json.dumps(event)}\n\n".encode() for event in events)
        self._chunks = [raw[:13], raw[13:]]
        self.closed = False

    def iter_content(self, chunk_size=None):
        yield from self._chunks

    def close(self):
        self.closed = True


class FakeClient:
    def __init__(self):
        self.available = True
        self.models = [
            {
                "provider_id": "opencode",
                "id": "free-model",
                "name": "Free",
                "enabled": True,
                "variants": ["low", "high"],
                "default_variant": "high",
                "limit": {"context": 200000, "output": 32000},
                "capabilities": {"tools": True, "input": ["text", "image"], "output": ["text"], "temperature": True},
                "released_at": 1797206400000,
            },
            {
                "provider_id": "vendor",
                "id": "paid-model",
                "name": "Paid",
                "enabled": True,
                "variants": [],
                "default_variant": None,
                "limit": {"context": 128000, "output": 16000},
                "capabilities": {"tools": False, "input": ["text"], "output": ["text"], "temperature": False},
                "released_at": 1786579200000,
            },
        ]
        self.default_model = {"providerID": "opencode", "id": "free-model"}
        self.agents = [
            {
                "id": "websoft9",
                "name": "websoft9",
                "description": "Websoft9 read-only diagnostic assistant",
                "mode": "primary",
                "permissions": [
                    {"action": "*", "resource": "*", "effect": "deny"},
                    {"action": "skill", "resource": "websoft9", "effect": "allow"},
                    {"action": "skill", "resource": "appstore", "effect": "allow"},
                    {"action": "skill", "resource": "app-install", "effect": "allow"},
                    {"action": "skill", "resource": "myapps", "effect": "allow"},
                    {"action": "skill", "resource": "app-access", "effect": "allow"},
                ],
            },
            {
                "id": "opencode",
                "name": "OpenCode",
                "description": "OpenCode AI agent provided by Websoft9",
                "mode": "primary",
                "permissions": [
                    {"action": "*", "resource": "*", "effect": "deny"},
                    {"action": "skill", "resource": "websoft9", "effect": "allow"},
                    {"action": "skill", "resource": "appstore", "effect": "allow"},
                    {"action": "skill", "resource": "app-install", "effect": "allow"},
                    {"action": "skill", "resource": "myapps", "effect": "allow"},
                    {"action": "skill", "resource": "app-access", "effect": "allow"},
                ],
            },
        ]
        self.skills = [
            {"id": "browser", "name": "Browser", "description": "Browser skill"},
            {"id": "websoft9", "name": "Websoft9", "description": "Platform skill"},
            {"id": "appstore", "name": "App Store", "description": "App Store skill"},
            {"id": "app-install", "name": "App Install", "description": "App Install skill"},
            {"id": "myapps", "name": "My Apps", "description": "My Apps skill"},
            {"id": "app-access", "name": "App Access", "description": "App Access skill"},
        ]
        self.integrations = [
            {
                "id": "opencode",
                "name": "OpenCode",
                "methods": [
                    {"type": "key", "label": "API key"},
                    {"type": "oauth", "id": "device", "label": "OpenCode account", "form": []},
                    {"type": "env", "names": ["OPENCODE_API_KEY"]},
                ],
                "connections": [],
            },
            {
                "id": "vendor",
                "name": "Vendor",
                "methods": [{"type": "key"}],
                "connections": [],
            },
        ]
        self.credentials_list = [
            {"id": "cred_1", "integrationID": "opencode", "label": "Main", "active": True}
        ]
        self.messages: dict[str, list[dict]] = {}
        self.synthetic: list[str] = []
        self.prompts: list[str] = []
        self.prompt_files: list[list[dict] | None] = []
        self.credentials: dict[str, str] = {}
        self.key_connections: list[tuple[str, str, str | None]] = []
        self.deleted_credentials: list[str] = []
        self.activated_credentials: list[str] = []
        self.oauth_calls: list[tuple] = []
        self.cancelled_oauth: list[tuple[str, str]] = []
        self.completed_oauth: list[tuple[str, str, str | None]] = []
        self.external_calls: list[tuple] = []
        self.command_calls: list[tuple] = []
        self.cancelled_commands: list[tuple[str, str]] = []
        self.oauth_status = {"status": "pending", "time": {"created": 1, "expires": 2}}
        self.command_status = {"status": "complete", "time": {"created": 1, "expires": 2}}
        self.events: list[dict] = []
        self.interrupted: list[str] = []
        self.deleted: list[str] = []
        self.switched_models: list[tuple[str, dict]] = []
        self.reverted: list[tuple[str, str]] = []
        self.revert_cleared: list[str] = []
        self.created_sessions = 0
        self.created_models: list[dict] = []
        self.created_agents: list[str] = []
        self.reload_count = 0
        self.session_metadata: dict[str, dict] = {}
        self.session_permissions: dict[str, list[dict]] = {}
        self.permission_updates: list[tuple[str, list[dict] | None, dict | None]] = []
        self.pending_permissions: dict[str, list[dict]] = {}
        self.permission_replies: list[tuple[str, str, str, str | None]] = []

    def is_available(self):
        return self.available

    def list_models(self):
        return [dict(item) for item in self.models]

    def get_default_model(self):
        return dict(self.default_model) if self.default_model else None

    def list_providers(self):
        return [
            {"id": "opencode", "name": "OpenCode"},
            {"id": "vendor", "name": "Vendor"},
            {"id": "custom", "name": "Custom OpenAI Compatible"},
        ]

    def list_agents(self):
        return [dict(item) for item in self.agents]

    def list_skills(self):
        return [dict(item) for item in self.skills]

    def list_integrations(self):
        return [dict(item) for item in self.integrations]

    def get_integration(self, integration_id):
        return next((item for item in self.integrations if item.get("id") == integration_id), None)

    def list_credentials(self):
        return [dict(item) for item in self.credentials_list]

    def delete_credential(self, credential_id):
        self.deleted_credentials.append(credential_id)
        self.credentials_list = [item for item in self.credentials_list if item.get("id") != credential_id]
        for integration in self.integrations:
            integration["connections"] = [
                conn for conn in integration.get("connections", []) if conn.get("id") != credential_id
            ]

    def activate_credential(self, credential_id):
        self.activated_credentials.append(credential_id)
        for item in self.credentials_list:
            item["active"] = item.get("id") == credential_id

    def connect_integration_key(self, integration_id, *, key, answer=None, label=None):
        self.key_connections.append((integration_id, key, label))
        self.credentials[integration_id] = key
        connection = {
            "type": "credential",
            "id": f"cred_{integration_id}",
            "label": label or integration_id,
            "method": "key",
        }
        for integration in self.integrations:
            if integration.get("id") == integration_id:
                integration.setdefault("connections", []).append(connection)
        self.credentials_list.append(
            {
                "id": connection["id"],
                "integrationID": integration_id,
                "label": connection["label"],
                "active": True,
            }
        )
        return {}

    def connect_integration_oauth(self, integration_id, *, method_id, answer=None, label=None):
        self.oauth_calls.append(("start", integration_id, method_id, answer, label))
        return {
            "attemptID": "oauth_1",
            "url": "https://example.com/oauth",
            "instructions": "Sign in",
            "mode": "auto",
            "time": {"created": 1, "expires": 2},
        }

    def get_integration_oauth_attempt(self, integration_id, attempt_id):
        self.oauth_calls.append(("status", integration_id, attempt_id))
        return dict(self.oauth_status)

    def complete_integration_oauth(self, integration_id, attempt_id, *, code=None):
        self.completed_oauth.append((integration_id, attempt_id, code))

    def cancel_integration_oauth(self, integration_id, attempt_id):
        self.cancelled_oauth.append((integration_id, attempt_id))

    def connect_integration_external(self, integration_id, *, method_id, answer=None, label=None):
        self.external_calls.append((integration_id, method_id, answer, label))
        return {}

    def connect_integration_command(self, integration_id, *, method_id, label=None):
        self.command_calls.append(("start", integration_id, method_id, label))
        return {"attemptID": "cmd_1", "time": {"created": 1, "expires": 2}}

    def get_integration_command_attempt(self, integration_id, attempt_id):
        self.command_calls.append(("status", integration_id, attempt_id))
        return dict(self.command_status)

    def cancel_integration_command(self, integration_id, attempt_id):
        self.cancelled_commands.append((integration_id, attempt_id))

    def create_session(self, *, title, agent, model, metadata):
        self.created_sessions += 1
        self.created_models.append(dict(model))
        self.created_agents.append(agent)
        session_id = f"os_{self.created_sessions}"
        self.session_metadata[session_id] = metadata
        self.session_permissions[session_id] = []
        return {
            "id": session_id,
            "title": title,
            "agent": agent,
            "model": model,
            "metadata": metadata,
        }

    def get_session(self, session_id):
        return {
            "id": session_id,
            "metadata": self.session_metadata.get(session_id),
            "permissions": self.session_permissions.get(session_id),
        }

    def update_session_config(self, session_id, *, permissions=None, metadata=None):
        self.permission_updates.append((session_id, permissions, metadata))
        if permissions is not None:
            self.session_permissions[session_id] = [dict(item) for item in permissions]
        if metadata is not None:
            self.session_metadata[session_id] = dict(metadata)

    def list_session_permissions(self, session_id):
        return [dict(item) for item in self.pending_permissions.get(session_id, [])]

    def get_session_permission(self, session_id, request_id):
        return next(
            (
                dict(item)
                for item in self.pending_permissions.get(session_id, [])
                if item.get("id") == request_id
            ),
            None,
        )

    def reply_session_permission(self, session_id, request_id, decision, *, message=None):
        self.permission_replies.append((session_id, request_id, decision, message))
        self.pending_permissions[session_id] = [
            item for item in self.pending_permissions.get(session_id, []) if item.get("id") != request_id
        ]

    def delete_session(self, session_id):
        self.deleted.append(session_id)

    def list_messages(self, session_id):
        return self.messages.get(session_id, [])

    def send_synthetic(self, session_id, text, *, description):
        self.synthetic.append(text)

    def send_prompt(self, session_id, text, *, files=None):
        self.prompts.append(text)
        self.prompt_files.append(files)

    def switch_model(self, session_id, model):
        self.switched_models.append((session_id, model))

    def revert_stage(self, session_id, message_id):
        self.reverted.append((session_id, message_id))

    def revert_clear(self, session_id):
        self.revert_cleared.append(session_id)

    def interrupt(self, session_id):
        self.interrupted.append(session_id)

    def open_event_stream(self):
        return FakeStream(self.events)

    def reload_config(self):
        self.reload_count += 1
        if not any(item.get("id") == "custom" for item in self.integrations):
            self.integrations.append(
                {"id": "custom", "name": "Custom OpenAI Compatible", "methods": [{"type": "key"}], "connections": []}
            )
            if not any(item["provider_id"] == "custom" for item in self.models):
                self.models.append(
                    {"provider_id": "custom", "id": "mock-model", "name": "Custom", "enabled": True}
                )


class FakeContextBuilder:
    def __init__(self):
        self.calls: list[dict] = []

    def build(self, scope, *, app_id=None, endpoint_id=None, message="", query=None, locale=None):
        return {"scope": scope, "app": {"app_id": app_id, "endpoint_id": endpoint_id}}

    def build_chat_context(self, *, page_context=None, message="", query=None, locale=None):
        self.calls.append(
            {
                "page_context": page_context,
                "message": message,
                "query": query,
                "locale": locale,
            }
        )
        return {
            "current_page": page_context or {"page": "global"},
            "platform": {"product": {"version": "test"}},
            "installed_apps": {"apps": []},
            "appstore": {"catalog": []},
        }


class FakeConfigManager:
    def __init__(self, client=None):
        self.client = client
        self.custom_provider_removed = False
        self.providers: dict[str, dict] = {}
        self.skill_updates: list[tuple[str, str, bool]] = []

    @staticmethod
    def is_custom_provider_id(provider_id):
        return provider_id == "custom" or str(provider_id).startswith("custom-")

    def list_custom_providers(self):
        return list(self.providers.values())

    def get_custom_provider(self, provider_id="custom"):
        return self.providers.get(provider_id)

    def save_custom_provider(self, *, provider_id=None, name, protocol, base_url, models):
        saved_id = provider_id or "custom-test"
        self.providers[saved_id] = {
            "id": saved_id,
            "name": name,
            "protocol": protocol,
            "base_url": base_url,
            "models": models,
        }
        return self.providers[saved_id]

    def remove_custom_provider(self, provider_id="custom"):
        self.custom_provider_removed = True
        self.providers.pop(provider_id, None)
        return True

    def ensure_agent_from_template(self, agent_id):
        return False

    def set_agent_skill_enabled(self, agent_id, skill_id, enabled):
        self.skill_updates.append((agent_id, skill_id, enabled))
        if self.client is None:
            return
        for agent in self.client.agents:
            if agent.get("id") != agent_id:
                continue
            permissions = [
                item
                for item in agent.get("permissions") or []
                if not (item.get("action") == "skill" and item.get("resource") == skill_id)
            ]
            permissions.append(
                {
                    "action": "skill",
                    "resource": skill_id,
                    "effect": "allow" if enabled else "deny",
                }
            )
            agent["permissions"] = permissions
            break


def parse_sse(frame: str):
    event = None
    data = None
    for line in frame.splitlines():
        if line.startswith("event: "):
            event = line[7:]
        elif line.startswith("data: "):
            data = json.loads(line[6:])
    return event, data


def make_service(tmp_path, client=None, context_builder=None, config_manager=None):
    return AiAssistantService(
        store=AiStore(tmp_path / "ai.sqlite"),
        client=client or FakeClient(),
        context_builder=context_builder or FakeContextBuilder(),
        config_manager=config_manager or FakeConfigManager(),
    )


def test_models_payload_includes_opencode_default_model(tmp_path):
    client = FakeClient()
    service = make_service(tmp_path, client)

    payload = service.list_models()
    assert [
        {key: model[key] for key in ("provider_id", "id", "name", "enabled")}
        for model in payload["models"]
    ] == [
        {key: model[key] for key in ("provider_id", "id", "name", "enabled")}
        for model in client.models
    ]
    assert payload["models"][0]["provider_name"] == "OpenCode"
    assert payload["models"][0]["variants"] == ["low", "high"]
    assert payload["models"][0]["default_variant"] == "high"
    assert payload["models"][0]["limit"] == {"context": 200000, "output": 32000}
    assert payload["models"][0]["capabilities"]["input"] == ["text", "image"]
    assert payload["models"][0]["released_at"] == 1797206400000
    assert payload["models"][1]["variants"] == []
    assert payload["models"][1]["default_variant"] is None
    assert payload["models"][1]["limit"] == {"context": 128000, "output": 16000}
    assert payload["models"][1]["capabilities"]["input"] == ["text"]
    assert payload["default_model"] == {"provider_id": "opencode", "id": "free-model"}

    client.default_model = None
    assert service.list_models()["default_model"] is None


class PartialCatalogFakeClient(FakeClient):
    def __init__(self):
        super().__init__()
        self.catalog_reads = 0

    def reload_config(self):
        self.reload_count += 1
        self.catalog_reads = 0

    def list_models(self):
        self.catalog_reads += 1
        models = super().list_models()
        return models[:1] if self.catalog_reads <= 2 else models


def test_refresh_models_reloads_opencode_config(tmp_path, monkeypatch):
    monkeypatch.setattr("src.services.ai_assistant.time.sleep", lambda _delay: None)
    client = FakeClient()
    service = make_service(tmp_path, client)

    payload = service.refresh_models()

    assert client.reload_count >= 1
    assert [model["id"] for model in payload["models"]] == [
        "free-model",
        "paid-model",
        "mock-model",
    ]


def test_refresh_models_waits_for_full_catalog_after_reload(tmp_path, monkeypatch):
    monkeypatch.setattr("src.services.ai_assistant.time.sleep", lambda _delay: None)
    client = PartialCatalogFakeClient()
    service = make_service(tmp_path, client)

    payload = service.refresh_models()

    assert client.catalog_reads >= 3
    assert [model["id"] for model in payload["models"]] == ["free-model", "paid-model"]


def test_opencode_client_models_include_limit_fields(monkeypatch):
    from src.services.opencode_client import OpenCodeClient

    client = OpenCodeClient(base_url="http://opencode.invalid", password_file="/nonexistent")
    monkeypatch.setattr(
        client,
        "_json",
        lambda *args, **kwargs: {
            "data": [
                {
                    "id": "demo",
                    "providerID": "opencode",
                    "name": "Demo",
                    "cost": [{"input": 0, "output": 0}],
                    "limit": {"context": 1048576, "output": 32000},
                    "capabilities": {
                        "tools": True,
                        "input": ["text", "image"],
                        "output": ["text"],
                        "temperature": True,
                    },
                    "time": {"released": 1797206400000},
                }
            ]
        },
    )

    models = client.list_models()
    assert models[0]["free"] is True
    assert models[0]["released_at"] == 1797206400000
    assert models[0]["limit"] == {"context": 1048576, "output": 32000}
    assert models[0]["capabilities"] == {
        "tools": True,
        "input": ["text", "image"],
        "output": ["text"],
        "temperature": True,
    }


class BootCatalogFakeClient(FakeClient):
    def __init__(self):
        super().__init__()
        self.model_boot_empty = 1
        self.integration_boot_empty = 1

    def list_models(self):
        if self.model_boot_empty > 0:
            self.model_boot_empty -= 1
            return []
        return super().list_models()

    def list_integrations(self):
        if self.integration_boot_empty > 0:
            self.integration_boot_empty -= 1
            return []
        return super().list_integrations()


def test_catalog_waits_for_opencode_lazy_boot(tmp_path, monkeypatch):
    monkeypatch.setattr("src.services.ai_assistant.time.sleep", lambda _: None)
    client = BootCatalogFakeClient()
    service = make_service(tmp_path, client)

    payload = service.list_models()
    assert [
        {key: model[key] for key in ("provider_id", "id", "name", "enabled")}
        for model in payload["models"]
    ] == [
        {key: model[key] for key in ("provider_id", "id", "name", "enabled")}
        for model in client.models
    ]
    assert client.model_boot_empty == 0

    integrations = service.list_integrations()
    assert any(item["id"] == "opencode" for item in integrations)
    assert client.integration_boot_empty == 0


def test_agents_and_skills_expose_current_opencode_capability(tmp_path):
    service = make_service(tmp_path)

    agents = service.list_agents()
    assert agents == [
        {
            "id": "opencode",
            "name": "OpenCode",
            "description": "OpenCode AI agent provided by Websoft9",
            "mode": "primary",
            "provider": "opencode",
            "provider_name": "Websoft9",
            "installed": True,
            "active": True,
            "builtin": True,
        }
    ]

    skills = service.list_skills()
    assert [item["id"] for item in skills] == [
        "websoft9",
        "appstore",
        "app-install",
        "myapps",
        "app-access",
    ]
    assert all(item["enabled"] for item in skills)
    assert all("description" in item for item in skills)


class TransientAgentsFakeClient(FakeClient):
    def __init__(self):
        super().__init__()
        self.missing_agent_polls = 2

    def list_agents(self):
        agents = super().list_agents()
        if self.missing_agent_polls > 0:
            self.missing_agent_polls -= 1
            return [item for item in agents if item.get("id") != "opencode"]
        return agents


def test_agents_wait_for_runtime_agent_after_catalog_boot(tmp_path, monkeypatch):
    client = TransientAgentsFakeClient()
    service = make_service(tmp_path, client)
    monkeypatch.setattr("src.services.ai_assistant.time.sleep", lambda _delay: None)

    agents = service.list_agents()
    assert [item["id"] for item in agents] == ["opencode"]
    assert client.reload_count >= 1


def test_sessions_are_isolated_while_models_and_skills_are_shared(tmp_path):
    client = FakeClient()
    config_manager = FakeConfigManager(client)
    service = make_service(tmp_path, client, config_manager=config_manager)

    ask_plan = service.prepare_chat("owner-1", {"scope": "global", "message": "ask"})
    agent_plan = service.prepare_chat(
        "owner-1",
        {"scope": "global", "agent_id": "opencode", "message": "agent"},
    )
    assert client.created_agents == ["websoft9", "opencode"]
    assert ask_plan["session"]["agent_id"] == "websoft9"
    assert agent_plan["session"]["agent_id"] == "opencode"
    assert [item["id"] for item in service.list_sessions("owner-1", agent_id="websoft9")] == [
        ask_plan["session"]["id"]
    ]
    assert [item["id"] for item in service.list_sessions("owner-1", agent_id="opencode")] == [
        agent_plan["session"]["id"]
    ]

    service.update_model_visibility(
        agent_id="websoft9",
        provider_id="opencode",
        model_id="free-model",
        enabled=False,
    )
    ask_models = {item["id"]: item["enabled"] for item in service.list_models("websoft9")["models"]}
    agent_models = {item["id"]: item["enabled"] for item in service.list_models("opencode")["models"]}
    assert ask_models["free-model"] is False
    assert agent_models["free-model"] is False

    opencode_skills = service.update_skill_visibility(
        agent_id="opencode",
        skill_id="appstore",
        enabled=False,
    )
    assert {item["id"]: item["enabled"] for item in opencode_skills}["appstore"] is False
    ask_skills = service.list_skills("websoft9")
    assert {item["id"]: item["enabled"] for item in ask_skills}["appstore"] is False
    assert config_manager.skill_updates == [
        ("websoft9", "appstore", False),
        ("opencode", "appstore", False),
    ]


def test_model_visibility_updates_single_model_and_provider(tmp_path):
    service = make_service(tmp_path)

    assert all(model["enabled"] for model in service.list_models()["models"])

    payload = service.update_model_visibility(provider_id="opencode", model_id="free-model", enabled=False)
    flags = {model["id"]: model["enabled"] for model in payload["models"]}
    assert flags == {"free-model": False, "paid-model": True}

    payload = service.update_model_visibility(provider_id="opencode", model_id=None, enabled=False)
    assert all(not model["enabled"] for model in payload["models"] if model["provider_id"] == "opencode")

    payload = service.update_model_visibility(provider_id="opencode", model_id=None, enabled=True)
    assert all(model["enabled"] for model in payload["models"] if model["provider_id"] == "opencode")


class TransientReloadFakeClient(FakeClient):
    def __init__(self):
        super().__init__()
        self.reload_missing_polls = 0

    def reload_config(self):
        super().reload_config()
        self.reload_missing_polls = 2

    def list_models(self):
        if self.reload_missing_polls > 0:
            self.reload_missing_polls -= 1
            return [item for item in self.models if item["provider_id"] != "opencode"]
        return super().list_models()


def test_delete_custom_provider_waits_for_reloaded_models(tmp_path):
    client = TransientReloadFakeClient()
    service = make_service(tmp_path, client)
    client.integrations.append(
        {"id": "custom", "name": "Custom", "methods": [{"type": "key"}], "connections": []}
    )
    client.connect_integration_key("custom", key="secret")

    assert service.delete_integration("custom") == {"ok": True}
    assert client.reload_missing_polls == 0
    providers = {model["provider_id"] for model in service.list_models()["models"]}
    assert {"opencode", "vendor"}.issubset(providers)
    assert "custom" not in providers


def test_delete_integration_removes_connections_and_custom_provider(tmp_path):
    client = FakeClient()
    config_manager = FakeConfigManager()
    service = make_service(tmp_path, client, config_manager=config_manager)
    client.connect_integration_key("opencode", key="secret")
    client.integrations.append(
        {"id": "custom", "name": "Custom", "methods": [{"type": "key"}], "connections": []}
    )
    client.connect_integration_key("custom", key="secret")

    assert service.delete_integration("opencode") == {"ok": True}
    assert "cred_opencode" in client.deleted_credentials
    assert not any(conn.get("id") == "cred_opencode" for conn in client.get_integration("opencode")["connections"])

    assert service.delete_integration("custom") == {"ok": True}
    assert "cred_custom" in client.deleted_credentials
    assert config_manager.custom_provider_removed is True
    assert client.reload_count == 1


def test_integration_connections_are_forwarded_to_opencode(tmp_path):
    client = FakeClient()
    service = make_service(tmp_path, client)

    integrations = service.list_integrations()
    opencode = next(item for item in integrations if item["id"] == "opencode")
    assert opencode["methods"][0]["type"] == "key"
    assert opencode["connections"] == []

    assert service.connect_integration_key("opencode", key="secret", answer={"region": "us"}, label="Main") == {"ok": True}
    assert client.key_connections == [("opencode", "secret", "Main")]
    integrations = service.list_integrations()
    opencode = next(item for item in integrations if item["id"] == "opencode")
    assert opencode["connections"][0]["id"] == "cred_opencode"
    assert opencode["connections"][0]["active"] is True

    attempt = service.connect_integration_oauth("opencode", method_id="device", answer={"server": "https://example.com"}, label="Account")
    assert attempt["attemptID"] == "oauth_1"
    assert attempt["url"] == "https://example.com/oauth"
    assert service.get_integration_oauth_attempt("opencode", "oauth_1")["status"] == "pending"
    assert service.complete_integration_oauth("opencode", "oauth_1", code="code-1") == {"ok": True}
    assert client.completed_oauth == [("opencode", "oauth_1", "code-1")]
    assert service.cancel_integration_oauth("opencode", "oauth_1") == {"ok": True}

    assert service.connect_integration_external("opencode", method_id="profile", answer={"profile": "dev"}) == {"ok": True}
    command = service.connect_integration_command("opencode", method_id="cmd")
    assert command["attemptID"] == "cmd_1"
    assert service.get_integration_command_attempt("opencode", "cmd_1")["status"] == "complete"
    assert service.cancel_integration_command("opencode", "cmd_1") == {"ok": True}

    assert service.activate_credential("cred_1") == {"ok": True}
    assert service.delete_credential("cred_1") == {"ok": True}
    assert client.activated_credentials == ["cred_1"]
    assert client.deleted_credentials == ["cred_1"]


def test_connect_integration_key_requires_key(tmp_path):
    service = make_service(tmp_path, FakeClient())
    with pytest.raises(CustomException) as exc_info:
        service.connect_integration_key("opencode", key="  ")
    assert exc_info.value.code == "AI_INVALID_REQUEST"


def test_chat_stream_injects_synthetic_context_and_keeps_ownership(tmp_path):
    client = FakeClient()
    service = make_service(tmp_path, client)

    plan = service.prepare_chat(
        "owner-1",
        {"scope": "myapps", "app_id": "demo-app", "endpoint_id": 1, "message": "Why failed?"},
    )
    session_id = plan["session"]["id"]
    opencode_session_id = plan["opencode_session_id"]
    client.events = [
        {
            "type": "session.text.delta",
            "data": {"sessionID": opencode_session_id, "delta": "hello "},
        },
        {
            "type": "session.text.delta",
            "data": {"sessionID": opencode_session_id, "delta": "world"},
        },
        {
            "type": "session.execution.succeeded",
            "data": {"sessionID": opencode_session_id},
        },
    ]

    frames = list(service.stream_chat(plan))
    events = [parse_sse(frame) for frame in frames]
    assert [event for event, _ in events] == ["session", "delta", "delta", "done"]
    assert "".join(data["text"] for event, data in events if event == "delta") == "hello world"
    assert client.synthetic and "<websoft9_context>" in client.synthetic[0]
    assert client.prompts == ["Why failed?"]

    client.messages[opencode_session_id] = [
        {
            "type": "assistant",
            "content": [{"type": "text", "text": "answer"}],
        },
        {"type": "synthetic", "text": client.synthetic[0]},
        {"type": "user", "text": "Why failed?"},
    ]
    history = service.get_messages("owner-1", session_id)
    assert history == [
        {"role": "user", "text": "Why failed?"},
        {"role": "assistant", "text": "answer"},
    ]
    with pytest.raises(CustomException) as exc_info:
        service.get_messages("owner-2", session_id)
    assert exc_info.value.status_code == 404
    assert service.list_sessions("owner-2") == []


def test_attachments_are_validated_forwarded_and_returned_as_metadata(tmp_path):
    client = FakeClient()
    service = make_service(tmp_path, client)
    data_url = "data:text/plain;base64,SGVsbG8="
    plan = service.prepare_chat(
        "owner-1",
        {
            "scope": "global",
            "message": "Read the file",
            "files": [{"uri": data_url, "name": "hello.txt", "description": "Greeting"}],
        },
    )
    assert plan["files"] == [{"uri": data_url, "name": "hello.txt", "description": "Greeting"}]
    client.events = [
        {"type": "session.text.delta", "data": {"sessionID": plan["opencode_session_id"], "delta": "ok"}},
        {"type": "session.execution.succeeded", "data": {"sessionID": plan["opencode_session_id"]}},
    ]
    list(service.stream_chat(plan))
    assert client.prompt_files == [[{"uri": data_url, "name": "hello.txt", "description": "Greeting"}]]

    client.messages[plan["opencode_session_id"]] = [
        {
            "id": "msg_a",
            "type": "assistant",
            "content": [{"type": "text", "text": "answer"}],
        },
        {
            "id": "msg_u",
            "type": "user",
            "text": "Read the file",
            "files": [{"name": "hello.txt", "mime": "text/plain", "data": "SGVsbG8=", "source": {"type": "inline"}}],
        },
    ]
    history = service.get_messages("owner-1", plan["session"]["id"])
    assert history[0] == {
        "role": "user",
        "text": "Read the file",
        "attachments": [{"name": "hello.txt", "mime": "text/plain"}],
    }
    regen = service.prepare_regenerate("owner-1", plan["session"]["id"])
    assert regen["files"] == [{"uri": "data:text/plain;base64,SGVsbG8=", "name": "hello.txt"}]

    with pytest.raises(CustomException) as exc_info:
        service.prepare_chat(
            "owner-1",
            {"scope": "global", "message": "bad", "files": [{"uri": "https://example.com/a.txt"}]},
        )
    assert exc_info.value.code == "AI_ATTACHMENT_INVALID"
    with pytest.raises(CustomException) as exc_info:
        service.prepare_chat(
            "owner-1",
            {
                "scope": "global",
                "message": "too many",
                "files": [{"uri": data_url}] * 6,
            },
        )
    assert exc_info.value.code == "AI_ATTACHMENT_INVALID"


def test_model_variant_is_forwarded_when_creating_switching_and_regenerating(tmp_path):
    client = FakeClient()
    service = make_service(tmp_path, client)

    first = service.prepare_chat(
        "owner-1",
        {
            "scope": "global",
            "message": "first",
            "provider_id": "opencode",
            "model_id": "free-model",
            "variant": "low",
        },
    )
    assert client.created_models[-1] == {
        "providerID": "opencode",
        "id": "free-model",
        "variant": "low",
    }

    service.prepare_chat(
        "owner-1",
        {
            "session_id": first["session"]["id"],
            "scope": "global",
            "message": "second",
            "provider_id": "deepseek",
            "model_id": "deepseek-flash",
            "variant": "none",
        },
    )
    assert client.switched_models[-1] == (
        first["opencode_session_id"],
        {"providerID": "deepseek", "id": "deepseek-flash", "variant": "none"},
    )

    client.messages[first["opencode_session_id"]] = [
        {"id": "msg_u1", "type": "user", "text": "second"},
    ]
    service.prepare_regenerate(
        "owner-1",
        first["session"]["id"],
        provider_id="deepseek",
        model_id="deepseek-flash",
        variant="max",
    )
    assert client.switched_models[-1] == (
        first["opencode_session_id"],
        {"providerID": "deepseek", "id": "deepseek-flash", "variant": "max"},
    )


def test_existing_session_switches_model_when_request_has_model(tmp_path):
    client = FakeClient()
    service = make_service(tmp_path, client)

    first = service.prepare_chat("owner-1", {"scope": "global", "message": "first"})
    assert client.switched_models == []

    service.prepare_chat(
        "owner-1",
        {
            "session_id": first["session"]["id"],
            "scope": "global",
            "message": "second",
            "provider_id": "vendor",
            "model_id": "paid-model",
        },
    )
    assert client.switched_models == [
        (first["opencode_session_id"], {"providerID": "vendor", "id": "paid-model"})
    ]


class CustomConfigAwareFakeClient(FakeClient):
    def __init__(self, config_manager):
        super().__init__()
        self.config_manager = config_manager

    def reload_config(self):
        self.reload_count += 1
        providers = self.config_manager.list_custom_providers()
        configured_ids = {provider["id"] for provider in providers}
        self.integrations = [
            item
            for item in self.integrations
            if not str(item.get("id") or "").startswith("custom-")
        ]
        self.models = [
            item
            for item in self.models
            if str(item.get("provider_id") or "") not in configured_ids
        ]
        for provider in providers:
            provider_id = provider["id"]
            if not any(item.get("id") == provider_id for item in self.integrations):
                self.integrations.append(
                    {
                        "id": provider_id,
                        "name": provider["name"],
                        "methods": [{"type": "key"}],
                        "connections": [],
                    }
                )
            for model in provider["models"]:
                self.models.append(
                    {
                        "provider_id": provider_id,
                        "id": model["id"],
                        "name": model["name"],
                        "enabled": True,
                    }
                )


def test_custom_providers_support_multiple_connections_protocols_and_models(tmp_path):
    template = {
        "$schema": "https://opencode.ai/config.json",
        "skills": ["/websoft9/opencode/skills"],
        "default_agent": "websoft9",
        "permissions": [{"action": "*", "resource": "*", "effect": "deny"}],
        "agents": {"websoft9": {"mode": "primary"}},
    }
    template_path = tmp_path / "opencode.template.json"
    template_path.write_text(json.dumps(template), encoding="utf-8")
    config_path = tmp_path / "config" / "opencode.json"
    config_manager = OpenCodeConfigManager(config_path=config_path, template_path=template_path)
    client = CustomConfigAwareFakeClient(config_manager)
    service = make_service(tmp_path, client, config_manager=config_manager)

    first = service.save_custom_provider(
        provider_id=None,
        name="Internal Anthropic",
        protocol="anthropic-compatible",
        base_url="http://127.0.0.1:4198/anthropic",
        models=[
            {"id": "claude-a", "name": "Claude A", "context": 200000, "output": 8192},
            {"id": "claude-b"},
        ],
        api_key="secret-key",
    )["provider"]
    assert first["id"].startswith("custom-")
    assert first["protocol"] == "anthropic-compatible"
    assert [model["id"] for model in first["models"]] == ["claude-a", "claude-b"]
    assert first["api_key_configured"] is True
    assert first["base_url"] == "http://127.0.0.1:4198/anthropic"
    assert "secret-key" not in json.dumps(first)
    config_text = config_path.read_text(encoding="utf-8")
    assert "secret-key" not in config_text
    assert "@opencode/ai/providers/anthropic-compatible" in config_text
    assert client.credentials[first["id"]] == "secret-key"
    assert client.key_connections == [(first["id"], "secret-key", "Internal Anthropic")]

    second = service.save_custom_provider(
        provider_id=None,
        name="Internal Responses",
        protocol="openai-responses",
        base_url="https://api.example.com/v1",
        models=[{"id": "resp-model"}],
        api_key="key-2",
    )["provider"]
    assert second["id"] != first["id"]
    assert second["protocol"] == "openai-responses"
    assert "@opencode/ai/providers/openai-compatible-responses" in config_path.read_text(encoding="utf-8")
    assert len(service.list_custom_providers()) == 2

    updated = service.save_custom_provider(
        provider_id=first["id"],
        name="Internal Anthropic v2",
        protocol="anthropic-compatible",
        base_url="http://127.0.0.1:4198/v2",
        models=[{"id": "claude-b", "name": "Claude B", "context": 100000, "output": 4096}],
        api_key=None,
    )["provider"]
    assert updated["name"] == "Internal Anthropic v2"
    assert [model["id"] for model in updated["models"]] == ["claude-b"]
    assert updated["api_key_configured"] is True

    assert service.delete_integration(first["id"]) == {"ok": True}
    remaining = service.list_custom_providers()
    assert [provider["id"] for provider in remaining] == [second["id"]]
    assert client.reload_count == 4


def test_myapps_list_scope_keeps_unscoped_and_app_sessions_separate(tmp_path):
    client = FakeClient()
    service = make_service(tmp_path, client)

    list_plan = service.prepare_chat("owner-1", {"scope": "myapps", "message": "Which apps need attention?"})
    assert list_plan["session"]["app_id"] is None
    assert list_plan["session"]["endpoint_id"] is None

    app_plan = service.prepare_chat(
        "owner-1",
        {"scope": "myapps", "app_id": "demo-app", "endpoint_id": 1, "message": "Why did it fail?"},
    )
    assert app_plan["session"]["app_id"] == "demo-app"

    unscoped = service.list_sessions("owner-1", scope="myapps")
    assert [item["id"] for item in unscoped] == [list_plan["session"]["id"]]
    scoped = service.list_sessions(
        "owner-1", scope="myapps", app_id="demo-app", endpoint_id=1
    )
    assert [item["id"] for item in scoped] == [app_plan["session"]["id"]]


def test_regenerate_reverts_last_user_turn_and_reuses_prompt(tmp_path):
    client = FakeClient()
    service = make_service(tmp_path, client)
    plan = service.prepare_chat("owner-1", {"scope": "global", "message": "latest question"})
    session_id = plan["session"]["id"]
    opencode_session_id = plan["opencode_session_id"]
    client.messages[opencode_session_id] = [
        {"id": "msg_a1", "type": "assistant", "content": [{"type": "text", "text": "old answer"}]},
        {"id": "msg_u1", "type": "user", "text": "latest question"},
        {"type": "synthetic", "text": "context"},
    ]

    regenerate_plan = service.prepare_regenerate(
        "owner-1",
        session_id,
        query="wordpress",
        locale="zh-CN",
        provider_id="vendor",
        model_id="paid-model",
    )
    assert regenerate_plan["message"] == "latest question"
    assert "<websoft9_context>" in regenerate_plan["context_text"]
    assert client.reverted == [(opencode_session_id, "msg_u1")]
    assert client.switched_models[-1] == (opencode_session_id, {"providerID": "vendor", "id": "paid-model"})

    client.events = [
        {
            "type": "session.text.delta",
            "data": {"sessionID": opencode_session_id, "delta": "new answer"},
        },
        {
            "type": "session.execution.succeeded",
            "data": {"sessionID": opencode_session_id},
        },
    ]
    events = [parse_sse(frame) for frame in service.stream_chat(regenerate_plan)]
    assert [event for event, _ in events] == ["session", "delta", "done"]
    assert events[1][1]["text"] == "new answer"
    assert client.revert_cleared == []
    assert client.prompt_files[-1] is None

    with pytest.raises(CustomException) as exc_info:
        service.prepare_regenerate("owner-2", session_id)
    assert exc_info.value.status_code == 404


def test_regenerate_without_user_message_is_rejected(tmp_path):
    client = FakeClient()
    service = make_service(tmp_path, client)
    plan = service.prepare_chat("owner-1", {"scope": "global", "message": "question"})
    client.messages[plan["opencode_session_id"]] = []
    with pytest.raises(CustomException) as exc_info:
        service.prepare_regenerate("owner-1", plan["session"]["id"])
    assert exc_info.value.code == "AI_INVALID_REQUEST"


def test_session_can_be_renamed_and_pinned(tmp_path):
    client = FakeClient()
    service = make_service(tmp_path, client)

    first = service.prepare_chat("owner-1", {"scope": "global", "message": "first"})["session"]
    second = service.prepare_chat("owner-1", {"scope": "global", "message": "second"})["session"]
    assert first["pinned"] is False

    renamed = service.update_session("owner-1", first["id"], title="  My chat  ")
    assert renamed["title"] == "My chat"
    pinned = service.update_session("owner-1", first["id"], pinned=True)
    assert pinned["pinned"] is True
    assert [item["id"] for item in service.list_sessions("owner-1")] == [first["id"], second["id"]]

    unpinned = service.update_session("owner-1", first["id"], pinned=False)
    assert unpinned["pinned"] is False
    assert [item["id"] for item in service.list_sessions("owner-1")] == [second["id"], first["id"]]

    with pytest.raises(CustomException) as exc_info:
        service.update_session("owner-2", first["id"], title="hijack")
    assert exc_info.value.status_code == 404
    with pytest.raises(CustomException) as exc_info:
        service.update_session("owner-1", first["id"], title="   ")
    assert exc_info.value.code == "AI_INVALID_REQUEST"


def test_context_builder_myapps_list_uses_sanitized_apps(tmp_path):
    class Provider:
        def list_apps(self):
            return {
                "items": [
                    {
                        "app_id": "demo-app",
                        "endpoint_id": 1,
                        "type": "store",
                        "status": {"code": 4, "name": "error"},
                        "app_name": "wordpress",
                        "app_dist": "community",
                        "version": "7.1",
                        "proxy_enabled": True,
                        "phase": None,
                        "error": "registry timeout at 59.82.83.233",
                        "env": {"DB_PASSWORD": "secret"},
                    }
                ],
                "total": 1,
                "warnings": ["failed at 59.82.83.233"],
            }

    context = AiContextBuilder(provider=Provider()).build("myapps")
    serialized = json.dumps(context, ensure_ascii=False)
    assert context["view"] == "list"
    assert context["apps"][0]["app_id"] == "demo-app"
    assert "DB_PASSWORD" not in serialized
    assert "59.82.83.233" not in serialized
    assert "[ip]" in serialized


def test_history_messages_merges_consecutive_assistant_messages():
    history = AiAssistantService._history_messages(
        [
            {"type": "assistant", "content": [{"type": "text", "text": "Final answer."}]},
            {"type": "assistant", "content": [{"type": "text", "text": "Let me check the current state."}]},
            {"type": "synthetic", "text": "context"},
            {"type": "user", "text": "What is the status?"},
        ]
    )
    assert history == [
        {"role": "user", "text": "What is the status?"},
        {"role": "assistant", "text": "Let me check the current state.\n\nFinal answer."},
    ]


def test_context_builder_uses_container_runtime_status_for_apps():
    class Provider:
        def list_apps(self):
            return {
                "items": [
                    {
                        "app_id": "demo-app",
                        "endpoint_id": 1,
                        "type": "store",
                        "status": {"code": 1, "name": "active"},
                        "runtime_status": "inactive",
                        "app_name": "wordpress",
                        "version": "7.1",
                        "proxy_enabled": True,
                        "published_ports": [
                            {"private_port": 3306, "public_port": 9002, "protocol": "tcp"}
                        ],
                    }
                ],
                "total": 1,
                "warnings": [],
            }

        def diagnose_app(self, app_id, endpoint_id=None, *, lines=1, locale="en"):
            assert (app_id, endpoint_id, lines, locale) == ("demo-app", 1, 1, "en")
            return {
                "app": {
                    "app_id": "demo-app",
                    "endpoint_id": 1,
                    "type": "store",
                    "status": {"code": 1, "name": "active"},
                    "app_name": "wordpress",
                    "version": "7.1",
                    "proxy_enabled": True,
                },
                "evidence": [
                    {
                        "source": "containers",
                        "status": "collected",
                        "data": [
                            {
                                "name": "demo-app",
                                "state": "exited",
                                "status": "Exited (0)",
                            }
                        ],
                    }
                ],
                "findings": [],
                "warnings": [],
            }

    builder = AiContextBuilder(provider=Provider())
    listed = builder.build("myapps")
    assert listed["apps"][0]["status"] == {"code": 2, "name": "inactive"}
    assert listed["apps"][0]["published_ports"] == [
        {"protocol": "tcp", "private_port": 3306, "public_port": 9002}
    ]
    detail = builder.build("myapps", app_id="demo-app", endpoint_id=1)
    assert detail["app"]["status"] == {"code": 2, "name": "inactive"}


def test_context_builder_never_sends_raw_logs_env_or_ip_addresses(tmp_path):
    class Provider:
        def diagnose_app(self, app_id, endpoint_id=None, *, lines=1, locale="en"):
            assert (app_id, endpoint_id, lines, locale) == ("demo-app", 1, 1, "en")
            return {
                "app": {
                    "app_id": "demo-app",
                    "endpoint_id": 1,
                    "status": {"code": 1, "name": "active"},
                    "env": {"MYSQL_PASSWORD": "secret"},
                    "error": None,
                },
                "evidence": [
                    {
                        "source": "containers",
                        "status": "collected",
                        "data": [
                            {
                                "id": "hidden",
                                "name": "demo-app",
                                "image": "demo:1",
                                "state": "running",
                                "status": "Up",
                                "health": None,
                                "exit_code": 0,
                                "oom_killed": False,
                                "restart_count": 0,
                            }
                        ],
                    },
                    {
                        "source": "container_logs:demo-app",
                        "status": "collected",
                        "data": [
                            {
                                "stream": "stdout",
                                "text": "Mozilla/5.0 secret from 59.82.83.233 password=abc",
                            }
                        ],
                    },
                ],
                "findings": [],
                "warnings": ["temporary failure at 59.82.83.233"],
            }

    builder = AiContextBuilder(provider=Provider())
    context = builder.build("myapps", app_id="demo-app", endpoint_id=1)
    serialized = json.dumps(context, ensure_ascii=False)
    assert context["app"]["app_id"] == "demo-app"
    assert context["containers"][0]["name"] == "demo-app"
    assert "MYSQL_PASSWORD" not in serialized
    assert "59.82.83.233" not in serialized
    assert "Mozilla/5.0" not in serialized
    assert "password=abc" not in serialized
    assert "[ip]" in serialized


def test_chat_context_keeps_only_page_context_for_mcp_tools():
    class Provider:
        def __getattr__(self, name):
            raise AssertionError(f"unexpected provider call: {name}")

    builder = AiContextBuilder(provider=Provider())
    context = builder.build_chat_context(
        page_context={"page": "myapp_detail", "app_id": "demo-app", "endpoint_id": 1},
        message="Why did this app fail?",
        locale="zh",
    )
    assert context == {
        "current_page": {
            "page": "myapp_detail",
            "app_id": "demo-app",
            "endpoint_id": 1,
        }
    }
    assert "platform" not in context
    assert "installed_apps" not in context
    assert "app_detail" not in context
    assert "appstore" not in context


def test_context_builder_appstore_search_returns_sanitized_items():
    calls = {}

    class Provider:
        def search_appstore(self, *, query="", locale="en", limit=50):
            calls.update(query=query, locale=locale, limit=limit)
            return {
                "items": [
                    {
                        "key": "wordpress",
                        "trademark": "WordPress",
                        "summary": "Blog platform at 59.82.83.233",
                        "origin": "official",
                        "is_web_app": True,
                        "default_scheme": "http",
                        "vm_memory": "512M",
                        "editions": [
                            {
                                "dist": "community",
                                "versions": ["7.1", "59.82.83.233"],
                            }
                        ],
                    }
                ],
                "total": 1,
                "warnings": ["temporary failure at 59.82.83.233"],
            }

    result = AiContextBuilder(provider=Provider()).search_appstore(
        query="wordpress",
        locale="zh",
        limit=5,
    )
    serialized = json.dumps(result, ensure_ascii=False)
    assert calls == {"query": "wordpress", "locale": "zh", "limit": 5}
    assert result["scope"] == "appstore"
    assert result["query"] == "wordpress"
    assert result["total"] == 1
    assert result["items"][0]["key"] == "wordpress"
    assert "59.82.83.233" not in serialized
    assert "[ip]" in serialized


def test_context_builder_platform_services_and_logs_are_sanitized():
    calls = {}

    class Provider:
        def list_services(self):
            return {
                "services": [
                    {
                        "key": "apphub-api",
                        "label": "AppHub",
                        "description": "API token=service-secret",
                        "runtime_state": "running",
                        "runtime_detail": "running",
                        "health_state": "healthy",
                        "updated_at": "2026-12-30T00:00:00Z",
                        "indicators": [
                            {
                                "key": "health-endpoint",
                                "status": "ok",
                                "value": "HTTP 200 at 59.82.83.233",
                            }
                        ],
                    }
                ],
                "warnings": [],
            }

        def get_logs(
            self,
            *,
            source="runtime",
            service_key=None,
            level=None,
            keyword=None,
            time_range="1h",
            limit=50,
        ):
            calls.update(
                source=source,
                service_key=service_key,
                level=level,
                keyword=keyword,
                time_range=time_range,
                limit=limit,
            )
            return {
                "source": source,
                "available": True,
                "entries": [
                    {
                        "timestamp": "2026-12-30T00:00:00Z",
                        "level": "ERR",
                        "source": "gitea.log",
                        "message": "password=abc failed from 59.82.83.233",
                        "raw": "raw-secret-line",
                    },
                    {
                        "timestamp": "2026-12-30T00:01:00Z",
                        "level": "INF",
                        "source": "gitea.log",
                        "message": "started",
                    },
                ],
                "warnings": ["temporary failure at 59.82.83.233"],
            }

    builder = AiContextBuilder(provider=Provider())
    services = builder.read_platform_services()
    services_serialized = json.dumps(services, ensure_ascii=False)
    assert services["services"][0]["key"] == "apphub-api"
    assert services["services"][0]["indicators"][0]["status"] == "ok"
    assert "service-secret" not in services_serialized
    assert "59.82.83.233" not in services_serialized
    assert "[ip]" in services_serialized

    logs = builder.read_platform_logs(
        source="service",
        service_key="gitea",
        level="error",
        keyword="failed",
        time_range="24h",
        limit=1,
    )
    logs_serialized = json.dumps(logs, ensure_ascii=False)
    assert calls == {
        "source": "service",
        "service_key": "gitea",
        "level": "error",
        "keyword": "failed",
        "time_range": "24h",
        "limit": 1,
    }
    assert logs["truncated"] is True
    assert len(logs["entries"]) == 1
    assert logs["entries"][0]["level"] == "error"
    assert "raw-secret-line" not in logs_serialized
    assert "password=abc" not in logs_serialized
    assert "59.82.83.233" not in logs_serialized
    assert "[ip]" in logs_serialized


def test_context_builder_databases_and_backups_are_sanitized_and_limited():
    calls = {}

    class Provider:
        def list_apps(self):
            return {
                "items": [{"app_id": "wordpress-1", "endpoint_id": 1}],
                "total": 1,
                "warnings": [],
            }

        def get_databases(self, app_id, endpoint_id=None):
            calls["databases"] = (app_id, endpoint_id)
            return {
                "app_id": app_id,
                "declaration": "v2",
                "external_active": False,
                "components": [
                    {
                        "id": "mysql",
                        "driver": "mysql",
                        "service": "mysql",
                        "mode": "internal",
                        "host": "10.20.30.40",
                        "port": 3306,
                        "names": ["wordpress"],
                        "accounts": [{"user": "root", "password": "db-secret"}],
                        "auth": "password",
                        "tools": [{"label": "phpMyAdmin", "app_key": "phpmyadmin"}],
                        "unknown_fields": [],
                    }
                ],
                "warnings": [],
            }

        def list_backups(self, app_id=None):
            calls["backups"] = app_id
            return {
                "app_id": app_id,
                "items": [
                    {
                        "short_id": "old12345",
                        "time": "2026-12-29T00:00:00Z",
                        "tags": ["wordpress-1"],
                        "paths": ["/secret/path"],
                        "hostname": "internal-host",
                        "username": "root",
                        "summary": {
                            "total_bytes_processed": 2048,
                            "total_files_processed": 12,
                            "files_new": 3,
                        },
                    },
                    {
                        "short_id": "new67890",
                        "time": "2026-12-30T00:00:00Z",
                        "tags": ["wordpress-1"],
                        "summary": {"total_bytes_processed": 1024, "total_files_processed": 2},
                    },
                ],
                "warnings": [],
            }

    builder = AiContextBuilder(provider=Provider())
    databases = builder.read_app_databases("wordpress-1", endpoint_id=1)
    databases_serialized = json.dumps(databases, ensure_ascii=False)
    assert calls["databases"] == ("wordpress-1", 1)
    assert databases["components"][0]["id"] == "mysql"
    assert databases["components"][0]["names"] == ["wordpress"]
    assert "accounts" not in databases["components"][0]
    assert "db-secret" not in databases_serialized
    assert "root" not in databases_serialized
    assert "10.20.30.40" not in databases_serialized
    assert "[ip]" in databases_serialized

    backups = builder.read_backups(app_id="wordpress-1", limit=1)
    backups_serialized = json.dumps(backups, ensure_ascii=False)
    assert calls["backups"] == "wordpress-1"
    assert backups["total"] == 2
    assert backups["limit"] == 1
    assert len(backups["items"]) == 1
    assert backups["items"][0]["snapshot_id"] == "new67890"
    assert backups["items"][0]["total_bytes_processed"] == 1024
    assert "/secret/path" not in backups_serialized
    assert "internal-host" not in backups_serialized
    assert "paths" not in backups_serialized
    assert "hostname" not in backups_serialized
    assert "username" not in backups_serialized


def test_context_builder_app_access_is_sanitized():
    calls = {}

    class Provider:
        def list_apps(self):
            return {
                "items": [{"app_id": "wordpress-1", "endpoint_id": 1}],
                "total": 1,
                "warnings": [],
            }

        def get_app_access(self, app_id, endpoint_id=None):
            calls["access"] = (app_id, endpoint_id)
            return {
                "app_id": app_id,
                "requires_definition": False,
                "profile": {
                    "enabled": True,
                    "default_scheme": "https",
                    "forward_scheme": "http",
                    "require_https": True,
                    "forward_host": "10.20.30.40",
                },
                "service_entries": [
                    {
                        "role": "web",
                        "url": "https://10.20.30.40/wp-admin",
                        "direct_url": "http://10.20.30.41:8080/",
                    }
                ],
                "service_groups": [
                    {
                        "service": "wordpress",
                        "protocol": "tcp",
                        "container_port": 80,
                        "mapped_port": 8080,
                        "roles": ["web", "admin"],
                        "primary_domain": "wp.example.test",
                        "external_address": "http://10.20.30.42:8080",
                        "internal_address": "wordpress-1:80",
                        "usage": "web-admin",
                        "bindings": [{"id": 1, "domain_names": ["wp.example.test"]}],
                    }
                ],
                "proxy_hosts": [
                    {
                        "id": 1,
                        "domain_names": ["wp.example.test"],
                        "forward_scheme": "http",
                        "forward_host": "10.20.30.43",
                        "forward_port": 80,
                        "ssl_forced": True,
                    }
                ],
                "credentials": [{"field": "password", "note": "secret-credential"}],
                "cli_commands": [{"id": "read", "command": "cat /secret/key"}],
                "warnings": [],
            }

    result = AiContextBuilder(provider=Provider()).read_app_access("wordpress-1", endpoint_id=1)
    serialized = json.dumps(result, ensure_ascii=False)
    assert calls["access"] == ("wordpress-1", 1)
    assert result["entries"][0]["role"] == "web"
    assert result["services"][0]["container_port"] == 80
    assert result["services"][0]["mapped_port"] == 8080
    assert result["domains"][0]["domain_names"] == ["wp.example.test"]
    assert result["domains"][0]["ssl_forced"] is True
    for internal in ("credentials", "cli_commands", "secret-credential", "/secret/key", "bindings"):
        assert internal not in serialized
    assert "forward_host" not in result["profile"]
    assert "10.20.30." not in serialized
    assert "[ip]" in serialized


def test_context_builder_scheduled_tasks_are_owner_scoped_and_sanitized():
    calls = {}

    class Provider:
        def list_scheduled_tasks(self, owner_id):
            calls["owner"] = owner_id
            return {
                "tasks": [
                    {
                        "task_id": "task-1",
                        "name": "Nightly backup",
                        "target": "container",
                        "schedule": "0 2 * * *",
                        "timezone": "UTC",
                        "enabled": True,
                        "last_run_at": "2026-12-29T02:00:00Z",
                        "last_status": "success",
                        "next_run_at": "2026-12-31T02:00:00Z",
                        "origin": "user",
                        "command": "curl token=task-secret",
                        "script_path": "/secret/task.sh",
                        "execution_path": "/secret/path",
                        "profile_id": "profile-secret",
                    }
                ],
                "system_tasks": [
                    {
                        "task_id": "system:log-cleanup",
                        "name": "Log Cleanup",
                        "schedule": "daily",
                        "enabled": True,
                        "last_status": "success",
                    }
                ],
            }

    result = AiContextBuilder(provider=Provider()).read_scheduled_tasks(owner_id="owner-1")
    serialized = json.dumps(result, ensure_ascii=False)
    assert calls == {"owner": "owner-1"}
    assert result["tasks"][0]["task_id"] == "task-1"
    assert result["tasks"][0]["name"] == "Nightly backup"
    assert result["tasks"][0]["enabled"] is True
    assert result["system_tasks"][0]["name"] == "Log Cleanup"
    for internal in (
        "task-secret",
        "/secret/task.sh",
        "/secret/path",
        "profile-secret",
        "command",
        "script_path",
        "execution_path",
        "profile_id",
    ):
        assert internal not in serialized


def test_context_builder_volumes_settings_and_upgrade_are_sanitized():
    calls = {}

    class Provider:
        def list_apps(self):
            return {"items": [{"app_id": "wordpress-1", "endpoint_id": 1}], "total": 1, "warnings": []}

        def get_app_volumes(self, app_id, endpoint_id=None):
            calls["volumes"] = (app_id, endpoint_id)
            return {
                "app_id": app_id,
                "items": [
                    {
                        "Name": "wp-data",
                        "Driver": "local",
                        "Scope": "local",
                        "CreatedAt": "2026-12-30T00:00:00Z",
                        "Mountpoint": "/var/lib/docker/volumes/wp-data/_data",
                        "Labels": {"password": "volume-secret"},
                        "Portainer": {"ResourceID": "secret-id"},
                    }
                ],
            }

        def get_settings_summary(self):
            return {
                "groups": [
                    {
                        "id": "network",
                        "items": [
                            {
                                "group": "platform_gateway",
                                "key": "bound_domain",
                                "value": "https://10.20.30.40",
                                "sensitive": False,
                                "masked": False,
                                "metadata": {"cert_path": "/secret/cert.pem"},
                            },
                            {
                                "group": "api",
                                "key": "api_key",
                                "value": "setting-secret",
                                "sensitive": True,
                                "masked": True,
                            },
                        ],
                    }
                ]
            }

        def get_upgrade_status(self):
            return {
                "current_version": "2.4.7",
                "channel": "dev",
                "state": "failed",
                "detail": "failed at 10.20.30.41 token=upgrade-secret",
                "last_failure": "failure token=failure-secret",
                "log_path": "/secret/upgrade.log",
                "run_id": "secret-run-id",
                "exit_code": 1,
            }

    builder = AiContextBuilder(provider=Provider())
    volumes = builder.read_app_volumes("wordpress-1", endpoint_id=1)
    volumes_serialized = json.dumps(volumes, ensure_ascii=False)
    assert calls["volumes"] == ("wordpress-1", 1)
    assert volumes["items"][0]["name"] == "wp-data"
    assert "Mountpoint" not in volumes_serialized
    assert "/var/lib/docker" not in volumes_serialized
    assert "volume-secret" not in volumes_serialized
    assert "ResourceID" not in volumes_serialized

    settings = builder.read_settings_summary()
    settings_serialized = json.dumps(settings, ensure_ascii=False)
    assert settings["groups"][0]["items"] == [
        {"group": "platform_gateway", "key": "bound_domain", "value": "https://[ip]"}
    ]
    assert "setting-secret" not in settings_serialized
    assert "/secret/cert.pem" not in settings_serialized
    assert "metadata" not in settings_serialized
    assert "10.20.30.40" not in settings_serialized

    upgrade = builder.read_upgrade_status()
    upgrade_serialized = json.dumps(upgrade, ensure_ascii=False)
    assert upgrade["state"] == "failed"
    assert upgrade["current_version"] == "2.4.7"
    assert upgrade["detail"].startswith("failed")
    assert "upgrade-secret" not in upgrade_serialized
    assert "failure-secret" not in upgrade_serialized
    assert "/secret/upgrade.log" not in upgrade_serialized
    assert "secret-run-id" not in upgrade_serialized
    assert "log_path" not in upgrade_serialized
    assert "run_id" not in upgrade_serialized
    assert "exit_code" not in upgrade_serialized
    assert "10.20.30.41" not in upgrade_serialized
    assert "[ip]" in upgrade_serialized


def test_prepare_chat_forwards_page_context_to_unified_builder(tmp_path):
    context_builder = FakeContextBuilder()
    service = make_service(tmp_path, context_builder=context_builder)
    plan = service.prepare_chat(
        "owner-1",
        {
            "message": "推荐一个电商应用",
            "page_context": {"page": "dashboard"},
        },
    )
    assert context_builder.calls[-1]["page_context"] == {"page": "dashboard"}
    assert '"page":"dashboard"' in plan["context_text"]
    assert "prioritize current_page" in plan["context_text"]
    assert "appstore" in plan["context_text"]


def test_chat_stream_forwards_opencode_permission_requests(tmp_path):
    client = FakeClient()
    service = make_service(tmp_path, client)
    plan = service.prepare_chat(
        "owner-1",
        {"scope": "global", "message": "start demo app"},
    )
    opencode_session_id = plan["opencode_session_id"]
    client.events = [
        {
            "type": "permission.asked",
            "data": {
                "id": "per_1",
                "sessionID": opencode_session_id,
                "action": "websoft9_apps_start",
                "resources": ["*"],
                "metadata": {"input": {"app_id": "demo-app", "endpoint_id": 1}},
                "source": {"type": "tool", "messageID": "msg_1", "id": "call_1"},
            },
        },
        {
            "type": "permission.replied",
            "data": {"sessionID": opencode_session_id, "requestID": "per_1", "reply": "once"},
        },
        {"type": "session.text.started", "data": {"sessionID": opencode_session_id}},
        {"type": "session.text.delta", "data": {"sessionID": opencode_session_id, "delta": "started"}},
        {"type": "session.execution.succeeded", "data": {"sessionID": opencode_session_id}},
    ]

    frames = list(service.stream_chat(plan))
    events = [parse_sse(frame) for frame in frames]
    session_event = next(data for event, data in events if event == "session")
    assert session_event["permission_mode"] == "ask"
    required = [data for event, data in events if event == "permission.required"]
    assert len(required) == 1
    permission = required[0]["permission"]
    assert permission["id"] == "per_1"
    assert permission["tool_name"] == "apps.start"
    assert permission["risk_level"] == "R1"
    assert permission["input"] == {"app_id": "demo-app", "endpoint_id": 1}
    resolved = [data for event, data in events if event == "permission.resolved"]
    assert resolved == [{"request_id": "per_1", "reply": "once"}]


def test_session_permission_mode_and_reply_proxy_to_opencode(tmp_path):
    client = FakeClient()
    service = make_service(tmp_path, client)
    created = service.create_session(
        "owner-1",
        scope="global",
        title="Auto mode",
        permission_mode="auto",
    )
    opencode_session_id = f"os_{client.created_sessions}"
    assert created["permission_mode"] == "auto"
    rules = client.session_permissions[opencode_session_id]
    assert {"action": "websoft9_apps_start", "resource": "*", "effect": "allow"} in rules

    updated = service.update_session("owner-1", created["id"], permission_mode="ask")
    assert updated["permission_mode"] == "ask"
    assert client.session_metadata[opencode_session_id]["websoft9"]["permission_mode"] == "ask"
    assert {"action": "websoft9_apps_start", "resource": "*", "effect": "ask"} in client.session_permissions[opencode_session_id]

    client.pending_permissions[opencode_session_id] = [
        {
            "id": "per_2",
            "sessionID": opencode_session_id,
            "action": "websoft9_apps_start",
            "resources": ["*"],
            "metadata": {"input": {"app_id": "demo-app", "endpoint_id": 1}},
        }
    ]
    state = service.get_session_permissions("owner-1", created["id"])
    assert state["permission_mode"] == "ask"
    assert state["permissions"][0]["id"] == "per_2"
    assert state["permissions"][0]["tool_name"] == "apps.start"

    response = service.reply_permission("owner-1", created["id"], "per_2", "always")
    assert response["ok"] is True
    assert client.permission_replies == [(opencode_session_id, "per_2", "once", None)]
    assert {"action": "websoft9_apps_start", "resource": "*", "effect": "allow"} in client.session_permissions[opencode_session_id]
    assert client.session_metadata[opencode_session_id]["websoft9"]["permission_mode"] == "ask"
    assert service.get_session_permissions("owner-1", created["id"])["permissions"] == []
    audit = service.store.list_audit_entries("owner-1")
    assert audit[0]["event_type"] == "permission_reply"
    assert audit[0]["tool_name"] == "apps.start"
    assert audit[0]["decision"] == "always"
    assert audit[0]["status"] == "succeeded"

    client.pending_permissions[opencode_session_id] = [
        {
            "id": "per_3",
            "sessionID": opencode_session_id,
            "action": "websoft9_apps_start",
            "resources": ["*"],
        }
    ]
    service.reply_permission("owner-1", created["id"], "per_3", "reject")
    assert client.permission_replies[-1] == (
        opencode_session_id,
        "per_3",
        "reject",
        "The user rejected this action.",
    )


def test_high_risk_permission_cannot_be_always_allowed(tmp_path):
    client = FakeClient()
    service = make_service(tmp_path, client)
    created = service.create_session(
        "owner-1",
        scope="global",
        title="High risk",
        permission_mode="ask",
    )
    opencode_session_id = f"os_{client.created_sessions}"
    client.pending_permissions[opencode_session_id] = [
        {
            "id": "per_r3",
            "sessionID": opencode_session_id,
            "action": "websoft9_apps_uninstall",
            "resources": ["*"],
            "metadata": {"input": {"app_id": "demo-app", "purge_data": False}},
        }
    ]
    before_permissions = list(client.session_permissions.get(opencode_session_id, []))
    with pytest.raises(CustomException) as error:
        service.reply_permission("owner-1", created["id"], "per_r3", "always")
    assert error.value.code == "AI_PERMISSION_EXPLICIT_REQUIRED"
    assert client.session_permissions.get(opencode_session_id, []) == before_permissions
    assert client.permission_replies == []

    response = service.reply_permission("owner-1", created["id"], "per_r3", "once")
    assert response["ok"] is True
    assert client.permission_replies == [(opencode_session_id, "per_r3", "once", None)]
