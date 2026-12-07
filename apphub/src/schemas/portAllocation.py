from typing import Literal, Optional

from pydantic import BaseModel, Field

PortProtocol = Literal["tcp", "udp"]


class PortSuggestItem(BaseModel):
    key: str = Field(..., title="Install setting key that needs a host port")
    protocols: list[PortProtocol] | None = Field(None, min_length=1, max_length=2, title="Protocols that must share one port")


class PortSuggestRequest(BaseModel):
    ports: list[PortSuggestItem] = Field(..., title="Install setting keys in display order")
    # Ports the dialog already shows; they are claimed even before the install request.
    exclude: list[int] = Field(default_factory=list, title="Host ports to avoid")


class PortSuggestResult(BaseModel):
    key: str = Field(..., title="Install setting key")
    port: Optional[int] = Field(None, title="Assigned free host port, None when the range is exhausted")


class PortSuggestResponse(BaseModel):
    suggestions: list[PortSuggestResult] = Field(..., title="Port suggestions aligned with the request order")


class PortCheckResult(BaseModel):
    port: int = Field(..., title="Checked host port")
    available: bool = Field(..., title="Whether the host port is free")
    reason: Optional[str] = Field(None, title="Claimed by: container or installing")


class PortCheckResponse(BaseModel):
    results: list[PortCheckResult] = Field(..., title="Port check results aligned with the request order")
