"""Reconciliador INDEPENDENTE das federation policies do pool de deploy (R11, opcional).

Roda com uma identidade de ADMIN DA CONTA da TI (listar federation policies exige account admin), distinta da que
libera projetos, e apenas LÊ; FORA da plataforma (ex.: GitHub Actions agendado num repo da TI ou
Lakeflow Job com um SP de auditoria). Compara as federation policies dos SPs de deploy com os repositórios
da org GitHub marcados com o topic do Vibe Studio. Divergência = saída 1 (dispare alerta no agendador).

Uso:
  export DATABRICKS_CONFIG_PROFILE=<perfil de conta da TI>   # ou DATABRICKS_HOST/CLIENT_ID/... da conta
  export GITHUB_TOKEN=<token só leitura da org>
  python infra/monitoring/reconciliar_federation.py \
      --account-id <id> --pool <app_id1,app_id2,...> --github-owner <org> [--topic vibe-studio]

Dependências: databricks-sdk, httpx.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

import httpx
from databricks.sdk import AccountClient

ISSUER = "https://token.actions.githubusercontent.com"
SUBJECT = re.compile(r"^repo:(?P<owner>[^@/]+)@(?P<owner_id>\d+)/(?P<repo>[^@:]+)@(?P<repo_id>\d+):environment:(?P<env>staging|prod)$")


def repos_permitidos(owner: str, topic: str, token: str) -> dict[int, str]:
    """repo_id → full_name dos repositórios do owner com o topic (paginado, fail-closed)."""
    cab = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    repos: dict[int, str] = {}
    url = f"https://api.github.com/search/repositories?q=user:{owner}+topic:{topic}&per_page=100"
    with httpx.Client(timeout=30, headers=cab) as http:
        while url:
            r = http.get(url)
            r.raise_for_status()
            dados = r.json()
            if dados.get("incomplete_results"):
                raise RuntimeError("Busca do GitHub incompleta; tente de novo.")
            for item in dados["items"]:
                repos[item["id"]] = item["full_name"]
            url = r.links.get("next", {}).get("url")
    return repos


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--account-id", required=True)
    ap.add_argument("--pool", required=True, help="application ids dos SPs de deploy, separados por vírgula")
    ap.add_argument("--github-owner", required=True)
    ap.add_argument("--topic", default="vibe-studio")
    args = ap.parse_args()

    conta = AccountClient(host="https://accounts.cloud.databricks.com", account_id=args.account_id)
    permitidos = repos_permitidos(args.github_owner, args.topic, os.environ["GITHUB_TOKEN"])
    divergencias: list[dict] = []
    total = 0

    for app_id in [x.strip() for x in args.pool.split(",") if x.strip()]:
        sps = list(conta.service_principals.list(filter=f'applicationId eq "{app_id}"'))
        if len(sps) != 1:
            divergencias.append({"sp": app_id, "problema": "SP do pool não encontrado"})
            continue
        sp = sps[0]
        for pol in conta.service_principal_federation_policy.list(service_principal_id=int(sp.id)):
            total += 1
            oidc = pol.oidc_policy
            subject = (oidc.subject if oidc else "") or ""
            m = SUBJECT.match(subject)
            problema = None
            if not oidc or oidc.issuer != ISSUER:
                problema = f"issuer inesperado: {getattr(oidc, 'issuer', None)}"
            elif oidc.audiences and args.account_id not in oidc.audiences:
                problema = "audience diferente do account id"
            elif not m:
                problema = "subject fora do formato repo:<owner>@<id>/<repo>@<id>:environment:<env>"
            elif int(m["repo_id"]) not in permitidos:
                problema = f"repo {m['owner']}/{m['repo']} ({m['repo_id']}) não é um repo do Vibe Studio"
            elif m["owner"].lower() != args.github_owner.lower():
                problema = f"owner {m['owner']} diferente de {args.github_owner}"
            if problema:
                divergencias.append({"sp": app_id, "policy": pol.name, "subject": subject, "problema": problema})

    print(json.dumps({"policies": total, "repos_permitidos": len(permitidos), "divergencias": divergencias},
                     ensure_ascii=False, indent=2))
    return 1 if divergencias else 0


if __name__ == "__main__":
    sys.exit(main())
