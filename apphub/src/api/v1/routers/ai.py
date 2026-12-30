from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import StreamingResponse

from src.core.exception import CustomException
from src.schemas.ai import (
    AiAbortRequest,
    AiChatRequest,
    AiCustomProviderPayload,
    AiIntegrationKeyConnectRequest,
    AiIntegrationMethodConnectRequest,
    AiIntegrationOAuthCompleteRequest,
    AiMcpToolCallRequest,
    AiModelVisibilityUpdate,
    AiPermissionReplyRequest,
    AiRegenerateRequest,
    AiSessionCreateRequest,
    AiSessionUpdateRequest,
    AiSkillVisibilityUpdate,
)
from src.services.ai_assistant import AiAssistantService
from src.services.ai_mcp import AI_MCP_TOKEN_HEADER, AiMcpService, verify_ai_mcp_token
from src.services.product_auth import ProductAuthService, get_product_session_token

router = APIRouter(prefix="/ai")
internal_router = APIRouter(prefix="/ai/internal")
_service: Optional[AiAssistantService] = None
_mcp_service: Optional[AiMcpService] = None


def get_ai_service() -> AiAssistantService:
    global _service
    if _service is None:
        _service = AiAssistantService()
    return _service


def get_ai_mcp_service() -> AiMcpService:
    global _mcp_service
    if _mcp_service is None:
        _mcp_service = AiMcpService()
    return _mcp_service


def require_ai_mcp_token(
    candidate: Optional[str] = Header(default=None, alias=AI_MCP_TOKEN_HEADER),
) -> None:
    if not verify_ai_mcp_token(candidate):
        raise CustomException(
            status_code=401,
            message="AI MCP Unauthorized",
            details="AI_MCP_UNAUTHORIZED",
            code="AI_MCP_UNAUTHORIZED",
        )


@internal_router.post("/mcp/call")
def call_ai_mcp_tool(
    payload: AiMcpToolCallRequest,
    _authorized: None = Depends(require_ai_mcp_token),
):
    return get_ai_mcp_service().call_tool(
        opencode_session_id=payload.session_id,
        tool_name=payload.tool_name,
        arguments=payload.arguments,
    )


def get_ai_owner_id(session_token: Optional[str] = Depends(get_product_session_token)) -> str:
    auth = ProductAuthService()
    if not auth.is_enabled():
        return "local"
    operator = auth.resolve_operator(session_token)
    if operator is None:
        raise CustomException(
            status_code=401,
            message="Authentication Required",
            details="A valid product-side session is required for this operation",
            code="AI_AUTH_REQUIRED",
        )
    return str(operator["id"])


@router.get("/status")
def get_ai_status():
    return get_ai_service().get_status()


@router.get("/models")
def list_ai_models(agent_id: Optional[str] = Query(default=None)):
    return get_ai_service().list_models(agent_id=agent_id)


@router.post("/models/refresh")
def refresh_ai_models(agent_id: Optional[str] = Query(default=None)):
    return get_ai_service().refresh_models(agent_id=agent_id)


@router.get("/agents")
def list_ai_agents(_owner_id: str = Depends(get_ai_owner_id)):
    return {"agents": get_ai_service().list_agents()}


@router.get("/skills")
def list_ai_skills(
    agent_id: Optional[str] = Query(default=None),
    _owner_id: str = Depends(get_ai_owner_id),
):
    return {"skills": get_ai_service().list_skills(agent_id=agent_id)}


@router.patch("/skills/visibility")
def update_ai_skill_visibility(
    payload: AiSkillVisibilityUpdate,
    _owner_id: str = Depends(get_ai_owner_id),
):
    return {
        "skills": get_ai_service().update_skill_visibility(
            agent_id=payload.agent_id,
            skill_id=payload.skill_id,
            enabled=payload.enabled,
        )
    }


@router.patch("/models/visibility")
def update_ai_model_visibility(
    payload: AiModelVisibilityUpdate,
    _owner_id: str = Depends(get_ai_owner_id),
):
    return get_ai_service().update_model_visibility(
        agent_id=payload.agent_id,
        provider_id=payload.provider_id,
        model_id=payload.model_id,
        enabled=payload.enabled,
    )


@router.get("/custom-providers")
def list_ai_custom_providers(_owner_id: str = Depends(get_ai_owner_id)):
    return {"providers": get_ai_service().list_custom_providers()}


@router.post("/custom-providers")
def create_ai_custom_provider(
    payload: AiCustomProviderPayload,
    _owner_id: str = Depends(get_ai_owner_id),
):
    return get_ai_service().save_custom_provider(
        provider_id=None,
        name=payload.name,
        protocol=payload.protocol,
        base_url=payload.base_url,
        models=[model.model_dump() for model in payload.models],
        api_key=payload.api_key,
    )


