from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from src.core.exception import CustomException
from src.schemas.ai import (
    AiAbortRequest,
    AiChatRequest,
    AiCustomProviderUpdate,
    AiIntegrationKeyConnectRequest,
    AiIntegrationMethodConnectRequest,
    AiIntegrationOAuthCompleteRequest,
    AiModelVisibilityUpdate,
    AiRegenerateRequest,
    AiSessionCreateRequest,
    AiSessionUpdateRequest,
)
from src.services.ai_assistant import AiAssistantService
from src.services.product_auth import ProductAuthService, get_product_session_token

router = APIRouter(prefix="/ai")
_service: Optional[AiAssistantService] = None


def get_ai_service() -> AiAssistantService:
    global _service
    if _service is None:
        _service = AiAssistantService()
    return _service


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
def list_ai_models():
    return get_ai_service().list_models()


@router.patch("/models/visibility")
def update_ai_model_visibility(
    payload: AiModelVisibilityUpdate,
    _owner_id: str = Depends(get_ai_owner_id),
):
    return get_ai_service().update_model_visibility(
        provider_id=payload.provider_id,
        model_id=payload.model_id,
        enabled=payload.enabled,
    )


@router.get("/provider")
def get_ai_provider(_owner_id: str = Depends(get_ai_owner_id)):
    return {"provider": get_ai_service().get_custom_provider()}


@router.put("/provider")
def update_ai_provider(
    payload: AiCustomProviderUpdate,
    _owner_id: str = Depends(get_ai_owner_id),
):
    return get_ai_service().configure_custom_provider(
        base_url=payload.base_url,
        model_id=payload.model_id,
        model_name=payload.model_name,
        api_key=payload.api_key,
    )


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
    )


@router.get("/sessions")
def list_ai_sessions(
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
    )


@router.get("/sessions/{session_id}/messages")
def get_ai_session_messages(
    session_id: str,
    owner_id: str = Depends(get_ai_owner_id),
):
    return {"messages": get_ai_service().get_messages(owner_id, session_id)}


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
