from typing import Annotated, Literal, Optional

from pydantic import BaseModel, Field, field_validator

from src.core.exception import CustomException
from src.schemas.proxyHosts import ProxyHost

# Service packages declare the roles an endpoint serves (web, admin, dashboard, api, db, ...).
# Keep them as short lowercase tokens so labels can be rendered without trusting template text.
AccessRole = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{0,31}$")]


class AppAccessCandidate(BaseModel):
    container_name: str = Field(..., description="Container name")
    forward_host: str = Field(..., description="Forward host used by Nginx Proxy Manager")
    forward_port: int = Field(..., description="Target port inside the selected container")
    published_ports: list[str] = Field(default_factory=list, description="Published port pairs like 8080:80")


class AppAccessProfile(BaseModel):
    enabled: bool = Field(default=False, description="Whether this app exposes a web entry")
    source: Literal["builtin", "profile", "unknown"] = Field(default="unknown")
    locked: bool = Field(
        default=False, description="Whether the target is inferred from built-in app metadata and cannot be edited"
    )
    forward_host: Optional[str] = Field(default=None, description="Forward host for the proxy target")
    forward_port: Optional[int] = Field(default=None, description="Forward port for the proxy target")
    forward_scheme: Literal["http", "https"] = Field(default="http")
    default_scheme: Literal["http", "https"] = Field(default="http")
    require_https: bool = Field(default=False)


class AppCredentialDescriptor(BaseModel):
    field: str
    source: Literal["container-file", "container-log", "instance-config"]
    kind: Literal["initial", "login"] = "login"
    note: Optional[str] = None
    roles: list[AccessRole] = Field(default_factory=list)


class AppCredentialResult(BaseModel):
    field: str
    source: Literal["container-file", "container-log", "instance-config"]
    status: Literal["ready", "unavailable", "error"]
    content: Optional[str] = None
    error_code: Optional[str] = None


class AppCliCommand(BaseModel):
    id: str
    command: str
    field: Literal["password", "token"] = "token"
    action: Literal["read", "generate", "set"] = "read"


class AppCliCommandResult(BaseModel):
    command: str
    status: Literal["ready", "error"]
    output: Optional[str] = None
    error_code: Optional[str] = None


class AppCliCommandRequest(BaseModel):
    command: str = Field(..., min_length=1, max_length=256)


class AppServiceAccessEntry(BaseModel):
    role: AccessRole
    url: str
    direct_url: str | None = None


class AppServiceAccessGroup(BaseModel):
    service: str
    forward_host: str | None = None
    container_port: int | None
    protocol: str
    usage: str | None = None
    domain_scheme: Optional[Literal["http", "https"]] = None
    domain_updates_environment: bool = False
    can_set_primary_domain: bool = False
    mapped_port: int | None = None
    configured_port: int | None = None
    external_address: str | None = None
    internal_address: str | None = None
    database_like: bool = False
    schemes: list[str] = Field(default_factory=list)
    roles: list[AccessRole]
    entries: list[AppServiceAccessEntry]
    bindings: list[ProxyHost]
    primary_domain: str | None = None


class AppAccessOverviewResponse(BaseModel):
    app_id: str
    app_dist: Optional[str] = None
    requires_definition: bool = False
    profile: AppAccessProfile
    candidates: list[AppAccessCandidate] = Field(default_factory=list)
    proxy_hosts: list[ProxyHost] = Field(default_factory=list)
    service_entries: list[AppServiceAccessEntry] = Field(default_factory=list)
    service_groups: list[AppServiceAccessGroup] = Field(default_factory=list)
    service_purposes: dict[str, str] = Field(default_factory=dict)
    certificates: list[dict] = Field(default_factory=list)
    credentials: list[AppCredentialDescriptor] = Field(default_factory=list)
    cli_commands: list[AppCliCommand] = Field(default_factory=list)
    credential_login_help: Optional[str] = None


class AppAccessProfileUpdateRequest(BaseModel):
    enabled: bool = Field(default=True)
    forward_host: Optional[str] = Field(default=None)
    forward_port: Optional[int] = Field(default=None)
    forward_scheme: Literal["http", "https"] = Field(default="http")

    @field_validator("forward_port")
    @classmethod
    def validate_forward_port(cls, value: Optional[int]):
        if value is None:
            return value
        if value < 1 or value > 65535:
            raise CustomException(400, "Invalid Request", "forward_port must be between 1 and 65535")
        return value


