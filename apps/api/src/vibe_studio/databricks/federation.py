"""C5b (rev.): credencial de deploy por repo — a plataforma NÃO chama a API de conta.

No setup, para cada ambiente, a plataforma escolhe um SP do pool (`VS_STAGING_DEPLOY_CLIENT_IDS` /
`VS_PROD_DEPLOY_CLIENT_IDS`, entradas `applicationId[:idNumérico]`) pela contagem de projetos ativos no próprio
banco, com teto `VS_DEPLOY_PROJECTS_PER_SP` (padrão 18 < limite de 20 policies/SP). Pool cheio → 409
`deploy_capacity`. A identidade nasce `pending=true`: a TI cria a federation policy com
`infra/scripts/publicar-credencial.sh` (perfil de account admin, fora da plataforma) e marca cada GitHub
Environment com `VS_DEPLOY_CREDENTIALS=ready`, que o Syncer lê. A reconciliação de policies é do job da TI.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from vibe_studio.errors import ApiError
from vibe_studio.settings import get_settings

log = logging.getLogger(__name__)

PENDING_TITLE = "Aguardando a equipe de tecnologia liberar a publicação deste projeto"
PENDING_DETAIL = "A publicação no ambiente de teste e no oficial só funciona depois dessa liberação."


def enabled() -> bool:
    s = get_settings()
    return bool(s.staging_deploy_client_ids or s.prod_deploy_client_ids)


def split_entry(entry: str) -> tuple[str, int | None]:
    """Entrada do pool: `applicationId` ou `applicationId:idNumérico` (o id é informativo para o script da TI)."""
    if ":" in entry:
        cid, num = entry.split(":", 1)
        return cid.strip(), int(num) if num.strip().isdigit() else None
    return entry.strip(), None


def policy_id_for(slug: str, env: str) -> str:
    """Id determinístico que o script da TI usa (o evento de auditoria só traz service_principal_id + policy_id)."""
    return f"vs-{get_settings().installation_id}-{slug}-{'stg' if env == 'staging' else 'prod'}".lower()


def subject(owner: str, owner_id: int, repo: str, repo_id: int, env: str) -> str:
    return f"repo:{owner}@{owner_id}/{repo}@{repo_id}:environment:{env}"


def is_pending(identities: dict[str, Any] | None) -> bool:
    return any((i or {}).get("pending") for i in (identities or {}).values())


def _usage(db: Session, env: str, exclude_project: str) -> dict[str, int]:
    from vibe_studio.db.models import Project

    counts: dict[str, int] = {}
    rows = db.scalars(select(Project.deploy_identities).where(Project.archived_at.is_(None),
                                                              Project.id != exclude_project,
                                                              Project.deploy_identities.is_not(None)))
    for ids in rows:
        cid = ((ids or {}).get(env) or {}).get("clientId")
        if cid:
            counts[cid] = counts.get(cid, 0) + 1
    return counts


def choose(db: Session, project_id: str, owner: str, owner_id: int, repo: str, repo_id: int, slug: str,
           current: dict[str, Any] | None = None) -> dict[str, dict[str, Any]]:
    """Identidade de deploy por ambiente. Retry: mantém o SP já escolhido (e o estado pending/ready)."""
    s = get_settings()
    cap = s.deploy_projects_per_sp
    out: dict[str, dict[str, Any]] = {}
    for env, pool in (("staging", s.staging_deploy_client_ids), ("prod", s.prod_deploy_client_ids)):
        if not pool:
            continue
        cur = (current or {}).get(env) or {}
        entries = [split_entry(e) for e in pool]
        chosen = next(((c, n) for c, n in entries if c == cur.get("clientId")), None)
        if chosen is None:
            usage = _usage(db, env, project_id)
            free = [(usage.get(c, 0), i, c, n) for i, (c, n) in enumerate(entries) if usage.get(c, 0) < cap]
            if not free:
                raise ApiError(409, "deploy_capacity", "Sem capacidade para publicar novos apps",
                               f"Todos os service principals de deploy de {env} já atendem {cap} projetos. Peça à "
                               "equipe de tecnologia para adicionar outro ao pool.")
            _, _, c, n = min(free)
            chosen = (c, n)
        out[env] = {"clientId": chosen[0], "spId": chosen[1], "policyId": policy_id_for(slug, env),
                    "subject": subject(owner, owner_id, repo, repo_id, env),
                    "pending": cur.get("pending", True) if cur.get("clientId") == chosen[0] else True}
    return out
