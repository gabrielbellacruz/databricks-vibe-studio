"""Corpos de requisição (camelCase) conforme contracts/openapi.yaml. Respostas são montadas em serializers."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field
from pydantic.alias_generators import to_camel

Role = Literal["maker", "tech_reviewer", "business_approver", "admin"]


class ApiModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="ignore",
                              str_strip_whitespace=True)


TEAM = r"^@[A-Za-z0-9-]+(/[A-Za-z0-9._-]+)?$"
# Workspace Databricks na AWS (escopo do produto): https://<nome>.cloud.databricks.com (ou .us, GovCloud)
HOST = r"^https://[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.cloud\.databricks\.(com|us)/?$"


class AreaCreate(ApiModel):
    name: str = Field(min_length=2, max_length=80)
    slug: str = Field(pattern=r"^[a-z0-9-]{2,30}$")
    description: str | None = Field(default=None, max_length=500)
    github_owner: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
    default_catalog: str | None = None
    default_schema: str | None = None
    default_warehouse_id: str | None = None
    staging_workspace_host: str | None = Field(default=None, pattern=HOST)
    prod_workspace_host: str | None = Field(default=None, pattern=HOST)
    tech_review_team: str | None = Field(default=None, pattern=TEAM)
    staging_warehouse_id: str | None = Field(default=None, max_length=64)
    prod_warehouse_id: str | None = Field(default=None, max_length=64)


class AreaUpdate(ApiModel):
    name: str | None = Field(default=None, min_length=2, max_length=80)
    description: str | None = Field(default=None, max_length=500)
    default_catalog: str | None = None
    default_schema: str | None = None
    default_warehouse_id: str | None = None
    staging_workspace_host: str | None = Field(default=None, pattern=HOST)
    prod_workspace_host: str | None = Field(default=None, pattern=HOST)
    tech_review_team: str | None = Field(default=None, pattern=TEAM)
    staging_warehouse_id: str | None = Field(default=None, max_length=64)
    prod_warehouse_id: str | None = Field(default=None, max_length=64)


class AreaMemberIn(ApiModel):
    email: EmailStr
    display_name: str | None = None
    roles: list[Role] = Field(min_length=1)


class AreaMembersIn(ApiModel):
    items: list[AreaMemberIn]


class ProjectCreate(ApiModel):
    area_id: str
    name: str = Field(min_length=2, max_length=80)
    slug: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9-]{1,19}$")
    description: str | None = Field(default=None, max_length=2000)
    template_id: str = "appkit-default"
    options: dict[str, Any] | None = None
    repo_visibility: Literal["private", "internal", "public"] | None = None  # padrão: VS_DEFAULT_REPO_VISIBILITY


class ProjectUpdate(ApiModel):
    name: str | None = Field(default=None, min_length=2, max_length=80)
    description: str | None = Field(default=None, max_length=2000)
