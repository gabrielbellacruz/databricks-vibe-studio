"""Verificação real do T5 na conta do token: template → repo personalizado e protegido → publicar (feature/vN + PR)
→ Syncer lê status/reviews/checks → (opcional) merge do PR e leitura do deploy de staging.

Uso: VS_GITHUB_TOKEN=$(gh auth token) uv run python scripts/github_e2e.py --owner <login> [--merge]
Sem Databricks: a prévia é desligada neste script.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import tempfile
import time
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--owner", required=True)
    ap.add_argument("--template", required=True, help="owner/repo do template")
    ap.add_argument("--slug", default=f"vs-e2e-t5-{secrets.token_hex(2)}")
    ap.add_argument("--merge", action="store_true", help="aguarda o CI e faz o merge do PR feature→release")
    args = ap.parse_args()
    out = Path(tempfile.mkdtemp(prefix="vs-gh-"))
    os.environ.update({"VS_AUTH_MODE": "dev", "VS_DATABASE_URL": f"sqlite:///{out / 'vs.db'}",
                       "VS_PLATFORM_ADMINS": "dev@example.com", "VS_GITHUB_AUTH": "token",
                       "VS_TEMPLATE_REPO": args.template, "VS_DEFAULT_REPO_VISIBILITY": "public",
                       "VS_RELEASE_REQUIRED_REVIEWS": "0", "VS_TECH_REVIEW_TEAM": f"@{args.owner}",
                       "VS_SYNC_INTERVAL_SECONDS": "3600"})
    assert os.environ.get("VS_GITHUB_TOKEN"), "defina VS_GITHUB_TOKEN"
    from fastapi.testclient import TestClient

    from vibe_studio import hooks
    from vibe_studio.db import session as dbs
    from vibe_studio.db.models import Project
    from vibe_studio.github.client import github
    from vibe_studio.main import create_app
    from vibe_studio.services.versions import create_version, load_files

    def wait_state(c, pid, states, timeout=300):
        end = time.time() + timeout
        while time.time() < end:
            st = c.get(f"/api/projects/{pid}").json()["state"]
            if st in states:
                return st
            time.sleep(2)
        return st

    with TestClient(create_app()) as c:
        hooks.preview_hooks.clear()  # sem Databricks neste teste
        area = c.post("/api/areas", json={"name": "E2E", "slug": "e2e", "githubOwner": args.owner}).json()
        t0 = time.time()
        r = c.post("/api/projects", json={"areaId": area["id"], "name": "Painel E2E T5", "slug": args.slug})
        assert r.status_code == 202, r.text
        pid, opid = r.json()["project"]["id"], r.json()["operation"]["id"]
        st = wait_state(c, pid, ("building", "setup_failed"))
        op = c.get(f"/api/operations/{opid}").json()
        print(f"[{time.time() - t0:4.0f}s] setup: {st} {op['status']} {op.get('error') or ''}")
        if st != "building":
            return 1
        full = f"{args.owner}/{args.slug}"
        gh = github()
        repo = gh.get(f"/repos/{full}")
        print("repo:", repo["html_url"], "| público:", not repo["private"], "| template:",
              (repo.get("template_repository") or {}).get("full_name"))
        print("rulesets:", [x["name"] for x in gh.get(f"/repos/{full}/rulesets")])
        print("environments:", [e["name"] for e in gh.get(f"/repos/{full}/environments")["environments"]])
        print("codeowners errors:", gh.get(f"/repos/{full}/codeowners/errors", params={"ref": "main"})["errors"])
        print("main:", [x["commit"]["message"].splitlines()[0] for x in gh.get(f"/repos/{full}/commits", params={"sha": "main"})])
        # uma alteração do "assistente" no rascunho (arquivo gravável) e publicar
        with dbs.session_scope() as s:
            p = s.get(Project, pid)
            files = load_files(s, p.draft_version_id)
            files["README.md"] = files["README.md"] + b"\nVersao publicada pelo teste E2E do Vibe Studio.\n"
            create_version(s, p, files, source="agent", created_by="dev@example.com", summary="Atualizei o README")
        r = c.post(f"/api/projects/{pid}/publish", json={"summary": "Atualizei o README do app"})
        assert r.status_code == 202, r.text
        st = wait_state(c, pid, ("in_tech_review", "building"), timeout=900)
        op = c.get(f"/api/operations/{r.json()['id']}").json()
        print(f"[{time.time() - t0:4.0f}s] publicar: {st} {op['status']} {op.get('result') or op.get('error')}")
        if st != "in_tech_review":
            return 1
        prs = c.get(f"/api/projects/{pid}/pull-requests").json()["items"]
        print("PR:", prs[0]["url"], prs[0]["head"], "→", prs[0]["base"])
        # Syncer lê o status do PR (checks/reviews)
        end = time.time() + (900 if args.merge else 60)
        while time.time() < end:
            c.post(f"/api/projects/{pid}/sync")
            pr = c.get(f"/api/projects/{pid}/pull-requests").json()["items"][0]
            if pr["checksState"] in ("success", "failure"):
                break
            time.sleep(15)
        print(f"[{time.time() - t0:4.0f}s] PR lido pelo Syncer: state={pr['state']} review={pr['reviewState']} "
              f"checks={pr['checksState']}")
        if args.merge:
            try:
                res = gh.put(f"/repos/{full}/pulls/{pr['number']}/merge", {"merge_method": "merge"})
                print("merge feature→release:", res.get("merged"))
            except Exception as e:  # noqa: BLE001
                print("merge recusado:", e)
            st = c.post(f"/api/projects/{pid}/sync").json()["state"]
            print("após merge:", st)
            end = time.time() + 900
            while st == "deploying_staging" and time.time() < end:
                time.sleep(20)
                st = c.post(f"/api/projects/{pid}/sync").json()["state"]
            envs = c.get(f"/api/projects/{pid}/environments").json()["items"]
            print(f"[{time.time() - t0:4.0f}s] estado: {st}; staging:",
                  json.dumps({k: envs[1].get(k) for k in ("status", "message", "workflowRunUrl")}, ensure_ascii=False))
            j = c.get(f"/api/projects/{pid}/journey").json()
            print("jornada:", j["title"], "|", (j.get("lastError") or {}).get("title"))
        print("saída:", out)
        return 0


if __name__ == "__main__":
    sys.exit(main())
