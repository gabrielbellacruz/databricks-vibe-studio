"""Armazenamento de versões (snapshot completo, blobs endereçados por conteúdo). Usado por T5/T6."""

from __future__ import annotations

import hashlib

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from vibe_studio.db.models import AppVersion, FileBlob, Project, VersionFile
from vibe_studio.errors import ApiError

MAX_FILE_BYTES = 1024 * 1024
MAX_VERSION_BYTES = 10 * 1024 * 1024


def put_blob(session: Session, content: bytes) -> str:
    sha = hashlib.sha256(content).hexdigest()
    if session.get(FileBlob, sha) is None:
        session.add(FileBlob(sha256=sha, size=len(content), content=content))
        session.flush()
    return sha


def version_files(session: Session, version_id: str) -> dict[str, str]:
    """path -> blob_sha."""
    rows = session.execute(select(VersionFile.path, VersionFile.blob_sha)
                           .where(VersionFile.version_id == version_id)).all()
    return {p: s for p, s in rows}


def create_version(session: Session, project: Project, files: dict[str, bytes], *, source: str,
                   created_by: str, summary: str | None = None, parent_id: str | None = None,
                   commit_sha: str | None = None, set_draft: bool = True) -> AppVersion:
    total = 0
    for path, content in files.items():
        if len(content) > MAX_FILE_BYTES:
            raise ApiError(422, "file_too_large", "Arquivo grande demais",
                           f"O arquivo {path} passa de 1 MB.")
        total += len(content)
    if total > MAX_VERSION_BYTES:
        raise ApiError(422, "version_too_large", "Versão grande demais", "A versão passa de 10 MB.")
    number = (session.scalar(select(func.max(AppVersion.number))
                             .where(AppVersion.project_id == project.id)) or 0) + 1
    parent = parent_id if parent_id is not None else project.draft_version_id
    before = version_files(session, parent) if parent else {}
    v = AppVersion(project_id=project.id, number=number, parent_id=parent, source=source, summary=summary,
                   created_by=created_by, commit_sha=commit_sha)
    session.add(v)
    session.flush()
    added = modified = 0
    for path, content in sorted(files.items()):
        sha = put_blob(session, content)
        if path not in before:
            added += 1
        elif before[path] != sha:
            modified += 1
        session.add(VersionFile(version_id=v.id, path=path, blob_sha=sha, size=len(content)))
    v.stats = {"filesAdded": added, "filesModified": modified,
               "filesDeleted": len(set(before) - set(files))}
    if set_draft:
        project.draft_version_id = v.id
    session.flush()
    return v


def load_files(session: Session, version_id: str) -> dict[str, bytes]:
    """path -> conteúdo de uma versão (ignora symlinks)."""
    rows = session.execute(select(VersionFile.path, FileBlob.content, VersionFile.mode)
                           .join(FileBlob, FileBlob.sha256 == VersionFile.blob_sha)
                           .where(VersionFile.version_id == version_id)).all()
    return {p: c for p, c, mode in rows if mode != "120000"}
