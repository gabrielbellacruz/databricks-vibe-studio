"""Configuração via variáveis de ambiente (ver docs/ARCHITECTURE.md §10 e .env.example)."""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[4]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="VS_", env_file=".env", extra="ignore")

    auth_mode: Literal["databricks_apps", "alb_oidc", "dev"] = "databricks_apps"
    dev_user: str = "dev@example.com"
    # `sqlite:///...`, `postgresql+psycopg://...` ou `lakebase`: monta a URL com PGHOST/PGUSER/PGDATABASE
    # (injetados pelo recurso `postgres` do Databricks App) e token OAuth do endpoint LAKEBASE_ENDPOINT
    # (ou VS_LAKEBASE_ENDPOINT), que o recurso NÃO injeta: o instalador grava no app.yaml (achado do T11).
    database_url: str = "sqlite:///./vibe-studio.db"
    database_schema: str = "vibe_studio"  # só Postgres; schema criado/possuído pelo SP do app

    llm_provider: Literal["databricks", "anthropic"] = "databricks"
    llm_endpoint: str | None = None          # endpoint do Model Serving (ex.: databricks-claude-opus-5-5)
    llm_model: str = "claude-opus-5-5"       # só para llm_provider=anthropic
    anthropic_api_key: SecretStr | None = Field(default=None, validation_alias="ANTHROPIC_API_KEY")
    llm_thinking: Literal["adaptive", "omit"] = "adaptive"
    llm_effort: Literal["low", "medium", "high", "xhigh", "max", ""] = "high"
    llm_max_tokens: int = 32000
    # Limites do turn (§12)
    agent_max_iterations: int = 25   # rodadas modelo→ferramentas por turn (§7.2)
    agent_max_tool_calls: int = 100  # teto de chamadas de ferramenta (leituras em paralelo contam)
    agent_max_seconds: int = 600
    agent_history_messages: int = 20
    # Verificação profunda opcional (tsc/vitest do template) no run_checks: diretório com node_modules
    agent_node_modules: Path | None = None

    github_auth: Literal["app", "token"] = "app"
    github_token: SecretStr | None = None
    github_app_id: str | None = None
    github_app_private_key: SecretStr | None = None
    github_installation_id: str | None = None
    template_repo: str | None = None
    tech_review_team: str | None = None           # @org/time ou @usuario (CODEOWNERS dos repos gerados)
    release_required_reviews: int = Field(default=1, ge=0, le=6)
    default_repo_visibility: Literal["private", "public", "internal"] = "private"
    # Variáveis dos GitHub Environments (SP de deploy por ambiente e audience do token OIDC = account id)
    staging_deploy_client_id: str | None = None   # SP único (instalações sem pool)
    prod_deploy_client_id: str | None = None
    # C5b: pools de SPs de deploy (`applicationId[:idNumérico]`, vírgula); policy por repo criada pela TI
    staging_deploy_client_ids: Annotated[list[str], NoDecode] = Field(default_factory=list)
    prod_deploy_client_ids: Annotated[list[str], NoDecode] = Field(default_factory=list)
    deploy_projects_per_sp: int = Field(default=18, ge=1, le=20)
    # marcador das federation policies e dos topics desta instalação (C5b/R11); formato §10, inválido = não sobe
    installation_id: str | None = Field(default=None, pattern=r"^[a-z0-9]{4,12}$")

    # D3: padrão = home do SP da plataforma (/Workspace/Users/<DATABRICKS_CLIENT_ID>/vibe-studio). Não use
    # /Workspace/Shared: herda `users: CAN_MANAGE` (código das prévias legível e gravável por todos).
    workspace_root: str | None = None
    default_warehouse_id: str | None = None  # depois do warehouse da área; antes do 1º serverless visível
    preview_idle_hours: float = 2.0
    platform_admins: Annotated[list[str], NoDecode] = Field(default_factory=list)
    sync_interval_seconds: int = 30

    # ALB OIDC (instalação AWS): região do ALB para buscar a chave pública e ARN esperado do signer.
    alb_region: str | None = None
    alb_arn: str | None = None

    # Somente local (exige auth_mode=dev): simula GitHub/Databricks para a UI funcionar sem integrações.
    simulate_integrations: bool = False
    # Somente local: com simulação ligada, a v1 é importada deste diretório (ex.: templates/app-template).
    template_dir: Path | None = None
    # Nº de workers para operações em background (202 + Operation).
    worker_threads: int = 4

    web_dist: Path = REPO_ROOT / "apps" / "web" / "dist"
    contracts_dir: Path = REPO_ROOT / "contracts"

    @field_validator("staging_deploy_client_ids", "prod_deploy_client_ids", mode="before")
    @classmethod
    def _parse_pool(cls, v: object) -> object:
        if isinstance(v, str):
            v = json.loads(v) if v.strip().startswith("[") else [x for x in v.split(",") if x.strip()]
        return [str(x).strip() for x in v] if isinstance(v, list) else v

    @field_validator("platform_admins", mode="before")
    @classmethod
    def _parse_admins(cls, v: object) -> object:
        """Aceita JSON (`["a@x.com"]`) ou lista separada por vírgula (`a@x.com,b@x.com`)."""
        if isinstance(v, str):
            v = v.strip()
            if not v:
                return []
            if v.startswith("["):
                v = json.loads(v)
            else:
                v = v.split(",")
        if isinstance(v, list):
            return [str(x).strip().lower() for x in v if str(x).strip()]
        return v

    @property
    def github_configured(self) -> bool:
        if self.github_auth == "token":
            return self.github_token is not None
        return bool(self.github_app_id and self.github_app_private_key and self.github_installation_id)

    def assert_pools(self) -> None:
        """F1: o mesmo SP não pode servir staging e prod (isolamento entre ambientes)."""
        stg = {e.split(":", 1)[0].strip().lower() for e in self.staging_deploy_client_ids}
        prd = {e.split(":", 1)[0].strip().lower() for e in self.prod_deploy_client_ids}
        both = stg & prd
        if both:
            raise RuntimeError(f"O mesmo service principal está nos pools de staging e prod: {sorted(both)}")

    def assert_safe(self) -> None:
        """Nunca subir em modo dev (nem com integrações simuladas) dentro de um Databricks App."""
        if self.auth_mode == "dev" and os.environ.get("DATABRICKS_APP_NAME"):
            raise RuntimeError("VS_AUTH_MODE=dev não é permitido em Databricks Apps")
        if self.simulate_integrations and self.auth_mode != "dev":
            raise RuntimeError("VS_SIMULATE_INTEGRATIONS=true só é permitido com VS_AUTH_MODE=dev")
        self.assert_pools()


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.assert_safe()
    return s
