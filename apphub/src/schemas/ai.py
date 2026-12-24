from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

AiScope = Literal["global", "appstore", "myapps"]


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
    provider_id: str = Field(min_length=1, max_length=128)
    model_id: Optional[str] = Field(default=None, max_length=256)
    enabled: bool


class AiCustomProviderUpdate(BaseModel):
    base_url: str = Field(min_length=1, max_length=500)
    model_id: str = Field(min_length=1, max_length=200)
    model_name: Optional[str] = Field(default=None, max_length=120)
    api_key: Optional[str] = Field(default=None, max_length=500)


class AiSessionCreateRequest(BaseModel):
    scope: AiScope = "global"
    app_id: Optional[str] = Field(default=None, max_length=128)
    endpoint_id: Optional[int] = Field(default=None, ge=1)
    title: Optional[str] = Field(default=None, max_length=120)


class AiSessionUpdateRequest(BaseModel):
    title: Optional[str] = Field(default=None, max_length=120)
    pinned: Optional[bool] = None


class AiFileAttachment(BaseModel):
    uri: str = Field(min_length=1, max_length=30_000_000)
    name: Optional[str] = Field(default=None, max_length=255)
    description: Optional[str] = Field(default=None, max_length=500)


class AiChatRequest(BaseModel):
    session_id: Optional[str] = Field(default=None, max_length=128)
    scope: Optional[AiScope] = None
    app_id: Optional[str] = Field(default=None, max_length=128)
    endpoint_id: Optional[int] = Field(default=None, ge=1)
    message: str = Field(min_length=1, max_length=4000)
    query: Optional[str] = Field(default=None, max_length=120)
    locale: Optional[str] = Field(default=None, max_length=16)
    provider_id: Optional[str] = Field(default=None, max_length=128)
    model_id: Optional[str] = Field(default=None, max_length=256)
    files: list[AiFileAttachment] = Field(default_factory=list, max_length=5)


class AiAbortRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=128)


class AiRegenerateRequest(BaseModel):
    query: Optional[str] = Field(default=None, max_length=120)
    locale: Optional[str] = Field(default=None, max_length=16)
    provider_id: Optional[str] = Field(default=None, max_length=128)
    model_id: Optional[str] = Field(default=None, max_length=256)
