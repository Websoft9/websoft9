from pydantic import BaseModel, Field


class DomainCheckRequest(BaseModel):
    """Domains to verify, plus the host whose addresses count as "this platform"."""

    domains: list[str] = Field(default_factory=list)
    expected_host: str | None = None
    fresh: bool = False
    exclude_app: str | None = None
    exclude_proxy_id: int | None = Field(default=None, gt=0)
    availability_only: bool = False


class DomainExpected(BaseModel):
    host: str | None = None
    ips: list[str] = Field(default_factory=list)
    source: str | None = None


class DomainRecords(BaseModel):
    a: list[str] = Field(default_factory=list)
    aaaa: list[str] = Field(default_factory=list)
    cname: list[str] = Field(default_factory=list)


class DomainCheckResult(BaseModel):
    domain: str
    status: str
    records: DomainRecords = Field(default_factory=DomainRecords)
    message: str | None = None
    resolver: str | None = None
    cached: bool = False


class DomainCheckResponse(BaseModel):
    expected: DomainExpected = Field(default_factory=DomainExpected)
    results: list[DomainCheckResult] = Field(default_factory=list)
