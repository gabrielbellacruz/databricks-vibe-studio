"""Versões e arquivos do rascunho (somente leitura) + restaurar versão. C7: paths normalizados."""

from __future__ import annotations

import base64
import difflib

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from vibe_studio import hooks
from vibe_studio.agent.paths import WritePolicy, language_of, normalize_path
from vibe_studio.api.deps import DB, User
from vibe_studio.api.pagination import paginate
from vibe_studio.api.serializers_chat import version_out
from vibe_studio.auth import CurrentUser
from vibe_studio.db.models import Activity, AppVersion, FileBlob, Project, Turn, VersionFile
from vibe_studio.errors import ApiError, not_found
from vibe_studio.journey.view import compute_actions
from vibe_studio.services.access import get_project
from vibe_studio.services.versions import create_version, load_files, version_files

router = APIRouter(tags=["files"])


def _version(db: Session, p: Project, version_id: str) -> AppVersion:
    vid = p.draft_version_id if version_id == "draft" else version_id
    v = db.get(AppVersion, vid) if vid else None
    if v is None or v.project_id != p.id:
        raise not_found("Versão")
    return v


def _policy(db: Session, version_id: str) -> WritePolicy:
    row = db.execute(select(FileBlob.content).join(VersionFile, VersionFile.blob_sha == FileBlob.sha256)
                     .where(VersionFile.version_id == version_id, VersionFile.path == "vibe.project.json")).first()
    return WritePolicy.from_manifest(row[0] if row else None)


@router.get("/projects/{projectId}/versions", operation_id="listVersions")
def list_versions(projectId: str, cursor: str | None = None, limit: int = Query(50, ge=1, le=200),
                  user: CurrentUser = User, db: Session = DB) -> dict:
    p, _ = get_project(db, user, projectId)
    rows, nxt = paginate(db, select(AppVersion).where(AppVersion.project_id == p.id), AppVersion.id,
                         cursor=cursor, limit=limit)
    return {"items": [version_out(v, p.draft_version_id) for v in rows], "nextCursor": nxt}


@router.get("/projects/{projectId}/versions/{versionId}/files", operation_id="listFiles")
def list_files(projectId: str, versionId: str, user: CurrentUser = User, db: Session = DB) -> dict:
    p, _ = get_project(db, user, projectId)
    v = _version(db, p, versionId)
    parent = version_files(db, v.parent_id) if v.parent_id else {}
    policy = _policy(db, v.id)
    rows = db.execute(select(VersionFile).where(VersionFile.version_id == v.id).order_by(VersionFile.path)).scalars()
    items = []
    for f in rows:
        change = None
        if v.parent_id:
            change = "added" if f.path not in parent else ("modified" if parent[f.path] != f.blob_sha else None)
        item = {"path": f.path, "size": f.size, "sha": f.blob_sha, "protected": not policy.can_write(f.path),
                "changedInVersion": change}
        lang = language_of(f.path)
        if lang:
            item["language"] = lang
        items.append(item)
    return {"versionId": v.id, "items": items}


@router.get("/projects/{projectId}/versions/{versionId}/files/content", operation_id="getFileContent")
def file_content(projectId: str, versionId: str, path: str, user: CurrentUser = User,
                 db: Session = DB) -> dict:
    p, _ = get_project(db, user, projectId)
    v = _version(db, p, versionId)
    norm = normalize_path(path)
    f = db.get(VersionFile, (v.id, norm))
    if f is None:
        raise not_found("Arquivo")
    if f.mode == "120000":
        raise ApiError(422, "invalid_path", "Caminho de arquivo inválido", "Links simbólicos não são exibidos.")
    blob = db.get(FileBlob, f.blob_sha)
    try:
        content, enc = blob.content.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        content, enc = base64.b64encode(blob.content).decode(), "base64"
    out = {"path": norm, "encoding": enc, "content": content, "size": f.size}
    lang = language_of(norm)
    if lang:
        out["language"] = lang
    return out


@router.get("/projects/{projectId}/versions/{versionId}/diff", operation_id="getVersionDiff")
def diff(projectId: str, versionId: str, against: str | None = None, user: CurrentUser = User,
         db: Session = DB) -> dict:
    p, _ = get_project(db, user, projectId)
    v = _version(db, p, versionId)
    base_id = _version(db, p, against).id if against else v.parent_id
    new = load_files(db, v.id)
    old = load_files(db, base_id) if base_id else {}
    files = []
    for path in sorted(set(new) | set(old)):
        if path in new and path in old and new[path] == old[path]:
            continue
        change = "added" if path not in old else ("deleted" if path not in new else "modified")
        item = {"path": path, "change": change}
        try:
            a = old.get(path, b"").decode("utf-8").splitlines(keepends=True)
            b = new.get(path, b"").decode("utf-8").splitlines(keepends=True)
            patch = "".join(difflib.unified_diff(a, b, f"a/{path}", f"b/{path}"))
            if len(patch) <= 200_000:
                item["patch"] = patch
        except UnicodeDecodeError:
            pass
        files.append(item)
    return {"versionId": v.id, "againstVersionId": base_id, "files": files}


@router.post("/projects/{projectId}/versions/{versionId}/restore", operation_id="restoreVersion",
             status_code=201)
def restore(projectId: str, versionId: str, user: CurrentUser = User, db: Session = DB) -> JSONResponse:
    """C1: só os arquivos graváveis voltam; arquivos protegidos ficam como estão no rascunho atual."""
    p, roles = get_project(db, user, projectId)
    if p.active_turn_id:
        t = db.get(Turn, p.active_turn_id)
        if t is not None and t.status in ("queued", "running"):
            raise ApiError(409, "turn_in_progress", "O assistente ainda está trabalhando",
                           "Aguarde o pedido atual terminar para voltar a uma versão.")
    action = next((a for a in compute_actions(db, p, roles, user.email) if a.id == "restore_version"), None)
    if action is None:
        raise ApiError(409, "invalid_transition", "Ação indisponível neste momento",
                       "Não é possível voltar para uma versão agora.")
    if not action.enabled:
        status, code = (403, "forbidden_role") if "Disponível para" in (action.disabled_reason or "") \
            else (409, "invalid_transition")
        raise ApiError(status, code, "Ação indisponível", action.disabled_reason)
    target = _version(db, p, versionId)
    if target.id == p.draft_version_id:
        raise ApiError(409, "invalid_transition", "Esta já é a versão atual")
    current = load_files(db, p.draft_version_id)
    wanted = load_files(db, target.id)
    policy = _policy(db, p.draft_version_id)
    merged = {k: b for k, b in current.items() if not policy.can_write(k)}
    merged.update({k: b for k, b in wanted.items() if policy.can_write(k)})
    v = create_version(db, p, merged, source="restore", created_by=user.email,
                       summary=f"Voltou para a versão {target.number}")
    db.add(Activity(project_id=p.id, actor=user.email, kind="version_restored",
                    title=f"Voltou para a versão {target.number}", details={"versionId": v.id}))
    for fn in hooks.preview_hooks:
        fn(db, p, v.id, user.email)
    db.commit()
    return JSONResponse(version_out(v, p.draft_version_id), status_code=201)
