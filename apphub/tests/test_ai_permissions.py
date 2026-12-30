from src.services.ai_permissions import (
    append_session_allow_rule,
    build_session_permission_rules,
    permission_mode_from_session,
    public_permission_request,
    with_permission_mode_metadata,
)


def test_permission_rules_follow_conversation_mode():
    write_actions = [
        "websoft9_apps_start",
        "websoft9_apps_restart",
        "websoft9_apps_stop",
        "websoft9_apps_install",
        "websoft9_apps_cancel_install",
        "websoft9_apps_redeploy",
        "websoft9_app_access_domains_update",
        "websoft9_app_access_root_url_update",
        "websoft9_app_access_ports_update",
        "websoft9_app_access_certs_add",
    ]
    assert build_session_permission_rules("ask") == [
        {"action": action, "resource": "*", "effect": "ask"} for action in write_actions
    ]
    assert build_session_permission_rules("auto") == [
        {"action": action, "resource": "*", "effect": "allow"} for action in write_actions
    ]
    assert "websoft9_apps_uninstall" not in {
        rule["action"] for rule in build_session_permission_rules("auto")
    }


def test_permission_mode_metadata_and_session_scoped_allow_rule():
    metadata = with_permission_mode_metadata({"websoft9": {"owner_id": "owner-1"}}, "auto")
    assert metadata["websoft9"]["owner_id"] == "owner-1"
    assert permission_mode_from_session({"metadata": metadata}) == "auto"
    assert permission_mode_from_session({"metadata": {}}) == "ask"

    rules = append_session_allow_rule(
        [{"action": "websoft9_apps_start", "resource": "*", "effect": "ask"}],
        "websoft9_apps_start",
    )
    assert rules == [{"action": "websoft9_apps_start", "resource": "*", "effect": "allow"}]


def test_public_permission_request_exposes_tool_and_input():
    payload = public_permission_request(
        {
            "id": "per_1",
            "action": "websoft9_apps_start",
            "resources": ["*"],
            "metadata": {"input": {"app_id": "demo-app", "endpoint_id": 1}},
            "source": {"type": "tool", "id": "call_1"},
        },
        session_id="ais_1",
    )
    assert payload["id"] == "per_1"
    assert payload["tool_name"] == "apps.start"
    assert payload["risk_level"] == "R1"
    assert payload["input"] == {"app_id": "demo-app", "endpoint_id": 1}
    assert "metadata" not in payload
