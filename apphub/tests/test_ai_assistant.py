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
            {"provider_id": "opencode", "id": "free-model", "name": "Free", "enabled": True},
            {"provider_id": "vendor", "id": "paid-model", "name": "Paid", "enabled": True},
        ]
        self.default_model = {"providerID": "opencode", "id": "free-model"}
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
        self.reload_count = 0

    def is_available(self):
        return self.available

    def list_models(self):
        return [dict(item) for item in self.models]

    def get_default_model(self):
        return dict(self.default_model) if self.default_model else None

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
    def build(self, scope, *, app_id=None, endpoint_id=None, message="", query=None, locale=None):
        return {"scope": scope, "app": {"app_id": app_id, "endpoint_id": endpoint_id}}


class FakeConfigManager:
    def __init__(self):
        self.custom_provider_removed = False

    def get_custom_provider(self):
        return None

    def remove_custom_provider(self):
        self.custom_provider_removed = True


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
    assert payload["models"] == client.models
    assert payload["default_model"] == {"provider_id": "opencode", "id": "free-model"}

    client.default_model = None
    assert service.list_models()["default_model"] is None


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


def test_custom_provider_config_does_not_store_api_key(tmp_path):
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
    client = FakeClient()
    service = make_service(tmp_path, client, config_manager=config_manager)

    result = service.configure_custom_provider(
        base_url="http://127.0.0.1:4198/v1",
        model_id="mock-model",
        model_name="Mock",
        api_key="secret-key",
    )
    assert result["provider"]["api_key_configured"] is True
    assert result["provider"]["base_url"] == "http://127.0.0.1:4198/v1"
    assert "secret-key" not in json.dumps(result)
    assert "secret-key" not in config_path.read_text(encoding="utf-8")
    assert client.credentials["custom"] == "secret-key"
    assert client.key_connections == [("custom", "secret-key", "Websoft9 custom provider")]
    assert client.reload_count == 1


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
