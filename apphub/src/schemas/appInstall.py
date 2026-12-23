import re
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, ValidationInfo, field_validator

from src.core.exception import CustomException


class Edition(BaseModel):
    dist: str = Field(..., description="The edition of the app", examples=["community"])
    version: str = Field(..., description="The version of the app", examples=["1.0.0", "latest"])

    @field_validator('dist')
    @classmethod
    def validate_dist(cls, v):
        if not v or not v.isascii() or not v[0].isalnum() or not all(char.isalnum() or char in "._-" for char in v):
            raise CustomException(400, "Invalid Request", "Invalid distribution identifier.")
        return v

    @field_validator('version')
    @classmethod
    def validate_fields(cls, v):
        if not v.strip():
            raise CustomException(400, "Invalid Request", "'version' cannot be empty.")
        return v


class InstallPortGroup(BaseModel):
    id: str
    mapped_port: int | None = Field(None, ge=1, le=65535)
    domains: list[str] = Field(default_factory=list)
    primary_domain: str | None = None


class RegistryAuth(BaseModel):
    username: str = Field(..., min_length=1, max_length=256)
    password: str = Field(..., min_length=1, max_length=1024)


class ExternalDatabaseConfig(BaseModel):
    driver: str = Field(..., min_length=1, max_length=64)
    host: str = Field(..., min_length=1, max_length=253)
    port: int = Field(..., ge=1, le=65535)
    database: Optional[str] = Field(None, max_length=128)
    user: str = Field(..., min_length=1, max_length=128)
    password: str = Field(..., min_length=1, max_length=1024)


class appInstall(BaseModel):
    app_name: str = Field(..., description="The name of the app", examples=["wordpress", "mysql"])
    edition: Edition = Field(
        ..., description="The edition of the app", json_schema_extra={"example": {"dist": "community", "version": "1.0.0"}}
    )
    app_id: str = Field(
        ...,
        description="The custom identifier for the application. It must be a combination of 2 to 20 lowercase letters and numbers, and cannot start with a number.",
        json_schema_extra={"example": "wordpress"},
    )
    proxy_enabled: bool = Field(
        ...,
        description="""Whether to enable proxy for the app:  
        If true,the app will be accessed through the proxy server,  
        If false, the app will be accessed through the port of the host machine.""",
        json_schema_extra={"example": True},
    )
    domain_names: Optional[List[str]] = Field(
        ...,
        description="""The domain or IP for the app:  
        If proxy_enabled is true, provide the domain name.The first domain name will be used as the primary domain name.(e.g., ["wordpress.example1.com", "wordpress.example2.com"])
        If proxy_enabled is false, provide the host machine's IP address.(e.g., ["192.168.1.1"])""",
        json_schema_extra={"example": ["wordpress.example1.com", "wordpress.example2.com"]},
    )
    settings: Optional[dict] = Field(
        None, description="The settings for the app", json_schema_extra={"example": {"W9_HTTP_PORT_SET": "9001"}}
    )
    profile: Optional[str] = Field(None, description="Optional locally published installation profile")
    external_databases: Optional[dict[str, ExternalDatabaseConfig]] = Field(
        None,
        description="V3 external database selections keyed by database service key.",
    )
    port_groups: list[InstallPortGroup] | None = None
    direct_host: str | None = Field(None, max_length=253)
    package_revision: str | None = Field(None, pattern=r"^[0-9a-f]{64}$")
    registry_auth: RegistryAuth | None = None

    @field_validator('app_name')
    @classmethod
    def validate_app_name(cls, v):
        if not v.strip():
            raise CustomException(400, "Invalid Request", "'app_name' cannot be empty.")
        return v

    @field_validator('app_id')
    @classmethod
    def validate_app_id(cls, v):
        pattern = re.compile("^[a-z][a-z0-9]{1,19}$")
        if not pattern.match(v):
            raise CustomException(
                400,
                "Invalid Request",
                "The app_id must be a combination of 2 to 20 lowercase letters and numbers, and cannot start with a number.",
            )
        return v

    @field_validator('profile')
    @classmethod
    def validate_profile(cls, v):
        if v is None:
            return v
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", v):
            raise CustomException(400, "Invalid Request", "Invalid installation profile.")
        return v

    @field_validator('external_databases')
    @classmethod
    def validate_external_databases(cls, v):
        if v is None:
            return v
        for service in v:
            if not isinstance(service, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", service):
                raise CustomException(400, "Invalid Request", "Invalid external database service.")
        return v

    @field_validator('domain_names')
    @classmethod
    def validate_domain_names(cls, v: list[str], info: ValidationInfo) -> list[str]:
        # pydantic v2 没有 each_item：先逐个元素校验，再做列表级判断
        for item in v:
            if not item.strip():
                raise CustomException(400, "Invalid Request", "domain_names' cannot be empty string.")

        if not v and info.data.get('proxy_enabled'):
            raise CustomException(400, "Invalid Request", "domain_names' cannot be empty.")

        values = info.data or {}
        if 'proxy_enabled' in values:
            if not values['proxy_enabled'] and v and len(v) > 1:
                raise CustomException(400, "Invalid Request", "When proxy is disabled, you can only provide one IP address.")

            if v and len(set(v)) != len(v):
                raise CustomException(
                    400, "Invalid Request", "Duplicate entries found in 'domain_names'. All domains must be unique."
                )
        return v


class ExternalDatabaseConnectionTestRequest(BaseModel):
    app_name: str = Field(..., min_length=1)
    app_origin: Literal["local"] | None = None
    app_version: str = Field(..., min_length=1)
    profile: Optional[str] = Field(None, min_length=1)
    service: Optional[str] = Field(None, min_length=1)
    driver: Optional[str] = Field(None, min_length=1)
    database: Optional[str] = Field(None, min_length=1)
    host: str = Field(..., min_length=1)
    port: int = Field(..., ge=1, le=65535)
    database_name: Optional[str] = Field(None, min_length=1)
    username: str = Field(..., min_length=1)
    password: str = Field(..., min_length=1)