@router.put("/custom-providers/{provider_id}")
def update_ai_custom_provider(
    provider_id: str,
    payload: AiCustomProviderPayload,
    _owner_id: str = Depends(get_ai_owner_id),
):
    return get_ai_service().save_custom_provider(
        provider_id=provider_id,
        name=payload.name,
        protocol=payload.protocol,
        base_url=payload.base_url,
        models=[model.model_dump() for model in payload.models],
        api_key=payload.api_key,
    )


@router.delete("/custom-providers/{provider_id}")
def delete_ai_custom_provider(
    provider_id: str,
    _owner_id: str = Depends(get_ai_owner_id),
):
    return get_ai_service().delete_integration(provider_id)


@router.get("/integrations")
def list_ai_integrations(_owner_id: str = Depends(get_ai_owner_id)):
    return {"integrations": get_ai_service().list_integrations()}


@router.delete("/integrations/{integration_id}")
def delete_ai_integration(
    integration_id: str,
    _owner_id: str = Depends(get_ai_owner_id),
):
    return get_ai_service().delete_integration(integration_id)


@router.post("/integrations/{integration_id}/connect/key")
def connect_ai_integration_key(
    integration_id: str,
    payload: AiIntegrationKeyConnectRequest,
    _owner_id: str = Depends(get_ai_owner_id),
):
    return get_ai_service().connect_integration_key(
        integration_id,
        key=payload.key,
        answer=payload.answer,
        label=payload.label,
    )


@router.post("/integrations/{integration_id}/connect/oauth")
def connect_ai_integration_oauth(
    integration_id: str,
    payload: AiIntegrationMethodConnectRequest,
    _owner_id: str = Depends(get_ai_owner_id),
):
    return get_ai_service().connect_integration_oauth(
        integration_id,
        method_id=payload.method_id,
        answer=payload.answer,
        label=payload.label,
    )


@router.get("/integrations/{integration_id}/connect/oauth/{attempt_id}")
def get_ai_integration_oauth_attempt(
    integration_id: str,
    attempt_id: str,
    _owner_id: str = Depends(get_ai_owner_id),
):
    return get_ai_service().get_integration_oauth_attempt(integration_id, attempt_id)


@router.post("/integrations/{integration_id}/connect/oauth/{attempt_id}/complete")
def complete_ai_integration_oauth(
    integration_id: str,
    attempt_id: str,
    payload: AiIntegrationOAuthCompleteRequest,
    _owner_id: str = Depends(get_ai_owner_id),
):
    return get_ai_service().complete_integration_oauth(
        integration_id,
        attempt_id,
        code=payload.code,
    )


@router.delete("/integrations/{integration_id}/connect/oauth/{attempt_id}")
def cancel_ai_integration_oauth(
    integration_id: str,
    attempt_id: str,
    _owner_id: str = Depends(get_ai_owner_id),
):
    return get_ai_service().cancel_integration_oauth(integration_id, attempt_id)


@router.post("/integrations/{integration_id}/connect/external")
def connect_ai_integration_external(
    integration_id: str,
    payload: AiIntegrationMethodConnectRequest,
    _owner_id: str = Depends(get_ai_owner_id),
):
    return get_ai_service().connect_integration_external(
        integration_id,
        method_id=payload.method_id,
        answer=payload.answer,
        label=payload.label,
    )


@router.post("/integrations/{integration_id}/connect/command")
def connect_ai_integration_command(
    integration_id: str,
    payload: AiIntegrationMethodConnectRequest,
    _owner_id: str = Depends(get_ai_owner_id),
):
    return get_ai_service().connect_integration_command(
        integration_id,
        method_id=payload.method_id,
        label=payload.label,
    )


@router.get("/integrations/{integration_id}/connect/command/{attempt_id}")
def get_ai_integration_command_attempt(
    integration_id: str,
    attempt_id: str,
    _owner_id: str = Depends(get_ai_owner_id),
):
    return get_ai_service().get_integration_command_attempt(integration_id, attempt_id)


@router.delete("/integrations/{integration_id}/connect/command/{attempt_id}")
def cancel_ai_integration_command(
    integration_id: str,
    attempt_id: str,
    _owner_id: str = Depends(get_ai_owner_id),
):
    return get_ai_service().cancel_integration_command(integration_id, attempt_id)


@router.delete("/credentials/{credential_id}")
def delete_ai_credential(
    credential_id: str,
    _owner_id: str = Depends(get_ai_owner_id),
):
    return get_ai_service().delete_credential(credential_id)


