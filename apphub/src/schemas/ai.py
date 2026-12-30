from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

AiScope = Literal["global", "appstore", "myapps"]
AiPermissionMode = Literal["ask", "auto"]


class AiIntegrationKeyConnectRequest(BaseModel):
    key: str = Field(min_length=1, max_length=2000)
    answer: Optional[dict[str, Any]] = None
    label: Optional[str] = Field(default=None, max_length=120)


class AiIntegrationMethodConnectRequest(BaseModel):
    method_id: str = Field(min_length=1, max_length=120)
    answer: Optional[dict[str, Any]] = None
    label: Optional[str] = Field(default=None, max_length=120)


class AiIntegrationOAuthCompleteRequest(BaseModel):
    code: Optional[str] = Field(default=None, max_length=2000)


class AiModelVisibilityUpdate(BaseModel):
    agent_id: Optional[str] = Field(default=None, max_length=64)
    provider_id: str = Field(min_length=1, max_length=128)
    model_id: Optional[str] = Field(default=None, max_length=256)
    enabled: bool


class AiSkillVisibilityUpdate(BaseModel):
    agent_id: Optional[str] = Field(default=None, max_length=64)
    skill_id: str = Field(min_length=1, max_length=128)
    enabled: bool


AiCustomProviderProtocol = Literal["openai-compatible", "openai-responses", "anthropic-compatible"]


class AiCustomModelInput(BaseModel):
    id: str = Field(min_length=1, max_length=200)
    name: Optional[str] = Field(default=None, max_length=120)
    context: Optional[int] = Field(default=None, ge=1, le=10_000_000)
    output: Optional[int] = Field(default=None, ge=1, le=10_000_000)


class AiCustomProviderPayload(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    protocol: AiCustomProviderProtocol = "openai-compatible"
    base_url: str = Field(min_length=1, max_length=500)
    api_key: Optional[str] = Field(default=None, max_length=2000)
    models: list[AiCustomModelInput] = Field(min_length=1, max_length=50)


class AiSessionCreateRequest(BaseModel):
    agent_id: Optional[str] = Field(default=None, max_length=64)
    scope: AiScope = "global"
    app_id: Optional[str] = Field(default=None, max_length=128)
    endpoint_id: Optional[int] = Field(default=None, ge=1)
    title: Optional[str] = Field(default=None, max_length=120)
    permission_mode: Optional[AiPermissionMode] = None


class AiSessionUpdateRequest(BaseModel):
    title: Optional[str] = Field(default=None, max_length=120)
    pinned: Optional[bool] = None
    permission_mode: Optional[AiPermissionMode] = None


class AiFileAttachment(BaseModel):
    uri: str = Field(min_length=1, max_length=30_000_000)
    name: Optional[str] = Field(default=None, max_length=255)
    description: Optional[str] = Field(default=None, max_length=500)


class AiPageContext(BaseModel):
    page: Optional[str] = Field(default=None, max_length=64)
    app_id: Optional[str] = Field(default=None, max_length=128)
    endpoint_id: Optional[int] = Field(default=None, ge=1)
    query: Optional[str] = Field(default=None, max_length=200)
    app_key: Optional[str] = Field(default=None, max_length=120)


class AiChatRequest(BaseModel):
    session_id: Optional[str] = Field(default=None, max_length=128)
    agent_id: Optional[str] = Field(default=None, max_length=64)
    permission_mode: Optional[AiPermissionMode] = None
    scope: Optional[AiScope] = None
    app_id: Optional[str] = Field(default=None, max_length=128)
    endpoint_id: Optional[int] = Field(default=None, ge=1)
    message: str = Field(min_length=1, max_length=4000)
    query: Optional[str] = Field(default=None, max_length=120)
    locale: Optional[str] = Field(default=None, max_length=16)
    provider_id: Optional[str] = Field(default=None, max_length=128)
    model_id: Optional[str] = Field(default=None, max_length=256)
    variant: Optional[str] = Field(default=None, max_length=64)
    page_context: Optional[AiPageContext] = None
    files: list[AiFileAttachment] = Field(default_factory=list, max_length=5)


class AiAbortRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=128)


class AiRegenerateRequest(BaseModel):
    query: Optional[str] = Field(default=None, max_length=120)
    locale: Optional[str] = Field(default=None, max_length=16)
    provider_id: Optional[str] = Field(default=None, max_length=128)
    model_id: Optional[str] = Field(default=None, max_length=256)
    variant: Optional[str] = Field(default=None, max_length=64)
    page_context: Optional[AiPageContext] = None


class AiMcpToolCallRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=256)
    tool_name: str = Field(min_length=1, max_length=128)
    arguments: Optional[dict[str, Any]] = None


class AiPermissionReplyRequest(BaseModel):
    decision: Literal["once", "always", "reject"]
    message: Optional[str] = Field(default=None, max_length=2000)
