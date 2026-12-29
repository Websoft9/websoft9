from __future__ import annotations

import json
import subprocess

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
            },
            {
                "provider_id": "vendor",
                "id": "paid-model",
                "name": "Paid",
                "enabled": True,
                "variants": [],
                "default_variant": None,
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
                    {"action": "skill", "resource": "myapps", "effect": "allow"},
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
                    {"action": "skill", "resource": "myapps", "effect": "allow"},
                ],
            },
        ]
        self.skills = [
            {"id": "browser", "name": "Browser", "description": "Browser skill"},
            {"id": "websoft9", "name": "Websoft9", "description": "Platform skill"},
            {"id": "appstore", "name": "App Store", "description": "App Store skill"},
            {"id": "myapps", "name": "My Apps", "description": "My Apps skill"},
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
        return {
            "id": f"os_{self.created_sessions}",
            "title": title,
            "agent": agent,
            "model": model,
            "metadata": metadata,
        }

    def get_session(self, session_id):
        return {"id": session_id}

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
    assert payload["models"][1]["variants"] == []
    assert payload["models"][1]["default_variant"] is None
    assert payload["default_model"] == {"provider_id": "opencode", "id": "free-model"}

    client.default_model = None
    assert service.list_models()["default_model"] is None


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
            "builtin": False,
        }
    ]

    skills = service.list_skills()
    assert [item["id"] for item in skills] == ["websoft9", "appstore", "myapps"]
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


def test_sessions_models_and_skills_are_isolated_by_agent(tmp_path):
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
    assert agent_models["free-model"] is True

    opencode_skills = service.update_skill_visibility(
        agent_id="opencode",
        skill_id="appstore",
        enabled=False,
    )
    assert {item["id"]: item["enabled"] for item in opencode_skills}["appstore"] is False
    ask_skills = service.list_skills("websoft9")
    assert {item["id"]: item["enabled"] for item in ask_skills}["appstore"] is True
    assert config_manager.skill_updates == [("opencode", "appstore", False)]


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
    def runner(command, timeout):
        assert command[:3] == ["websoft9", "app", "list"]
        payload = {
            "ok": True,
            "data": {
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
            },
        }
        return subprocess.CompletedProcess(command, 0, json.dumps(payload), "")

    context = AiContextBuilder(runner=runner).build("myapps")
    serialized = json.dumps(context, ensure_ascii=False)
    assert context["view"] == "list"
    assert context["apps"][0]["app_id"] == "demo-app"
    assert "DB_PASSWORD" not in serialized
    assert "59.82.83.233" not in serialized
    assert "[ip]" in serialized


def test_context_builder_never_sends_raw_logs_env_or_ip_addresses(tmp_path):
    def runner(command, timeout):
        assert command[0] == "websoft9"
        if command[1:3] == ["app", "diagnose"]:
            payload = {
                "ok": True,
                "data": {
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
                },
            }
        else:
            raise AssertionError(f"unexpected command: {command}")
        return subprocess.CompletedProcess(command, 0, json.dumps(payload), "")

    builder = AiContextBuilder(runner=runner)
    context = builder.build("myapps", app_id="demo-app", endpoint_id=1)
    serialized = json.dumps(context, ensure_ascii=False)
    assert context["app"]["app_id"] == "demo-app"
    assert context["containers"][0]["name"] == "demo-app"
    assert "MYSQL_PASSWORD" not in serialized
    assert "59.82.83.233" not in serialized
    assert "Mozilla/5.0" not in serialized
    assert "password=abc" not in serialized
    assert "[ip]" in serialized


def test_chat_context_includes_current_page_and_cross_domain_data():
    def runner(command, timeout):
        assert command[0] == "websoft9"
        if command[1:3] == ["overview", "status"]:
            payload = {
                "ok": True,
                "data": {
                    "product": {"version": "2.4.7"},
                    "apps": {"installed_count": 1},
                    "services": {"total_count": 5},
                    "runtime": {"available": True},
                    "host_runtime": {},
                    "alerts": [],
                },
            }
        elif command[1:3] == ["app", "list"]:
            payload = {
                "ok": True,
                "data": {
                    "items": [
                        {
                            "app_id": "demo-app",
                            "endpoint_id": 1,
                            "type": "store",
                            "status": {"code": 4, "name": "error"},
                            "app_name": "wordpress",
                            "version": "7.1",
                        }
                    ],
                    "total": 1,
                    "warnings": [],
                },
            }
        elif command[1:3] == ["appstore", "search"]:
            payload = {
                "ok": True,
                "data": {
                    "items": [
                        {
                            "key": "woocommerce",
                            "trademark": "WooCommerce",
                            "summary": "电商平台",
                            "origin": "official",
                            "is_web_app": True,
                            "vm_memory": "512M",
                        }
                    ],
                    "total": 1,
                    "warnings": [],
                },
            }
        elif command[1:3] == ["app", "diagnose"]:
            payload = {
                "ok": True,
                "data": {
                    "app": {
                        "app_id": "demo-app",
                        "endpoint_id": 1,
                        "app_name": "wordpress",
                        "status": {"code": 4, "name": "error"},
                    },
                    "evidence": [
                        {
                            "source": "containers",
                            "status": "collected",
                            "data": [
                                {
                                    "name": "demo-app",
                                    "image": "demo:1",
                                    "state": "exited",
                                    "status": "Exited",
                                    "exit_code": 1,
                                }
                            ],
                        }
                    ],
                    "findings": [
                        {
                            "code": "CONTAINER_EXITED",
                            "severity": "error",
                            "summary": "Container exited",
                            "next_steps": ["Check logs"],
                        }
                    ],
                    "warnings": [],
                },
            }
        else:
            raise AssertionError(f"unexpected command: {command}")
        return subprocess.CompletedProcess(command, 0, json.dumps(payload), "")

    builder = AiContextBuilder(runner=runner)
    context = builder.build_chat_context(
        page_context={"page": "myapp_detail", "app_id": "demo-app", "endpoint_id": 1},
        message="Why did this app fail?",
        locale="zh",
    )
    assert context["current_page"] == {
        "page": "myapp_detail",
        "app_id": "demo-app",
        "endpoint_id": 1,
    }
    assert context["platform"]["product"]["version"] == "2.4.7"
    assert context["installed_apps"]["apps"][0]["app_id"] == "demo-app"
    assert context["app_detail"]["app"]["app_id"] == "demo-app"
    assert context["app_detail"]["containers"][0]["state"] == "exited"
    assert context["appstore"]["catalog"][0]["key"] == "woocommerce"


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