@router.post("/credentials/{credential_id}/activate")
def activate_ai_credential(
    credential_id: str,
    _owner_id: str = Depends(get_ai_owner_id),
):
    return get_ai_service().activate_credential(credential_id)


@router.post("/sessions")
def create_ai_session(
    payload: AiSessionCreateRequest,
    owner_id: str = Depends(get_ai_owner_id),
):
    return get_ai_service().create_session(
        owner_id,
        scope=payload.scope,
        app_id=payload.app_id,
        endpoint_id=payload.endpoint_id,
        title=payload.title,
        agent_id=payload.agent_id,
        permission_mode=payload.permission_mode,
    )


@router.get("/sessions")
def list_ai_sessions(
    agent_id: Optional[str] = Query(default=None),
    scope: Optional[str] = Query(default=None),
    app_id: Optional[str] = Query(default=None),
    endpoint_id: Optional[int] = Query(default=None, ge=1),
    limit: int = Query(default=30, ge=1, le=100),
    owner_id: str = Depends(get_ai_owner_id),
):
    if scope is not None and scope not in {"global", "appstore", "myapps"}:
        raise CustomException(status_code=400, message="Invalid AI Scope", details="AI_INVALID_SCOPE", code="AI_INVALID_SCOPE")
    return {
        "sessions": get_ai_service().list_sessions(
            owner_id,
            agent_id=agent_id,
            scope=scope,
            app_id=app_id,
            endpoint_id=endpoint_id,
            limit=limit,
        )
    }


@router.patch("/sessions/{session_id}")
def update_ai_session(
    session_id: str,
    payload: AiSessionUpdateRequest,
    owner_id: str = Depends(get_ai_owner_id),
):
    return get_ai_service().update_session(
        owner_id,
        session_id,
        title=payload.title if "title" in payload.model_fields_set else None,
        pinned=payload.pinned if "pinned" in payload.model_fields_set else None,
        permission_mode=(
            payload.permission_mode
            if "permission_mode" in payload.model_fields_set
            else None
        ),
    )


@router.get("/sessions/{session_id}/messages")
def get_ai_session_messages(
    session_id: str,
    owner_id: str = Depends(get_ai_owner_id),
):
    return {"messages": get_ai_service().get_messages(owner_id, session_id)}


@router.get("/sessions/{session_id}/permissions")
def get_ai_session_permissions(
    session_id: str,
    owner_id: str = Depends(get_ai_owner_id),
):
    return get_ai_service().get_session_permissions(owner_id, session_id)


@router.post("/sessions/{session_id}/permissions/{request_id}/reply")
def reply_ai_permission(
    session_id: str,
    request_id: str,
    payload: AiPermissionReplyRequest,
    owner_id: str = Depends(get_ai_owner_id),
):
    return get_ai_service().reply_permission(
        owner_id,
        session_id,
        request_id,
        payload.decision,
        message=payload.message,
    )


@router.post("/chat")
def chat_with_ai(
    payload: AiChatRequest,
    owner_id: str = Depends(get_ai_owner_id),
):
    service = get_ai_service()
    plan = service.prepare_chat(owner_id, payload.model_dump(exclude_unset=True))
    headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
        "X-AI-Session-ID": str(plan["session"]["id"]),
    }
    return StreamingResponse(
        service.stream_chat(plan),
        media_type="text/event-stream",
        headers=headers,
    )


@router.post("/sessions/{session_id}/regenerate")
def regenerate_ai_chat(
    session_id: str,
    payload: AiRegenerateRequest,
    owner_id: str = Depends(get_ai_owner_id),
):
    service = get_ai_service()
    plan = service.prepare_regenerate(
        owner_id,
        session_id,
        query=payload.query,
        locale=payload.locale,
        provider_id=payload.provider_id,
        model_id=payload.model_id,
        variant=payload.variant,
        page_context=payload.page_context.model_dump(exclude_none=True) if payload.page_context else None,
    )
    headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
        "X-AI-Session-ID": str(plan["session"]["id"]),
    }
    return StreamingResponse(
        service.stream_chat(plan),
        media_type="text/event-stream",
        headers=headers,
    )


@router.post("/abort")
def abort_ai_chat(
    payload: AiAbortRequest,
    owner_id: str = Depends(get_ai_owner_id),
):
    get_ai_service().abort(owner_id, payload.session_id)
    return {"ok": True}


@router.delete("/sessions/{session_id}")
def delete_ai_session(
    session_id: str,
    owner_id: str = Depends(get_ai_owner_id),
):
    get_ai_service().delete_session(owner_id, session_id)
    return {"ok": True}
