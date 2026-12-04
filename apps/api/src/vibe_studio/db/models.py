"""Modelo de domínio (docs/ARCHITECTURE.md §5). SQLite (dev/testes) e Postgres/Lakebase (produção).

Tabelas de T5–T7 (mensagens, turns, versões, releases, PRs, deployments) já estão aqui para que a migração
inicial seja única; a lógica delas é implementada nas respectivas tarefas.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy import false as sa_false
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from vibe_studio.db.types import UTCDateTime, utcnow
from vibe_studio.ids import uuid7


class Base(DeclarativeBase):
    type_annotation_map = {datetime: UTCDateTime, dict[str, Any]: JSON, list[Any]: JSON}  # noqa: RUF012


def _id() -> Mapped[str]:
    return mapped_column(String(36), primary_key=True, default=uuid7)


def _created() -> Mapped[datetime]:
    return mapped_column(default=utcnow)


class Area(Base):
    __tablename__ = "areas"
    id: Mapped[str] = _id()
    name: Mapped[str] = mapped_column(String(80))
    slug: Mapped[str] = mapped_column(String(30), unique=True)
    description: Mapped[str | None] = mapped_column(Text)
    github_owner: Mapped[str] = mapped_column(String(100))
    databricks_host: Mapped[str | None] = mapped_column(String(255))
    default_catalog: Mapped[str | None] = mapped_column(String(255))
    default_schema: Mapped[str | None] = mapped_column(String(255))
    default_warehouse_id: Mapped[str | None] = mapped_column(String(64))
    staging_workspace_host: Mapped[str | None] = mapped_column(String(255))
    prod_workspace_host: Mapped[str | None] = mapped_column(String(255))
    tech_review_team: Mapped[str | None] = mapped_column(String(140))
    staging_warehouse_id: Mapped[str | None] = mapped_column(String(64))  # só se staging for outro workspace
    prod_warehouse_id: Mapped[str | None] = mapped_column(String(64))     # só se prod for outro workspace
    archived_at: Mapped[datetime | None] = mapped_column()  # DELETE /areas: some das listas (auditoria preservada)
    created_by: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = _created()

    members: Mapped[list[AreaMember]] = relationship(back_populates="area", cascade="all, delete-orphan")


class AreaMember(Base):
    __tablename__ = "area_members"
    area_id: Mapped[str] = mapped_column(ForeignKey("areas.id", ondelete="CASCADE"), primary_key=True)
    user_email: Mapped[str] = mapped_column(String(255), primary_key=True)
    display_name: Mapped[str | None] = mapped_column(String(255))
    roles: Mapped[list[Any]] = mapped_column(default=list)
    area: Mapped[Area] = relationship(back_populates="members")

    __table_args__ = (Index("ix_area_members_email", "user_email"),)


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[str] = _id()
    area_id: Mapped[str] = mapped_column(ForeignKey("areas.id"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    slug: Mapped[str] = mapped_column(String(20), unique=True)
    description: Mapped[str | None] = mapped_column(Text)
    template_id: Mapped[str] = mapped_column(String(64), default="appkit-default")
    options: Mapped[dict[str, Any]] = mapped_column(default=dict)
    repo_visibility: Mapped[str] = mapped_column(String(16), default="private")
    repo_owner: Mapped[str | None] = mapped_column(String(100))
    repo_name: Mapped[str | None] = mapped_column(String(100))
    repo_url: Mapped[str | None] = mapped_column(String(500))
    repo_default_branch: Mapped[str | None] = mapped_column(String(100))
    repo_github_id: Mapped[int | None] = mapped_column(BigInteger)
    repo_owner_github_id: Mapped[int | None] = mapped_column(BigInteger)
    main_seen_sha: Mapped[str | None] = mapped_column(String(40))  # C3c: último commit de main já auditado
    protection_version: Mapped[int | None] = mapped_column(Integer)  # versão das proteções aplicadas ao repo
    deploy_identities: Mapped[dict[str, Any] | None] = mapped_column(JSON)  # C5b: {env: {clientId, spId, policyId}}
    app_name_dev: Mapped[str] = mapped_column(String(30))
    app_name_staging: Mapped[str] = mapped_column(String(30))
    app_name_prod: Mapped[str] = mapped_column(String(30))

    state: Mapped[str] = mapped_column(String(32), index=True)
    state_before_publish: Mapped[str | None] = mapped_column(String(32))  # destino de '@origin'
    state_changed_at: Mapped[datetime] = _created()
    stage_completed_at: Mapped[dict[str, Any]] = mapped_column(default=dict)  # {"1": iso, ...}
    last_error: Mapped[dict[str, Any] | None] = mapped_column(JSON)

    current_release_number: Mapped[int] = mapped_column(Integer, default=1)
    draft_version_id: Mapped[str | None] = mapped_column(String(36))
    published_version_id: Mapped[str | None] = mapped_column(String(36))
    live_version_number: Mapped[int | None] = mapped_column(Integer)
    active_turn_id: Mapped[str | None] = mapped_column(String(36))
    active_operation_id: Mapped[str | None] = mapped_column(String(36))

    created_by: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
    archived_at: Mapped[datetime | None] = mapped_column()
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    __mapper_args__ = {"version_id_col": row_version}  # noqa: RUF012


class DataSource(Base):
    __tablename__ = "data_sources"
    id: Mapped[str] = _id()
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    table_full_name: Mapped[str] = mapped_column(String(767))
    warehouse_id: Mapped[str | None] = mapped_column(String(64))
    columns_snapshot: Mapped[list[Any]] = mapped_column(default=list)
    added_by: Mapped[str] = mapped_column(String(255))
    added_at: Mapped[datetime] = _created()
    __table_args__ = (UniqueConstraint("project_id", "table_full_name"),)


class Message(Base):
    __tablename__ = "messages"
    id: Mapped[str] = _id()
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text)
    author: Mapped[str | None] = mapped_column(String(255))
    turn_id: Mapped[str | None] = mapped_column(String(36))
    version_id: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[datetime] = _created()


class Turn(Base):
    __tablename__ = "turns"
    id: Mapped[str] = _id()
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    user_message_id: Mapped[str | None] = mapped_column(String(36))
    status: Mapped[str] = mapped_column(String(16), default="queued")
    base_version_id: Mapped[str | None] = mapped_column(String(36))
    result_version_id: Mapped[str | None] = mapped_column(String(36))
    error: Mapped[str | None] = mapped_column(Text)
    cancel_requested: Mapped[bool] = mapped_column(default=False, server_default=sa_false())
    created_by: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = _created()
    started_at: Mapped[datetime | None] = mapped_column()
    finished_at: Mapped[datetime | None] = mapped_column()


class TurnEvent(Base):
    __tablename__ = "turn_events"
    turn_id: Mapped[str] = mapped_column(ForeignKey("turns.id", ondelete="CASCADE"), primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, primary_key=True)
    type: Mapped[str] = mapped_column(String(32))
    data: Mapped[dict[str, Any]] = mapped_column(default=dict)
    at: Mapped[datetime] = _created()


class FileBlob(Base):
    __tablename__ = "file_blobs"
    sha256: Mapped[str] = mapped_column(String(64), primary_key=True)
    size: Mapped[int] = mapped_column(Integer)
    content: Mapped[bytes] = mapped_column(LargeBinary)


class AppVersion(Base):
    __tablename__ = "app_versions"
    id: Mapped[str] = _id()
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    number: Mapped[int] = mapped_column(Integer)
    parent_id: Mapped[str | None] = mapped_column(String(36))
    source: Mapped[str] = mapped_column(String(16))
    summary: Mapped[str | None] = mapped_column(Text)
    stats: Mapped[dict[str, Any]] = mapped_column(default=dict)
    created_by: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = _created()
    commit_sha: Mapped[str | None] = mapped_column(String(40))
    __table_args__ = (UniqueConstraint("project_id", "number"),)


class VersionFile(Base):
    __tablename__ = "version_files"
    version_id: Mapped[str] = mapped_column(ForeignKey("app_versions.id", ondelete="CASCADE"),
                                            primary_key=True)
    path: Mapped[str] = mapped_column(String(1024), primary_key=True)
    blob_sha: Mapped[str] = mapped_column(ForeignKey("file_blobs.sha256"))
    size: Mapped[int] = mapped_column(Integer)
    mode: Mapped[str] = mapped_column(String(6), default="100644")


class Release(Base):
    __tablename__ = "releases"
    id: Mapped[str] = _id()
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    number: Mapped[int] = mapped_column(Integer)
    feature_branch: Mapped[str] = mapped_column(String(100))
    release_branch: Mapped[str] = mapped_column(String(100))
    state: Mapped[str] = mapped_column(String(16), default="open")
    version_id: Mapped[str | None] = mapped_column(String(36))
    publishers: Mapped[list[Any]] = mapped_column(default=list)  # e-mails de quem publicou commits (C4)
    last_pushed_sha: Mapped[str | None] = mapped_column(String(40))  # último commit da plataforma em feature/vN
    created_at: Mapped[datetime] = _created()
    live_at: Mapped[datetime | None] = mapped_column()
    __table_args__ = (UniqueConstraint("project_id", "number"),)


class PullRequest(Base):
    __tablename__ = "pull_requests"
    id: Mapped[str] = _id()
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    release_id: Mapped[str] = mapped_column(ForeignKey("releases.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(32))
    number: Mapped[int] = mapped_column(BigInteger)
    url: Mapped[str] = mapped_column(String(500))
    title: Mapped[str | None] = mapped_column(String(500))
    head: Mapped[str] = mapped_column(String(100))
    base: Mapped[str] = mapped_column(String(100))
    head_sha: Mapped[str | None] = mapped_column(String(40))
    state: Mapped[str] = mapped_column(String(16), default="open")
    review_state: Mapped[str] = mapped_column(String(32), default="pending")
    checks_state: Mapped[str] = mapped_column(String(16), default="pending")
    reviewers: Mapped[list[Any]] = mapped_column(default=list)
    last_review_comment: Mapped[str | None] = mapped_column(Text)
    merge_sha: Mapped[str | None] = mapped_column(String(40))
    last_review_id: Mapped[int | None] = mapped_column(BigInteger)  # última review já processada pelo Syncer
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class Approval(Base):
    __tablename__ = "approvals"
    id: Mapped[str] = _id()
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    release_id: Mapped[str | None] = mapped_column(ForeignKey("releases.id", ondelete="CASCADE"))
    release_number: Mapped[int] = mapped_column(Integer)
    decision: Mapped[str] = mapped_column(String(16))
    comment: Mapped[str | None] = mapped_column(Text)
    admin_override: Mapped[bool] = mapped_column(default=False)
    approver_email: Mapped[str] = mapped_column(String(255))
    at: Mapped[datetime] = _created()


class Deployment(Base):
    __tablename__ = "deployments"
    id: Mapped[str] = _id()
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    environment: Mapped[str] = mapped_column(String(16))
    version_id: Mapped[str | None] = mapped_column(String(36))
    release_number: Mapped[int | None] = mapped_column(Integer)
    commit_sha: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(16), default="pending")
    app_name: Mapped[str | None] = mapped_column(String(30))
    url: Mapped[str | None] = mapped_column(String(500))
    workflow_run_url: Mapped[str | None] = mapped_column(String(500))
    workflow_run_id: Mapped[int | None] = mapped_column(BigInteger)  # ids do Actions passam de 2^31
    message: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column()
    finished_at: Mapped[datetime | None] = mapped_column()
    last_viewed_at: Mapped[datetime | None] = mapped_column()  # prévia: desligar após inatividade
    created_at: Mapped[datetime] = _created()
    __table_args__ = (Index("ix_deployments_project_env", "project_id", "environment"),)


class Operation(Base):
    __tablename__ = "operations"
    id: Mapped[str] = _id()
    project_id: Mapped[str | None] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16), default="pending")
    progress: Mapped[int] = mapped_column(Integer, default=0)
    step: Mapped[str | None] = mapped_column(String(255))
    params: Mapped[dict[str, Any]] = mapped_column(default=dict)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    error: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    created_by: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = _created()
    started_at: Mapped[datetime | None] = mapped_column()
    finished_at: Mapped[datetime | None] = mapped_column()


class Activity(Base):
    __tablename__ = "activities"
    id: Mapped[str] = _id()
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    at: Mapped[datetime] = _created()
    actor: Mapped[str] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(500))
    details: Mapped[dict[str, Any] | None] = mapped_column(JSON)
