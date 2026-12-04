from __future__ import annotations

from typing import Literal

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from vibe_studio import operations
from vibe_studio.api.deps import DB, User
from vibe_studio.api.schemas import ApiModel
from vibe_studio.api.serializers import iso, operation_out
from vibe_studio.auth import CurrentUser
from vibe_studio.db.models import Approval, PullRequest, Release
from vibe_studio.github import publishing as svc
from vibe_studio.services.access import get_project

router = APIRouter(tags=["publishing"])


class PublishIn(ApiModel):
    summary: str | None = Field(default=None, max_length=2000)


class ApprovalIn(ApiModel):
    decision: Literal["approved", "rejected"]
    comment: str | None = Field(default=None, max_length=2000)
    admin_override: bool = False


def _accepted(body: dict, op_id: str | None) -> JSONResponse:
    headers = {"Location": f"/api/operations/{op_id}"} if op_id else {}
    return JSONResponse(body, status_code=202, headers=headers)


def release_out(r: Release) -> dict:
    return {"id": r.id, "number": r.number, "featureBranch": r.feature_branch, "releaseBranch": r.release_branch,
            "state": r.state, "versionId": r.version_id, "createdAt": iso(r.created_at), "liveAt": iso(r.live_at)}


def pr_out(pr: PullRequest, release_number: int | None) -> dict:
    return {"id": pr.id, "releaseNumber": release_number, "kind": pr.kind, "number": pr.number, "url": pr.url,
            "title": pr.title or "", "head": pr.head, "base": pr.base, "headSha": pr.head_sha or "", "state": pr.state,
            "reviewState": pr.review_state, "checksState": pr.checks_state, "reviewers": pr.reviewers or [],
            "lastReviewComment": pr.last_review_comment, "updatedAt": iso(pr.updated_at)}


def approval_out(a: Approval) -> dict:
    return {"id": a.id, "releaseNumber": a.release_number, "decision": a.decision, "comment": a.comment,
            "approverEmail": a.approver_email, "at": iso(a.at), "adminOverride": a.admin_override}


@router.post("/projects/{projectId}/publish", operation_id="publishProject", status_code=202)
def publish(projectId: str, body: PublishIn | None = None, user: CurrentUser = User,
            db: Session = DB) -> JSONResponse:
    p, roles = get_project(db, user, projectId)
    op = svc.start_publish(db, user, p, roles, body.summary if body else None)
    db.commit()
    operations.schedule(op.id)
    return _accepted(operation_out(op), op.id)


@router.get("/projects/{projectId}/releases", operation_id="listReleases")
def releases(projectId: str, user: CurrentUser = User, db: Session = DB) -> dict:
    p, _ = get_project(db, user, projectId)
    rows = db.scalars(select(Release).where(Release.project_id == p.id).order_by(Release.number.desc()))
    return {"items": [release_out(r) for r in rows]}


@router.get("/projects/{projectId}/pull-requests", operation_id="listPullRequests")
def pull_requests(projectId: str, user: CurrentUser = User, db: Session = DB) -> dict:
    p, _ = get_project(db, user, projectId)
    nums = {r.id: r.number for r in db.scalars(select(Release).where(Release.project_id == p.id))}
    rows = db.scalars(select(PullRequest).where(PullRequest.project_id == p.id)
                      .order_by(PullRequest.updated_at.desc(), PullRequest.number.desc()))
    return {"items": [pr_out(x, nums.get(x.release_id)) for x in rows]}


@router.get("/projects/{projectId}/approvals", operation_id="listApprovals")
def list_approvals(projectId: str, user: CurrentUser = User, db: Session = DB) -> dict:
    p, _ = get_project(db, user, projectId)
    rows = db.scalars(select(Approval).where(Approval.project_id == p.id).order_by(Approval.at.desc()))
    return {"items": [approval_out(a) for a in rows]}


@router.post("/projects/{projectId}/approvals", operation_id="decideApproval", status_code=202)
def decide(projectId: str, body: ApprovalIn, user: CurrentUser = User, db: Session = DB) -> JSONResponse:
    p, roles = get_project(db, user, projectId)
    approval, op = svc.decide(db, user, p, roles, decision=body.decision, comment=body.comment,
                              admin_override=body.admin_override)
    db.commit()
    out = {"approval": approval_out(approval)}
    if op is not None:
        operations.schedule(op.id)
        out["operation"] = operation_out(op)
    return _accepted(out, op.id if op else None)


@router.post("/projects/{projectId}/promote/retry", operation_id="retryPromotion", status_code=202)
def retry_promotion(projectId: str, user: CurrentUser = User, db: Session = DB) -> JSONResponse:
    p, roles = get_project(db, user, projectId)
    op = svc.start_retry_promotion(db, user, p, roles)
    db.commit()
    operations.schedule(op.id)
    return _accepted(operation_out(op), op.id)


@router.post("/projects/{projectId}/staging/retry", operation_id="retryStaging", status_code=202)
def retry_staging(projectId: str, user: CurrentUser = User, db: Session = DB) -> JSONResponse:
    p, roles = get_project(db, user, projectId)
    op = svc.start_retry_staging(db, user, p, roles)
    db.commit()
    operations.schedule(op.id)
    return _accepted(operation_out(op), op.id)