class AppAccessDomainBindingRequest(BaseModel):
    domain_names: list[str] = Field(..., description="One or more domain names")
    certificate_id: Optional[int] = Field(default=None, description="Optional certificate id")
    ssl_forced: bool = Field(default=False, description="Whether HTTP should be redirected to HTTPS")
    proxy_id: Optional[int] = Field(default=None, description="Optional proxy host id to update")
    service: str | None = None
    container_port: int | None = Field(default=None, ge=1, le=65535)

    @field_validator("domain_names")
    @classmethod
    def validate_domain_names(cls, value: list[str]):
        normalized = [item.strip() for item in value if item and item.strip()]
        if not normalized:
            raise CustomException(400, "Invalid Request", "domain_names cannot be empty")
        if len(set(normalized)) != len(normalized):
            raise CustomException(400, "Invalid Request", "domain_names must be unique")
        return normalized


class AppAccessPortUpdate(BaseModel):
    service: str = Field(..., min_length=1, max_length=128, description="Compose service key")
    container_port: int = Field(..., ge=1, le=65535, description="Port inside the container")
    protocol: Literal["tcp", "udp"] = Field(default="tcp", description="Port protocol")
    mapped_port: Optional[int] = Field(
        ...,
        ge=1,
        le=65535,
        description="Host port to publish, or null to stop publishing the group",
    )

    @field_validator("service")
    @classmethod
    def validate_service(cls, value: str):
        normalized = value.strip()
        if not normalized:
            raise CustomException(400, "Invalid Request", "service cannot be empty")
        return normalized


class AppAccessPortsUpdateRequest(BaseModel):
    groups: list[AppAccessPortUpdate] = Field(
        ...,
        min_length=1,
        max_length=64,
        description="Host port changes to apply in one batch",
    )


class AppAccessRootUrlRequest(BaseModel):
    domain_name: str = Field(..., description="Domain name to persist as the app root URL")
    service: str | None = None
    container_port: int | None = Field(default=None, ge=1, le=65535)

    @field_validator("domain_name")
    @classmethod
    def validate_domain_name(cls, value: str):
        normalized = value.strip()
        if not normalized:
            raise CustomException(400, "Invalid Request", "domain_name cannot be empty")
        return normalized


class AppAccessCertificateRequest(BaseModel):
    email: str = Field(..., description="Let's Encrypt account email")
    domain_names: list[str] = Field(..., description="Certificate domain names")
    proxy_id: Optional[int] = Field(default=None, description="Optional proxy host to bind after issuing the certificate")

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str):
        email = value.strip()
        if not email or "@" not in email:
            raise CustomException(400, "Invalid Request", "email is invalid")
        return email

    @field_validator("domain_names")
    @classmethod
    def validate_certificate_domains(cls, value: list[str]):
        normalized = [item.strip() for item in value if item and item.strip()]
        if not normalized:
            raise CustomException(400, "Invalid Request", "domain_names cannot be empty")
        return normalized


class AppAccessCustomCertificateRequest(BaseModel):
    nice_name: str = Field(..., description="Display name for the certificate")
    certificate_pem: str = Field(..., description="PEM-encoded certificate content")
    key_pem: str = Field(..., description="PEM-encoded private key content")
    proxy_id: Optional[int] = Field(default=None, description="Optional proxy host to bind after uploading the certificate")
    domain_names: Optional[list[str]] = Field(default=None, description="Domain names to use for the proxy binding")

    @field_validator("nice_name")
    @classmethod
    def validate_nice_name(cls, value: str):
        if not value.strip():
            raise CustomException(400, "Invalid Request", "nice_name cannot be empty")
        return value.strip()

    @field_validator("certificate_pem")
    @classmethod
    def validate_certificate_pem(cls, value: str):
        stripped = value.strip()
        if not stripped or "BEGIN CERTIFICATE" not in stripped:
            raise CustomException(400, "Invalid Request", "certificate_pem must be a valid PEM-encoded certificate")
        return stripped

    @field_validator("key_pem")
    @classmethod
    def validate_key_pem(cls, value: str):
        stripped = value.strip()
        if not stripped or ("BEGIN" not in stripped and "PRIVATE KEY" not in stripped):
            raise CustomException(400, "Invalid Request", "key_pem must be a valid PEM-encoded private key")
        return stripped
