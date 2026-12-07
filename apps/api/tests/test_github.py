"""T5: integração GitHub (FakeGitHub) — setup idempotente, publicar, Syncer, aprovação e promoção."""

from __future__ import annotations

import json

import pytest
from conftest import ADMIN, APPROVER, MAKER, MAKER2, REVIEWER, assert_contract, wait

from vibe_studio.db import session as dbs
from vibe_studio.db.models import Project
from vibe_studio.github import gitdata
from vibe_studio.github.client import GitHubError, github
from vibe_studio.github.fake import FakeGitHub
from vibe_studio.github.setup import FREE_PLAN_TITLE, GITHUB_ACTIONS_APP_ID
from vibe_studio.services.versions import create_version, load_files
from vibe_studio.settings import Settings, get_settings


def gh() -> FakeGitHub:
    g = github()
    assert isinstance(g, FakeGitHub)
    return g


def files_at(full: str, ref: str) -> dict[str, bytes]:
    r = gh().repo(full)
    return r.files_at(r.refs[f"heads/{ref}"])


def sync(api, pid):
    r = api.as_(REVIEWER).post(f"/api/projects/{pid}/sync")
    assert r.status_code == 200, r.text
    return r.json()


def edit_draft(pid: str, changes: dict[str, bytes], source: str = "agent") -> None:
    with dbs.session_scope() as s:
        p = s.get(Project, pid)
        files = load_files(s, p.draft_version_id)
        files.update(changes)
        create_version(s, p, files, source=source, created_by=MAKER, summary="Mudei a página inicial")


def publish(api, pid, who=MAKER, summary="Adicionei o gráfico de vendas"):
    r = api.as_(who).post(f"/api/projects/{pid}/publish", json={"summary": summary})
    return r


# --- setup --------------------------------------------------------------------------------------------

def test_setup_creates_personalized_protected_repo(api, project):
    full = f"acme/{project['slug']}"
    repo = gh().repo(full)
    assert repo.template.endswith("vibe-studio-app-template") and repo.private  # padrão private (plano pago/desconhecido)
    main = files_at(full, "main")
    m = json.loads(main["vibe.project.json"])
    assert m["project"] == {"name": "Painel de Vendas", "slug": project["slug"], "area": "comercial"}
    assert m["apps"]["staging"] == f"{project['slug']}-stg" and "data" not in m
    assert f"name: {project['slug']}" in main["databricks.yml"].decode()
    assert f"default: {project['slug']}" in main["databricks.yml"].decode()
    assert json.loads(main["package.json"])["name"] == project["slug"]
    assert "NOME_DO_APP = 'Painel de Vendas'" in main["client/src/App.tsx"].decode()
    assert "<title>Painel de Vendas</title>" in main["client/index.html"].decode()
    assert "@OWNER/" not in main["CODEOWNERS"].decode() and "@acme" in main["CODEOWNERS"].decode()
    assert json.loads(main["config/data-sources.json"]) == {"schemaVersion": 1, "warehouseId": "", "tables": []}
    tf = json.loads(main["terraform/vibe-studio.auto.tfvars.json"])
    assert tf["github_oidc_ids"] == {"owner_id": repo.owner["id"], "repo_id": repo.id}  # C5
    head = repo.commits[repo.refs["heads/main"]]
    assert f"Vibe-Studio-Setup: {project['id']}" in head["message"] and len(head["parents"]) == 1
    rs = {r["name"]: r for r in repo.rulesets}
    main_rs, rel_rs = rs["vibe-studio-main"], rs["vibe-studio-release"]
    assert main_rs["bypass_actors"] == []  # QA BUG-B
    assert repo.environments["prod"]["can_admins_bypass"] is False  # QA BUG-A
    assert repo.environments["staging"]["can_admins_bypass"] is False
    main_checks = next(r for r in main_rs["rules"] if r["type"] == "required_status_checks")["parameters"]
    assert {c["context"] for c in main_checks["required_status_checks"]} == {"ci", "promotion-source"}
    creation = rs["vibe-studio-release-creation"]
    assert creation["rules"] == [{"type": "creation"}] and creation["bypass_actors"][0]["bypass_mode"] == "always"
    checks = next(r for r in rel_rs["rules"] if r["type"] == "required_status_checks")["parameters"]
    assert checks["required_status_checks"] == [{"context": "ci", "integration_id": GITHUB_ACTIONS_APP_ID}]
    pr_rule = next(r for r in rel_rs["rules"] if r["type"] == "pull_request")["parameters"]
    assert pr_rule["required_approving_review_count"] == 1 and pr_rule["require_code_owner_review"] is True
    assert repo.environments["staging"]["policies"] == ["release/*"] and repo.environments["prod"]["policies"] == ["main"]
    assert repo.security["secret_scanning_push_protection"] == {"status": "enabled"}
    assert repo.topics == ["vibe-studio"]
    assert repo.vulnerability_alerts and repo.fork_approval == "all_external_contributors"
    assert repo.security_fixes is False  # C8: security updates OFF
    pol = repo.actions_policies[0]
    assert pol["name"] == "vibe-studio-protected-paths"
    assert pol["conditions"]["workflow_path"]["include"] == [".github/workflows/protected-paths.yml",
                                                             ".github/workflows/promotion-source.yml"]
    assert pol["rules"][0]["parameters"]["allowed_events"] == ["pull_request_target"]
    # v1 = árvore de main
    v = api.as_(MAKER).get(f"/api/projects/{project['id']}/versions").json()["items"][-1]
    assert v["source"] == "template" and v["commitSha"] == repo.refs["heads/main"]
    p = api.as_(MAKER).get(f"/api/projects/{project['id']}").json()
    assert p["repo"]["url"] == f"https://github.com/{full}"


def test_environment_variables_and_review_zero(api, area, monkeypatch):
    monkeypatch.setattr(get_settings(), "release_required_reviews", 0)
    monkeypatch.setattr(get_settings(), "staging_deploy_client_id", "sp-stg")
    monkeypatch.setenv("DATABRICKS_HOST", "dbc-plataforma.cloud.databricks.com")
    r = api.patch(f"/api/areas/{area['id']}", json={"prodWorkspaceHost": "https://dbc-prod.cloud.databricks.com",
                                                   "defaultWarehouseId": "wh-1"})
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "prodWarehouseId"  # outro workspace
    assert api.patch(f"/api/areas/{area['id']}", json={"prodWorkspaceHost": "https://dbc-prod.cloud.databricks.com",
                                                      "prodWarehouseId": "wh-prod", "defaultWarehouseId": "wh-1"}
                     ).status_code == 200
    body = api.as_(MAKER).post("/api/projects", json={"areaId": area["id"], "name": "Sem Review",
                                                     "options": {"tests.e2e": False}}).json()
    wait()
    repo = gh().repo(f"acme/{body['project']['slug']}")
    assert repo.environments["staging"]["variables"] == {"VS_APP_NAME": "sem-review-stg",
                                                          "DATABRICKS_HOST": "https://dbc-plataforma.cloud.databricks.com",
                                                          "DATABRICKS_CLIENT_ID": "sp-stg",
                                                          "DATABRICKS_WAREHOUSE_ID": "wh-1"}
    assert repo.environments["prod"]["variables"]["DATABRICKS_HOST"] == "https://dbc-prod.cloud.databricks.com"
    assert repo.environments["prod"]["variables"]["DATABRICKS_WAREHOUSE_ID"] == "wh-prod"  # outro workspace
    assert repo.variables == {"VS_PROJECT_ID": body["project"]["id"], "SMOKE_TEST": "false",
                              "PROTECTED_PATHS_ENFORCE": "true"}
    rel = next(r for r in repo.rulesets if r["name"] == "vibe-studio-release")
    checks = next(r for r in rel["rules"] if r["type"] == "required_status_checks")["parameters"]["required_status_checks"]
    assert {c["context"] for c in checks} == {"ci", "protected-paths"}
    assert all(c["integration_id"] == GITHUB_ACTIONS_APP_ID for c in checks)


def test_setup_failure_then_idempotent_retry(api, area):
    g = gh()
    g.fail[("POST", r"/rulesets$")] = (500, "boom")
    mk = api.as_(MAKER)
    pid = mk.post("/api/projects", json={"areaId": area["id"], "name": "Retry Repo"}).json()["project"]["id"]
    wait()
    assert mk.get(f"/api/projects/{pid}").json()["state"] == "setup_failed"
    g.fail.clear()
    generates = sum(1 for m, p in g.calls if p.endswith("/generate"))
    assert mk.post(f"/api/projects/{pid}/retry-setup").status_code == 202
    wait()
    assert mk.get(f"/api/projects/{pid}").json()["state"] == "building"
    assert sum(1 for m, p in g.calls if p.endswith("/generate")) == generates  # reaproveitou o repo
    repo = g.repo("acme/retry-repo")
    commits = [s for s in repo.commits if s in _history(repo, repo.refs["heads/main"])]
    assert len(commits) == 2  # Initial + personalização (não recomitou)
    assert len(repo.rulesets) == 3 and len(repo.actions_policies) == 1


def _history(repo, sha):
    out = []
    while sha:
        out.append(sha)
        ps = repo.commits[sha]["parents"]
        sha = ps[0] if ps else None
    return out


def test_free_plan_private_repo(api, area):
    g = gh()
    g.users["vibe-bot"]["plan"] = {"name": "free"}
    a = api.post("/api/areas", json={"name": "Bot", "slug": "bot", "githubOwner": "vibe-bot"}).json()
    api.put(f"/api/areas/{a['id']}/members", json={"items": [{"email": ADMIN, "roles": ["admin", "maker"]}]})
    r = api.post("/api/projects", json={"areaId": a["id"], "name": "Privado", "repoVisibility": "private"})
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "repoVisibility"
    assert not any(p.endswith("/generate") for _, p in g.calls)  # nada criado
    # plano desconhecido (ex.: org sem permissão de leitura): segue, mas o 403 dos rulesets falha o setup
    g.add_user("free-org-user", plan="free")
    g.users["vibe-bot"]["plan"] = None
    a2 = api.post("/api/areas", json={"name": "Outro", "slug": "outro", "githubOwner": "free-org-user"}).json()
    api.put(f"/api/areas/{a2['id']}/members", json={"items": [{"email": ADMIN, "roles": ["admin", "maker"]}]})
    pid = api.post("/api/projects", json={"areaId": a2["id"], "name": "Privado Dois"}).json()["project"]["id"]
    wait()
    j = api.get(f"/api/projects/{pid}/journey").json()
    assert j["state"] == "setup_failed" and j["lastError"]["title"] == FREE_PLAN_TITLE
    assert api.post("/api/projects", json={"areaId": a2["id"], "name": "Publico",
                                           "repoVisibility": "public"}).status_code == 202
    wait()


def test_org_requires_review_team(api):
    gh().add_user("acme-org", type_="Organization")
    r = api.post("/api/areas", json={"name": "Org", "slug": "org", "githubOwner": "acme-org"})
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "techReviewTeam"
    r = api.post("/api/areas", json={"name": "Org", "slug": "org", "githubOwner": "acme-org",
                                     "techReviewTeam": "@acme-org/ti"})
    body = assert_contract(r, "/areas", "post")
    assert body["techReviewTeam"] == "@acme-org/ti"
    assert api.patch(f"/api/areas/{body['id']}", json={"techReviewTeam": None}).status_code == 422


def test_existing_foreign_repo_is_not_taken_over(api, area):
    g = gh()
    g.seed_template("acme/ja-existe", files={"README.md": b"outro"})  # repo que não veio do nosso template
    g.repo("acme/ja-existe").is_template = False
    pid = api.as_(MAKER).post("/api/projects", json={"areaId": area["id"], "name": "Ja Existe"}).json()["project"]["id"]
    wait()
    j = api.as_(MAKER).get(f"/api/projects/{pid}/journey").json()
    assert j["state"] == "setup_failed" and "já existe" in j["lastError"]["title"].lower()


# --- jornada completa ---------------------------------------------------------------------------------

def test_full_journey_feature_release_main(api, project):
    pid, full = project["id"], f"acme/{project['slug']}"
    mk = api.as_(MAKER)
    edit_draft(pid, {"client/src/App.tsx": b"export const NOME_DO_APP = 'Painel de Vendas';\nexport const v = 2;\n"})
    r = publish(api, pid)
    assert_contract(r, "/projects/{projectId}/publish", "post")
    assert r.status_code == 202 and r.headers["location"].startswith("/api/operations/")
    wait()
    p = mk.get(f"/api/projects/{pid}").json()
    assert p["state"] == "in_tech_review", mk.get(f"/api/projects/{pid}/journey").json()["lastError"]
    repo = gh().repo(full)
    assert "heads/release/v1" in repo.refs and "heads/feature/v1" in repo.refs
    fhead = repo.commits[repo.refs["heads/feature/v1"]]
    assert "Vibe-Studio-Version:" in fhead["message"] and f"Co-authored-by: maker <{MAKER}>" in fhead["message"]
    assert files_at(full, "feature/v1")["client/src/App.tsx"].endswith(b"v = 2;\n")
    pr = repo.pulls[0]
    assert (pr["head"]["ref"], pr["base"]["ref"]) == ("feature/v1", "release/v1")
    assert "Checklist da revisão técnica" in pr["body"] and "Adicionei o gráfico" in pr["body"]
    prs = assert_contract(mk.get(f"/api/projects/{pid}/pull-requests"), "/projects/{projectId}/pull-requests")
    assert prs["items"][0]["kind"] == "feature_to_release" and prs["items"][0]["url"].endswith("/pull/1")
    rels = assert_contract(mk.get(f"/api/projects/{pid}/releases"), "/projects/{projectId}/releases")
    assert rels["items"][0]["state"] == "open" and rels["items"][0]["featureBranch"] == "feature/v1"
    assert mk.get(f"/api/projects/{pid}/journey").json()["links"]["pullRequestUrl"].endswith("/pull/1")

    # TI pede ajustes → changes_requested + mensagem no chat
    gh().review(full, 1, "CHANGES_REQUESTED", "Troque o título do gráfico")
    assert sync(api, pid)["state"] == "changes_requested"
    msgs = mk.get(f"/api/projects/{pid}/messages").json()["items"]
    assert msgs[-1]["role"] == "system" and "Troque o título do gráfico" in msgs[-1]["content"]
    assert sync(api, pid)["state"] == "changes_requested"  # idempotente
    # republica: mesmo PR, novo commit
    edit_draft(pid, {"client/src/App.tsx": b"export const NOME_DO_APP = 'Painel de Vendas';\nexport const v = 3;\n"})
    assert publish(api, pid, who=MAKER2, summary="Ajustei o título").status_code == 202
    wait()
    assert mk.get(f"/api/projects/{pid}").json()["state"] == "in_tech_review"
    assert len(repo.pulls) == 1 and any("Nova versão" in c for c in repo.comments[1])
    # TI aprova e faz merge → staging (CI do fake) → validação do negócio
    gh().review(full, 1, "APPROVED")
    gh().merge(full, 1)
    # no mesmo sync: merge detectado (deploying_staging) e deploy de staging já concluído pelo CI
    assert sync(api, pid)["state"] == "in_business_review"
    acts = [a["kind"] for a in mk.get(f"/api/projects/{pid}/activity").json()["items"]]
    assert acts.index("staging_deployed") < acts.index("tech_review_approved")  # (lista mais recente primeiro)
    env = {e["environment"]: e for e in mk.get(f"/api/projects/{pid}/environments").json()["items"]}
    assert env["staging"]["status"] == "ready" and env["staging"]["workflowRunUrl"]
    assert env["staging"]["statusLabel"] == "No ambiente de teste" and env["staging"]["label"] == "Ambiente de teste"
    assert mk.get(f"/api/projects/{pid}/journey").json()["links"]["stagingUrl"]

    # segregação de funções (C4): MAKER2 é negócio mas publicou → 403
    r = api.as_(MAKER2).post(f"/api/projects/{pid}/approvals", json={"decision": "approved"})
    assert r.status_code == 403 and r.json()["code"] == "segregation_of_duties"
    r = api.as_(MAKER).post(f"/api/projects/{pid}/approvals", json={"decision": "approved"})
    assert r.status_code == 403  # maker não aprova
    r = api.as_(APPROVER).post(f"/api/projects/{pid}/approvals", json={"decision": "approved", "comment": "Ok!"})
    body = assert_contract(r, "/projects/{projectId}/approvals", "post")
    assert r.status_code == 202 and body["approval"]["decision"] == "approved" and body["operation"]["kind"] == "promote"
    wait()
    assert mk.get(f"/api/projects/{pid}").json()["state"] == "deploying_prod"
    assert repo.pulls[1]["base"]["ref"] == "main" and repo.pulls[1]["merged"]
    assert any("Aprovado pelo negócio" in c for c in repo.comments[1])
    assert sync(api, pid)["state"] == "live"
    p = mk.get(f"/api/projects/{pid}").json()
    assert p["liveVersionNumber"] == 1 and p["currentReleaseNumber"] == 2
    assert "tags/v1" in repo.refs
    rel = mk.get(f"/api/projects/{pid}/releases").json()["items"][0]
    assert rel["state"] == "live" and rel["liveAt"]
    env = {e["environment"]: e for e in mk.get(f"/api/projects/{pid}/environments").json()["items"]}
    assert env["prod"]["status"] == "ready" and env["prod"]["statusLabel"] == "No ar"
    appr = assert_contract(mk.get(f"/api/projects/{pid}/approvals"), "/projects/{projectId}/approvals")
    assert appr["items"][0]["approverEmail"] == APPROVER
    j = mk.get(f"/api/projects/{pid}/journey").json()
    assert [s["status"] for s in j["stages"]] == ["done"] * 5


def _to_business_review(api, pid, full):
    edit_draft(pid, {"client/src/App.tsx": b"export const NOME_DO_APP = 'X';\nexport const v = 9;\n"})
    assert publish(api, pid).status_code == 202
    wait()
    pr = gh().repo(full).pulls[-1]["number"]
    gh().review(full, pr, "APPROVED")
    gh().merge(full, pr)
    sync(api, pid)
    return sync(api, pid)["state"]


def test_business_rejection_and_admin_override(api, project):
    pid, full = project["id"], f"acme/{project['slug']}"
    assert _to_business_review(api, pid, full) == "in_business_review"
    r = api.as_(APPROVER).post(f"/api/projects/{pid}/approvals", json={"decision": "rejected"})
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "comment"
    r = api.as_(APPROVER).post(f"/api/projects/{pid}/approvals", json={"decision": "rejected", "comment": "Faltou o filtro"})
    assert r.status_code == 202 and "operation" not in r.json()
    p = api.as_(MAKER).get(f"/api/projects/{pid}").json()
    assert p["state"] == "building" and p["currentReleaseNumber"] == 2
    rels = api.as_(MAKER).get(f"/api/projects/{pid}/releases").json()["items"]
    assert rels[0]["state"] == "abandoned"
    assert "Faltou o filtro" in api.as_(MAKER).get(f"/api/projects/{pid}/messages").json()["items"][-1]["content"]
    # ciclo 2: o admin publica e aprova em caráter excepcional
    edit_draft(pid, {"client/src/App.tsx": b"export const NOME_DO_APP = 'X';\nexport const v = 10;\n"})
    assert publish(api, pid, who=ADMIN).status_code == 202
    wait()
    repo = gh().repo(full)
    assert "heads/feature/v2" in repo.refs and "heads/release/v2" in repo.refs
    pr = repo.pulls[-1]["number"]
    gh().review(full, pr, "APPROVED")
    gh().merge(full, pr)
    sync(api, pid)
    assert sync(api, pid)["state"] == "in_business_review"
    r = api.as_(ADMIN).post(f"/api/projects/{pid}/approvals", json={"decision": "approved"})
    assert r.status_code == 403 and r.json()["code"] == "segregation_of_duties"
    r = api.as_(ADMIN).post(f"/api/projects/{pid}/approvals", json={"decision": "approved", "adminOverride": True})
    assert r.status_code == 422  # justificativa obrigatória
    for short in ("curta", "   urgente   ", " " * 20):  # < 10 caracteres depois do strip
        r = api.as_(ADMIN).post(f"/api/projects/{pid}/approvals",
                                json={"decision": "approved", "adminOverride": True, "comment": short})
        assert r.status_code == 422 and r.json()["errors"][0]["field"] == "comment", short
    r = api.as_(APPROVER).post(f"/api/projects/{pid}/approvals", json={"decision": "rejected", "comment": "   "})
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "comment"  # reprovação: comentário real
    r = api.as_(APPROVER).post(f"/api/projects/{pid}/approvals",
                               json={"decision": "approved", "adminOverride": True, "comment": "x"})
    assert r.status_code == 403 and r.json()["code"] == "forbidden_role"
    r = api.as_(ADMIN).post(f"/api/projects/{pid}/approvals",
                            json={"decision": "approved", "adminOverride": True, "comment": "Urgência regulatória"})
    assert r.status_code == 202 and r.json()["approval"]["adminOverride"] is True
    wait()
    assert sync(api, pid)["state"] == "live"
    acts = api.as_(MAKER).get(f"/api/projects/{pid}/activity").json()["items"]
    assert any("excepcional" in a["title"] for a in acts)


def test_overwrite_protection_merges_and_conflicts(api, project):
    pid, full = project["id"], f"acme/{project['slug']}"
    edit_draft(pid, {"client/src/App.tsx": b"export const v = 1;\n"})
    publish(api, pid)
    wait()
    repo = gh().repo(full)
    # TI corrige o README direto em feature/v1
    files = files_at(full, "feature/v1")
    files["README.md"] = b"# Ajuste da TI\n"
    sha, _ = gitdata.write_commit(gh(), full, files, repo.refs["heads/feature/v1"], "fix da TI")
    gitdata.update_branch(gh(), full, "feature/v1", sha)
    edit_draft(pid, {"client/src/App.tsx": b"export const v = 2;\n"})
    publish(api, pid)
    wait()
    after = files_at(full, "feature/v1")
    assert after["README.md"] == b"# Ajuste da TI\n" and after["client/src/App.tsx"] == b"export const v = 2;\n"
    vs = api.as_(MAKER).get(f"/api/projects/{pid}/versions").json()["items"]
    assert vs[0]["source"] == "github_sync"
    # conflito: os dois lados mudam o mesmo arquivo
    files = files_at(full, "feature/v1")
    files["client/src/App.tsx"] = b"export const v = 'TI';\n"
    sha, _ = gitdata.write_commit(gh(), full, files, repo.refs["heads/feature/v1"], "TI de novo")
    gitdata.update_branch(gh(), full, "feature/v1", sha)
    edit_draft(pid, {"client/src/App.tsx": b"export const v = 3;\n"})
    publish(api, pid)
    wait()
    j = api.as_(MAKER).get(f"/api/projects/{pid}/journey").json()
    assert j["state"] == "in_tech_review"  # @origin
    assert "mesmos arquivos" in j["lastError"]["title"] and "client/src/App.tsx" in j["lastError"]["detail"]
    assert files_at(full, "feature/v1")["client/src/App.tsx"] == b"export const v = 'TI';\n"  # nada sobrescrito


def test_protected_path_change_blocks_publish(api, project):
    pid = project["id"]
    edit_draft(pid, {"app.yaml": b"command: ['rm', '-rf']\n"}, source="github_sync")
    r = publish(api, pid)
    assert r.status_code == 409 and r.json()["code"] == "protected_path_changed" and r.json()["paths"] == ["app.yaml"]
    assert api.as_(MAKER).get(f"/api/projects/{pid}").json()["state"] == "building"
    # data-sources.json é exceção (gravado pela plataforma)
    edit_draft(pid, {"app.yaml": files_at(f"acme/{project['slug']}", "main")["app.yaml"],
                     "config/data-sources.json": b'{"schemaVersion":1,"warehouseId":"w","tables":["a.b.c"]}\n'})
    assert publish(api, pid).status_code == 202
    wait()


def test_publish_permissions_and_state(api, project):
    pid = project["id"]
    assert api.as_(APPROVER).post(f"/api/projects/{pid}/publish").status_code == 403
    assert api.as_(REVIEWER).post(f"/api/projects/{pid}/publish").status_code == 403
    with dbs.session_scope() as s:
        s.get(Project, pid).state = "in_business_review"
    r = api.as_(MAKER).post(f"/api/projects/{pid}/publish")
    assert r.status_code == 409 and r.json()["code"] == "invalid_transition"


def test_staging_failure_then_fix(api, project):
    pid, full = project["id"], f"acme/{project['slug']}"
    gh().run_conclusion["deploy-staging.yml"] = "failure"
    assert _to_business_review(api, pid, full) == "staging_failed"
    j = api.as_(MAKER).get(f"/api/projects/{pid}/journey").json()
    assert j["stages"][3]["status"] == "error" and "log" in j["lastError"]["detail"]
    stg = {e["environment"]: e for e in api.as_(MAKER).get(f"/api/projects/{pid}/environments").json()["items"]}["staging"]
    assert stg["statusLabel"] == "Falha no ambiente de teste" and "ambiente de teste" in stg["message"]
    gh().run_conclusion["deploy-staging.yml"] = "success"
    edit_draft(pid, {"client/src/App.tsx": b"export const v = 'fix';\n"})
    assert publish(api, pid).status_code == 202
    wait()
    assert api.as_(MAKER).get(f"/api/projects/{pid}").json()["state"] == "in_tech_review"


def test_prod_failure_and_retry(api, project):
    pid, full = project["id"], f"acme/{project['slug']}"
    gh().run_conclusion["deploy-prod.yml"] = "failure"
    assert _to_business_review(api, pid, full) == "in_business_review"
    api.as_(APPROVER).post(f"/api/projects/{pid}/approvals", json={"decision": "approved"})
    wait()
    assert sync(api, pid)["state"] == "prod_failed"
    assert api.as_(MAKER).post(f"/api/projects/{pid}/promote/retry").status_code == 403
    gh().run_conclusion["deploy-prod.yml"] = "success"
    r = api.as_(APPROVER).post(f"/api/projects/{pid}/promote/retry")
    assert_contract(r, "/projects/{projectId}/promote/retry", "post")
    wait()
    assert sync(api, pid)["state"] == "live"
    assert "tags/v1" in gh().repo(full).refs


def test_simulated_github_controls(api, project):
    pid = project["id"]
    edit_draft(pid, {"client/src/App.tsx": b"export const v = 5;\n"})
    publish(api, pid)
    wait()
    r = api.as_(REVIEWER).post(f"/api/_simulated-github/{pid}/request_changes?comment=Mude%20a%20cor")
    assert r.json()["state"] == "changes_requested"
    edit_draft(pid, {"client/src/App.tsx": b"export const v = 6;\n"})
    publish(api, pid)
    wait()
    api.as_(REVIEWER).post(f"/api/_simulated-github/{pid}/approve")
    assert api.as_(REVIEWER).post(f"/api/_simulated-github/{pid}/merge").json()["state"] == "in_business_review"


def test_github_errors_are_business_messages(api, project):
    pid = project["id"]
    edit_draft(pid, {"client/src/App.tsx": b"export const v = 7;\n"})
    gh().fail[("POST", r"/pulls$")] = (422, "Validation Failed")
    publish(api, pid)
    wait()
    j = api.as_(MAKER).get(f"/api/projects/{pid}/journey").json()
    assert j["state"] == "building" and j["lastError"]["title"] == "Não foi possível salvar no GitHub"
    with pytest.raises(GitHubError):
        gh().get("/repos/acme/nao-existe")


def test_actions_policy_failure_fails_setup(api, area):
    gh().fail[("POST", r"/actions/policies$")] = (403, "Resource not accessible by integration")
    mk = api.as_(MAKER)
    pid = mk.post("/api/projects", json={"areaId": area["id"], "name": "Sem Policy"}).json()["project"]["id"]
    wait()
    j = mk.get(f"/api/projects/{pid}/journey").json()
    assert j["state"] == "setup_failed" and "arquivos protegidos" in j["lastError"]["title"]
    gh().fail.clear()
    mk.post(f"/api/projects/{pid}/retry-setup")
    wait()
    assert mk.get(f"/api/projects/{pid}").json()["state"] == "building"


def test_governance_alert_for_unapproved_main_commit(api, project):
    pid, full = project["id"], f"acme/{project['slug']}"
    assert _to_business_review(api, pid, full) == "in_business_review"
    api.as_(APPROVER).post(f"/api/projects/{pid}/approvals", json={"decision": "approved"})
    wait()
    assert sync(api, pid)["state"] == "live"
    acts = api.as_(MAKER).get(f"/api/projects/{pid}/activity").json()["items"]
    assert not any(a["kind"] == "governance_alert" for a in acts)  # merge aprovado não alerta
    # alguém empurra direto em main (ex.: admin com bypass)
    repo = gh().repo(full)
    files = files_at(full, "main")
    files["client/src/App.tsx"] = b"export const hack = 1;\n"
    sha, _ = gitdata.write_commit(gh(), full, files, repo.refs["heads/main"], "hotfix direto")
    repo.refs["heads/main"] = sha
    p = sync(api, pid)
    assert p["state"] == "live"  # sem transição
    j = api.as_(MAKER).get(f"/api/projects/{pid}/journey").json()
    assert j["lastError"]["title"] == "Alteração em produção sem aprovação do negócio"
    alerts = [a for a in api.as_(MAKER).get(f"/api/projects/{pid}/activity").json()["items"] if a["kind"] == "governance_alert"]
    assert len(alerts) == 1 and alerts[0]["details"]["commit"] == sha
    sync(api, pid)  # idempotente: não repete o alerta
    alerts = [a for a in api.as_(MAKER).get(f"/api/projects/{pid}/activity").json()["items"] if a["kind"] == "governance_alert"]
    assert len(alerts) == 1


def test_token_mode_deviation_in_pr_body(api, project):
    pid, full = project["id"], f"acme/{project['slug']}"
    edit_draft(pid, {"client/src/App.tsx": b"export const v = 11;\n"})
    publish(api, pid)
    wait()
    assert "modo token" in gh().repo(full).pulls[0]["body"]


def test_missing_repo_error_is_translated(api, project):
    del gh().repos[f"acme/{project['slug']}".lower()]
    r = publish(api, project["id"])
    body = r.json()
    assert r.status_code == 409 and body["code"] == "github_error"
    assert body["title"] == "Não foi possível ler o repositório"
    assert "não foi encontrado no GitHub" in body["detail"] and "Not Found" not in body["detail"]


# --- C5b (rev.): credencial de deploy por repo, sem API de conta -------------------------------------

@pytest.fixture
def pools(env, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "installation_id", "inst1")
    monkeypatch.setattr(s, "staging_deploy_client_ids", ["stg-a:11", "stg-b:12"])
    monkeypatch.setattr(s, "prod_deploy_client_ids", ["prd-a:21"])
    monkeypatch.setattr(s, "deploy_projects_per_sp", 2)
    return s


def _identities(pid: str) -> dict:
    with dbs.session_scope() as s:
        return dict(s.get(Project, pid).deploy_identities or {})


def test_deploy_identity_pending_by_default(api, area, pools):
    mk = api.as_(MAKER)
    body = mk.post("/api/projects", json={"areaId": area["id"], "name": "Com Deploy"}).json()
    wait()
    pid, slug = body["project"]["id"], body["project"]["slug"]
    assert mk.get(f"/api/projects/{pid}").json()["state"] == "building"  # setup conclui
    repo = gh().repo(f"acme/{slug}")
    ids = _identities(pid)
    assert ids["staging"] == {"clientId": "stg-a", "spId": 11, "policyId": f"vs-inst1-{slug}-stg", "pending": True,
                              "subject": f"repo:acme@{repo.owner['id']}/{slug}@{repo.id}:environment:staging"}
    assert ids["prod"]["clientId"] == "prd-a" and ids["prod"]["policyId"] == f"vs-inst1-{slug}-prod"
    v = repo.environments
    assert v["staging"]["variables"]["DATABRICKS_CLIENT_ID"] == "stg-a" and v["prod"]["variables"]["DATABRICKS_CLIENT_ID"] == "prd-a"
    assert v["staging"]["variables"]["VS_APP_NAME"] == f"{slug}-stg" and "DATABRICKS_TOKEN_AUDIENCE" not in v["prod"]["variables"]
    assert repo.variables["VS_PROJECT_ID"] == pid and repo.topics == ["vibe-studio", "vibe-studio-inst1"]
    j = assert_contract(mk.get(f"/api/projects/{pid}/journey"), "/projects/{projectId}/journey")
    assert j["notices"] == [{"kind": "deploy_credentials_pending",
                             "title": "Aguardando a equipe de tecnologia liberar a publicação deste projeto",
                             "detail": "A publicação no ambiente de teste e no oficial só funciona depois dessa liberação."}]
    assert j["lastError"] is None
    assert "deploy_credentials_pending" in [a["kind"] for a in mk.get(f"/api/projects/{pid}/activity").json()["items"]]
    # aviso não bloqueia publicar e sobrevive às transições
    edit_draft(pid, {"client/src/App.tsx": b"export const v = 1;\n"})
    assert publish(api, pid).status_code == 202
    wait()
    assert mk.get(f"/api/projects/{pid}/journey").json()["notices"][0]["kind"] == "deploy_credentials_pending"
    # a TI roda o script e marca os Environments → Syncer limpa o pendente
    for e in ("staging", "prod"):
        repo.environments[e]["variables"]["VS_DEPLOY_CREDENTIALS"] = "ready"
    sync(api, pid)
    assert mk.get(f"/api/projects/{pid}/journey").json()["notices"] == []
    assert not any(i["pending"] for i in _identities(pid).values())
    assert "deploy_credentials_ready" in [a["kind"] for a in mk.get(f"/api/projects/{pid}/activity").json()["items"]]
    # retry de setup mantém o SP e o estado "pronto"
    with dbs.session_scope() as s:
        s.get(Project, pid).state = "setup_failed"
    mk.post(f"/api/projects/{pid}/retry-setup")
    wait()
    assert _identities(pid)["staging"]["clientId"] == "stg-a" and not _identities(pid)["staging"]["pending"]


def test_deploy_capacity_by_project_count(api, area, pools):
    mk = api.as_(MAKER)
    pids = []
    for i in range(4):
        pids.append(mk.post("/api/projects", json={"areaId": area["id"], "name": f"Capacidade {i}"}).json()["project"]["id"])
        wait()
    # staging: 2 SPs x teto 2 = 4; prod: 1 SP x 2 → o 3º projeto estoura o pool de prod
    states = [mk.get(f"/api/projects/{p}").json()["state"] for p in pids]
    assert states == ["building", "building", "setup_failed", "setup_failed"]
    assert [_identities(p).get("staging", {}).get("clientId") for p in pids[:2]] == ["stg-a", "stg-b"]  # menor uso
    j = mk.get(f"/api/projects/{pids[2]}/journey").json()
    assert j["lastError"]["title"] == "Sem capacidade para publicar novos apps"
    with dbs.session_scope() as s:
        from vibe_studio.db.models import Operation
        assert s.query(Operation).filter_by(project_id=pids[2]).one().error["code"] == "deploy_capacity"
    # arquivar libera vaga (contagem só de projetos ativos)
    assert mk.delete(f"/api/projects/{pids[0]}").status_code == 204
    mk.post(f"/api/projects/{pids[2]}/retry-setup")
    wait()
    assert mk.get(f"/api/projects/{pids[2]}").json()["state"] == "building"


def test_staging_credential_marker_and_rerun(api, project):
    pid, full = project["id"], f"acme/{project['slug']}"
    g = gh()
    g.run_conclusion["deploy-staging.yml"] = "failure"
    g.run_annotations["deploy-staging.yml"] = [{"title": "VS_ERR_DEPLOY_CREDENTIAL",
                                               "message": "OIDC token exchange recusado"}]
    assert _to_business_review(api, pid, full) == "staging_failed"
    j = api.as_(MAKER).get(f"/api/projects/{pid}/journey").json()
    assert j["lastError"]["title"] == "A TI ainda não liberou a credencial de publicação deste app"
    stg = {e["environment"]: e for e in api.as_(MAKER).get(f"/api/projects/{pid}/environments").json()["items"]}["staging"]
    assert stg["message"] == "A TI ainda não liberou a credencial de publicação deste app"
    # a TI libera e re-executa o workflow no mesmo sha → staging_failed → in_business_review
    g.run_conclusion["deploy-staging.yml"] = "success"
    run = gh().repo(full).runs[-1]
    g.post(f"/repos/{full}/actions/runs/{run['id']}/rerun-failed-jobs")
    assert sync(api, pid)["state"] == "in_business_review"
    assert api.as_(MAKER).get(f"/api/projects/{pid}/journey").json()["lastError"] is None


def test_credential_marker_in_job_log_and_auto_rerun_once(api, area, pools):
    g = gh()
    mk = api.as_(MAKER)
    pid = mk.post("/api/projects", json={"areaId": area["id"], "name": "Log Marker"}).json()["project"]["id"]
    wait()
    full = f"acme/{mk.get(f'/api/projects/{pid}').json()['slug']}"
    g.run_conclusion["deploy-staging.yml"] = "failure"
    g.run_logs["deploy-staging.yml"] = "Identidade usada no deploy\n::error::VS_ERR_DEPLOY_CREDENTIAL sem policy\n"
    assert _to_business_review(api, pid, full) == "staging_failed"
    j = mk.get(f"/api/projects/{pid}/journey").json()
    assert j["lastError"]["title"] == "A TI ainda não liberou a credencial de publicação deste app"
    assert j["notices"][0]["kind"] == "deploy_credentials_pending"
    assert "retry_staging" in [a["id"] for a in j["actions"]]
    g.run_conclusion["deploy-staging.yml"] = "success"
    repo = g.repo(full)
    for e in ("staging", "prod"):
        repo.environments[e]["variables"]["VS_DEPLOY_CREDENTIALS"] = "ready"

    def reruns() -> int:
        return sum(1 for _, p in g.calls if p.endswith("/rerun-failed-jobs"))

    sync(api, pid)
    assert reruns() == 1
    assert sync(api, pid)["state"] == "in_business_review"
    assert reruns() == 1


def test_manual_retry_staging(api, project):
    pid, full = project["id"], f"acme/{project['slug']}"
    gh().run_conclusion["deploy-staging.yml"] = "failure"
    assert _to_business_review(api, pid, full) == "staging_failed"
    assert api.as_(APPROVER).post(f"/api/projects/{pid}/staging/retry").status_code == 403
    gh().run_conclusion["deploy-staging.yml"] = "success"
    r = api.as_(MAKER).post(f"/api/projects/{pid}/staging/retry")
    assert_contract(r, "/projects/{projectId}/staging/retry", "post")
    assert r.status_code == 202 and r.json()["kind"] == "retry_staging"
    wait()
    assert api.as_(MAKER).get(f"/api/projects/{pid}").json()["state"] == "deploying_staging"
    assert sync(api, pid)["state"] == "in_business_review"


def test_list_projects_by_repo(api, project):
    from conftest import OUTSIDER

    full = f"acme/{project['slug']}"
    items = assert_contract(api.as_(MAKER).get("/api/projects", params={"repo": full.upper()}), "/projects")["items"]
    assert [p["id"] for p in items] == [project["id"]]
    repo = gh().repo(full)
    assert items[0]["repo"]["id"] == repo.id and items[0]["repo"]["ownerId"] == repo.owner["id"]
    assert api.as_(MAKER).get("/api/projects", params={"repo": "acme/outro"}).json()["items"] == []
    assert api.as_(MAKER).get("/api/projects", params={"repo": "sem-barra"}).status_code == 422
    assert api.as_(OUTSIDER).get("/api/projects", params={"repo": full}).json()["items"] == []
    api.as_(MAKER).delete(f"/api/projects/{project['id']}")
    assert api.as_(MAKER).get("/api/projects", params={"repo": full}).json()["items"] == []


def test_same_sp_in_both_pools_rejected():
    with pytest.raises(RuntimeError, match="staging e prod"):
        Settings(staging_deploy_client_ids="a:1,b:2", prod_deploy_client_ids="B:2").assert_safe()


def test_repo_fields_saved_even_if_setup_fails_later(api, area):
    gh().fail[("POST", r"/rulesets$")] = (500, "boom")
    mk = api.as_(MAKER)
    pid = mk.post("/api/projects", json={"areaId": area["id"], "name": "Falha Depois"}).json()["project"]["id"]
    wait()
    assert mk.get(f"/api/projects/{pid}").json()["state"] == "setup_failed"
    items = mk.get("/api/projects", params={"repo": "acme/falha-depois"}).json()["items"]
    assert [p["id"] for p in items] == [pid] and items[0]["repo"]["id"]


def test_setup_requires_warehouse(api, area, monkeypatch):
    g = gh()  # cria o FakeGitHub antes de desligar a simulação
    from vibe_studio import hooks
    from vibe_studio.github.setup import DEFAULT_SIM_TEMPLATE

    monkeypatch.setattr(hooks, "preview_hooks", [])  # sem simulação a prévia iria ao Databricks real
    monkeypatch.setattr(get_settings(), "template_repo", DEFAULT_SIM_TEMPLATE)
    monkeypatch.setattr(get_settings(), "simulate_integrations", False)
    monkeypatch.setattr(get_settings(), "default_warehouse_id", None)
    monkeypatch.setenv("DATABRICKS_HOST", "https://dbc-plataforma.cloud.databricks.com")
    r = api.as_(MAKER).post("/api/projects", json={"areaId": area["id"], "name": "Sem Warehouse"})
    body = r.json()
    assert r.status_code == 422 and body["errors"][0]["field"] == "areaId"  # BUG-E: antes de criar o repo
    assert "administrador da área" in body["detail"] and "VS_" not in body["detail"]  # BUG-F: sem jargão
    assert not any(p.endswith("/generate") for _, p in g.calls)
    # área com prod em outro workspace: exige o warehouse de prod
    api.patch(f"/api/areas/{area['id']}", json={"defaultWarehouseId": "wh-area"})
    with dbs.session_scope() as s:
        from vibe_studio.db.models import Area
        s.get(Area, area["id"]).prod_workspace_host = "https://dbc-prod.cloud.databricks.com"
    r = api.as_(MAKER).post("/api/projects", json={"areaId": area["id"], "name": "Sem Warehouse"})
    assert r.status_code == 422 and "ambiente oficial" in r.json()["detail"]
    assert "ambiente de teste" not in r.json()["detail"]
    api.patch(f"/api/areas/{area['id']}", json={"prodWarehouseId": "wh-prod"})
    r = api.as_(MAKER).post("/api/projects", json={"areaId": area["id"], "name": "Com Warehouse"})
    assert r.status_code == 202
    wait()
    slug = r.json()["project"]["slug"]
    v = g.repo(f"acme/{slug}").environments
    assert v["staging"]["variables"]["DATABRICKS_WAREHOUSE_ID"] == "wh-area"
    assert v["prod"]["variables"]["DATABRICKS_WAREHOUSE_ID"] == "wh-prod"


def test_retry_setup_blocked_until_area_fixed(api, area, monkeypatch):
    gh()
    pid = api.as_(MAKER).post("/api/projects", json={"areaId": area["id"], "name": "Retry Area"}).json()["project"]["id"]
    wait()
    with dbs.session_scope() as s:
        s.get(Project, pid).state = "setup_failed"
    monkeypatch.setattr(get_settings(), "simulate_integrations", False)
    monkeypatch.setattr(get_settings(), "default_warehouse_id", None)
    r = api.as_(MAKER).post(f"/api/projects/{pid}/retry-setup")
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "areaId"
    assert api.as_(MAKER).get(f"/api/projects/{pid}").json()["state"] == "setup_failed"  # nada disparado


def test_github_ids_are_bigint():
    from sqlalchemy import BigInteger

    from vibe_studio.db.models import Deployment, Project, PullRequest

    for col in (Deployment.workflow_run_id, PullRequest.last_review_id, PullRequest.number, Project.repo_github_id,
                Project.repo_owner_github_id):
        assert isinstance(col.property.columns[0].type, BigInteger), col


def test_pr_rulesets_have_no_bypass_and_envs_block_admins(api, project):
    repo = gh().repo(f"acme/{project['slug']}")
    rs = {r["name"]: r for r in repo.rulesets}
    assert rs["vibe-studio-main"]["bypass_actors"] == [] and rs["vibe-studio-release"]["bypass_actors"] == []
    creation = rs["vibe-studio-release-creation"]
    assert [r["type"] for r in creation["rules"]] == ["creation"] and creation["bypass_actors"]
    assert all(repo.environments[e]["can_admins_bypass"] is False for e in ("staging", "prod"))


def test_protection_sync_fixes_old_repos(api, project):
    full = f"acme/{project['slug']}"
    repo = gh().repo(full)
    # simula um repo criado antes da correção: bypass em main e Environments com bypass de admin
    for r in repo.rulesets:
        if r["name"] == "vibe-studio-main":
            r["bypass_actors"] = [{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "pull_request"}]
    for e in ("staging", "prod"):
        repo.environments[e]["can_admins_bypass"] = True
    repo.vulnerability_alerts, repo.security_fixes = False, True
    variables = dict(repo.environments["prod"]["variables"])
    with dbs.session_scope() as s:
        s.get(Project, project["id"]).protection_version = 2
    sync(api, project["id"])
    rs = {r["name"]: r for r in repo.rulesets}
    assert rs["vibe-studio-main"]["bypass_actors"] == [] and len(repo.rulesets) == 3
    assert all(repo.environments[e]["can_admins_bypass"] is False for e in ("staging", "prod"))
    assert repo.environments["prod"]["variables"] == variables and repo.environments["prod"]["policies"] == ["main"]
    acts = [a for a in api.as_(MAKER).get(f"/api/projects/{project['id']}/activity").json()["items"]
            if a["kind"] == "protection_updated"]
    assert len(acts) == 1
    ev = acts[0]["details"]
    assert ev["before"]["rulesetBypass"]["vibe-studio-main"] == ["RepositoryRole:5:pull_request"]
    assert ev["after"]["rulesetBypass"]["vibe-studio-main"] == []
    assert ev["before"]["canAdminsBypass"] == {"staging": True, "prod": True}
    assert ev["after"]["canAdminsBypass"] == {"staging": False, "prod": False}
    assert (ev["before"]["vulnerabilityAlerts"], ev["before"]["automatedSecurityFixes"]) == (False, True)
    assert (ev["after"]["vulnerabilityAlerts"], ev["after"]["automatedSecurityFixes"]) == (True, False)
    assert ev["version"] == 3
    sync(api, project["id"])  # idempotente: não reaplica
    acts = [a for a in api.as_(MAKER).get(f"/api/projects/{project['id']}/activity").json()["items"]
            if a["kind"] == "protection_updated"]
    assert len(acts) == 1


# --- BUG-I / BUG-L (QA pós-E2E) ------------------------------------------------------------------------

def test_area_host_format_and_unreachable_host(api, monkeypatch):
    import time

    from vibe_studio.databricks import preflight

    r = api.post("/api/areas", json={"name": "Typo", "slug": "typo", "githubOwner": "acme",
                                     "prodWorkspaceHost": "https://dbc-00000000-0000.cloud.databricksapps.com"})
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "prodWorkspaceHost"  # formato
    from types import SimpleNamespace as NS

    from vibe_studio.databricks import client as dbx

    ok_setting = NS(get_public_workspace_setting=lambda name: NS(effective_boolean_val=NS(value=True)))
    dbx.set_platform_client(NS(config=NS(host="https://dbc-plataforma.cloud.databricks.com", client_id="c",
                                         client_secret="s"), workspace_settings_v2=ok_setting))
    monkeypatch.setattr(get_settings(), "simulate_integrations", False)
    monkeypatch.setattr(preflight, "SYNC_DEADLINE_SECONDS", 0.5)
    monkeypatch.setenv("DATABRICKS_HOST", "https://dbc-plataforma.cloud.databricks.com")

    class Hang:
        class workspace_settings_v2:
            @staticmethod
            def get_public_workspace_setting(name):
                time.sleep(5)

    monkeypatch.setattr(preflight, "client_for_host", lambda host: Hang())
    t0 = time.monotonic()
    r = api.post("/api/areas", json={"name": "Lenta", "slug": "lenta", "githubOwner": "acme",
                                     "prodWorkspaceHost": "https://dbc-inexistente.cloud.databricks.com",
                                     "prodWarehouseId": "wh-x"})
    assert time.monotonic() - t0 < 5  # nunca segura a requisição
    body = r.json()
    assert r.status_code == 422 and body["errors"][0]["field"] == "prodWorkspaceHost"
    assert body["title"] == "Workspace inacessível" and "Confira o endereço" in body["detail"]

    def dns_fail(host):
        raise OSError("Failed to resolve 'dbc-x.cloud.databricks.com' (nodename nor servname provided)")

    monkeypatch.setattr(preflight, "client_for_host", dns_fail)
    r = api.post("/api/areas", json={"name": "Dns", "slug": "dns", "githubOwner": "acme",
                                     "stagingWorkspaceHost": "https://dbc-x.cloud.databricks.com",
                                     "stagingWarehouseId": "wh-y"})
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "stagingWorkspaceHost"


def test_prod_url_from_github_deployment_other_workspace(api, project):
    pid, full = project["id"], f"acme/{project['slug']}"
    gh().env_urls.update({"staging": "https://x-stg-111.aws.databricksapps.com",
                          "prod": "https://x-222.aws.databricksapps.com"})
    with dbs.session_scope() as s:
        from vibe_studio.db.models import Area
        s.get(Area, s.get(Project, pid).area_id).prod_workspace_host = "https://dbc-prod.cloud.databricks.com"
    from types import SimpleNamespace as NS

    from vibe_studio.databricks import client as dbx

    dbx.set_platform_client(NS(config=NS(host="https://dbc-plataforma.cloud.databricks.com", client_id=None,
                                         client_secret=None)))
    get_settings().simulate_integrations = False  # força o caminho real de URL (deployment do GitHub)
    try:
        assert _to_business_review(api, pid, full) == "in_business_review"
        api.as_(APPROVER).post(f"/api/projects/{pid}/approvals", json={"decision": "approved"})
        wait()
        assert sync(api, pid)["state"] == "live"
    finally:
        get_settings().simulate_integrations = True
    env = {e["environment"]: e for e in api.as_(MAKER).get(f"/api/projects/{pid}/environments").json()["items"]}
    assert env["prod"]["url"] == "https://x-222.aws.databricksapps.com"
    assert env["staging"]["url"] == "https://x-stg-111.aws.databricksapps.com"
    j = api.as_(MAKER).get(f"/api/projects/{pid}/journey").json()
    assert j["links"]["prodUrl"] == "https://x-222.aws.databricksapps.com"



def test_probe_rules_for_workspace_host(api, monkeypatch, caplog):
    import socket
    from types import SimpleNamespace as NS

    import httpx
    from conftest import REAL_PROBE_HOST

    from vibe_studio.databricks import client as dbx
    from vibe_studio.databricks import preflight

    def fake_dns(name, port):
        if name.startswith("dbc-nxdomain"):
            raise socket.gaierror(8, "nodename nor servname provided, or not known")
        return [("ok",)]

    def fake_get(url, timeout=None, follow_redirects=False):
        for key, result in (("dbc-404", httpx.Response(404)), ("dbc-400", httpx.Response(400)),
                            ("dbc-401", httpx.Response(401)),
                            ("dbc-403", httpx.Response(403)), ("dbc-500", httpx.Response(500)),
                            ("dbc-ok", httpx.Response(200))):
            if key in url:
                return result
        if "dbc-timeout" in url:
            raise httpx.ConnectTimeout("timed out")
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(socket, "getaddrinfo", fake_dns)
    monkeypatch.setattr(httpx, "get", fake_get)
    monkeypatch.setattr(preflight, "probe_host", REAL_PROBE_HOST)
    monkeypatch.setattr(preflight, "client_for_host", lambda host: None)  # SP sem credencial no outro workspace
    monkeypatch.setattr(get_settings(), "simulate_integrations", False)
    dbx.set_platform_client(NS(config=NS(host="https://dbc-plataforma.cloud.databricks.com"),
                               workspace_settings_v2=NS(get_public_workspace_setting=lambda name: NS(
                                   effective_boolean_val=NS(value=True)))))
    monkeypatch.setenv("DATABRICKS_HOST", "https://dbc-plataforma.cloud.databricks.com")

    def create(sub: str):
        return api.post("/api/areas", json={"name": f"Area {sub}", "slug": sub, "githubOwner": "acme",
                                            "prodWarehouseId": "wh",
                                            "prodWorkspaceHost": f"https://{sub}.cloud.databricks.com"})

    for sub in ("dbc-nxdomain", "dbc-404", "dbc-400"):  # não existe → 422 (400 = gateway sem workspace)
        r = create(sub)
        assert r.status_code == 422 and r.json()["errors"][0]["field"] == "prodWorkspaceHost", sub
        assert "não parece ser um workspace" in r.json()["errors"][0]["message"]
    for sub in ("dbc-ok", "dbc-401", "dbc-403"):  # existe (401/403 = IP access list) → aceita
        assert create(sub).status_code == 201, sub
    for sub in ("dbc-timeout", "dbc-refused", "dbc-500"):  # não verificável → aceita com aviso visível
        caplog.clear()
        r = create(sub)
        assert r.status_code == 201, sub
        assert r.json()["warnings"][0]["field"] == "prodWorkspaceHost"
        assert r.json()["warnings"][0]["code"] == "host_unverified"
        assert_contract(r, "/areas", "post")
        assert r.json()["warnings"][0]["message"].startswith("Não conseguimos verificar esse endereço")
        assert "Não conseguimos verificar esse endereço a partir da plataforma" in caplog.text
    ws = create("dbc-ok-2").json().get("warnings", [])
    assert [w["code"] for w in ws] == ["warehouse_unverified"]  # host ok; warehouse sem credencial M2M → só aviso




def test_area_change_resyncs_environment_vars(api, area, project, monkeypatch):
    monkeypatch.setenv("DATABRICKS_HOST", "https://dbc-plataforma.cloud.databricks.com")
    full = f"acme/{project['slug']}"
    repo = gh().repo(full)
    r = api.patch(f"/api/areas/{area['id']}", json={"prodWorkspaceHost": "https://dbc-prod2.cloud.databricks.com",
                                                   "prodWarehouseId": "wh-prod2", "defaultWarehouseId": "wh-area2"})
    assert r.status_code == 200
    sync(api, project["id"])
    v = repo.environments
    assert v["prod"]["variables"]["DATABRICKS_HOST"] == "https://dbc-prod2.cloud.databricks.com"
    assert v["prod"]["variables"]["DATABRICKS_WAREHOUSE_ID"] == "wh-prod2"
    assert v["staging"]["variables"]["DATABRICKS_WAREHOUSE_ID"] == "wh-area2"
    acts = [a for a in api.as_(MAKER).get(f"/api/projects/{project['id']}/activity").json()["items"]
            if a["kind"] == "protection_updated"]
    assert len(acts) == 1
    ev = acts[0]["details"]
    assert ev["after"]["envVars"]["prod"] == {"DATABRICKS_HOST": "https://dbc-prod2.cloud.databricks.com",
                                              "DATABRICKS_WAREHOUSE_ID": "wh-prod2"}
    assert ev["before"]["envVars"]["prod"]["DATABRICKS_WAREHOUSE_ID"] != "wh-prod2"
    sync(api, project["id"])  # idempotente
    assert len([a for a in api.as_(MAKER).get(f"/api/projects/{project['id']}/activity").json()["items"]
                if a["kind"] == "protection_updated"]) == 1
    # PATCH sem mudança de host/warehouse não dispara resync
    api.patch(f"/api/areas/{area['id']}", json={"name": "Comercial BR"})
    sync(api, project["id"])
    assert len([a for a in api.as_(MAKER).get(f"/api/projects/{project['id']}/activity").json()["items"]
                if a["kind"] == "protection_updated"]) == 1


def test_delete_area(api, area, project):
    url = f"/api/areas/{area['id']}"
    assert api.as_(MAKER).delete(url).status_code == 403
    r = api.delete(url)
    assert r.status_code == 409 and r.json()["code"] == "area_not_empty"
    assert api.as_(MAKER).delete(f"/api/projects/{project['id']}").status_code == 204
    assert api.delete(url).status_code == 204
    assert api.get(url).status_code == 404
    assert area["id"] not in [a["id"] for a in api.get("/api/areas").json()["items"]]
    assert api.delete(url).status_code == 404
    assert api.post("/api/projects", json={"areaId": area["id"], "name": "Nova"}).status_code == 422



def test_syncer_alerts_when_governance_switches_are_turned_off(api, project, monkeypatch):
    """D2: is_template=true ou PROTECTED_PATHS_ENFORCE≠true num repo de projeto → governance_alert (1 por transição)."""
    from vibe_studio.github import sync as gsync

    monkeypatch.setattr(get_settings(), "release_required_reviews", 0)
    monkeypatch.setattr(gsync, "SWITCH_CHECK_SECONDS", 0)  # sem o intervalo de 10 min no teste
    full = f"acme/{project['slug']}"
    repo = gh().repo(full)
    calls = {"is_template": False, "enforce": "true"}
    real_get = gh().get

    def fake_get(path, *a, **k):
        if path == f"/repos/{full}":
            return {**(real_get(path, *a, **k) or {}), "is_template": calls["is_template"]}
        if path == f"/repos/{full}/actions/variables/PROTECTED_PATHS_ENFORCE":
            return {"name": "PROTECTED_PATHS_ENFORCE", "value": calls["enforce"]}
        return real_get(path, *a, **k)

    monkeypatch.setattr(gh(), "get", fake_get)
    assert repo is not None

    def alerts():
        items = api.as_(MAKER).get(f"/api/projects/{project['id']}/activity").json()["items"]
        return [(a["kind"], (a.get("details") or {}).get("switch"), (a.get("details") or {}).get("off"))
                for a in items if (a.get("details") or {}).get("switch")]

    sync(api, project["id"])
    assert alerts() == []  # tudo ligado: nada
    calls["is_template"] = True
    sync(api, project["id"])
    sync(api, project["id"])  # idempotente: um alerta por transição
    assert alerts() == [("governance_alert", "is_template", True)]
    calls["enforce"] = "false"
    sync(api, project["id"])
    assert ("governance_alert", "protected_paths_enforce", True) in alerts()
    calls["is_template"], calls["enforce"] = False, "true"
    sync(api, project["id"])
    got = alerts()
    assert ("protection_updated", "is_template", False) in got and ("protection_updated", "protected_paths_enforce",
                                                                    False) in got
    assert len([a for a in got if a[0] == "governance_alert"]) == 2
    # com review obrigatório a variável não é exigida (a plataforma só a liga com 0 revisões)
    monkeypatch.setattr(get_settings(), "release_required_reviews", 1)
    calls["enforce"] = "false"
    sync(api, project["id"])
    assert len([a for a in alerts() if a[0] == "governance_alert"]) == 2
    assert gsync.SWITCH_TITLES["is_template"].startswith("O repositório foi marcado como modelo")



def test_syncer_alerts_when_governance_workflows_differ_from_template(api, project, monkeypatch):
    """Workflows de governança em main ≠ template (blob SHA) → governance_alert com os arquivos; igual → registro."""
    from vibe_studio.github import sync as gsync
    from vibe_studio.github.setup import template_repo

    monkeypatch.setattr(gsync, "SWITCH_CHECK_SECONDS", 0)
    gsync._template_cache.clear()
    full, pid, tpl = f"acme/{project['slug']}", project["id"], template_repo()
    ci = ".github/workflows/ci.yml"

    def commit(repo_full, changes):
        r = gh().repo(repo_full)
        files = {**files_at(repo_full, "main"), **changes}
        sha, _ = gitdata.write_commit(gh(), repo_full, files, r.refs["heads/main"], "muda governança")
        r.refs["heads/main"] = sha

    def wf_alerts():
        items = api.as_(MAKER).get(f"/api/projects/{pid}/activity").json()["items"]
        return [(a["kind"], (a.get("details") or {}).get("files")) for a in items
                if (a.get("details") or {}).get("switch") == "workflows"]

    sync(api, pid)
    assert wf_alerts() == []  # igual ao template
    commit(tpl, {ci: b"name: ci v2\n"})  # o template ficou mais novo: o projeto não tem o ci.yml novo
    sync(api, pid)
    sync(api, pid)  # idempotente
    assert wf_alerts() == [("governance_alert", [ci])]
    commit(full, {ci: b"name: ci v2\n"})  # TI atualiza pelo fluxo normal
    sync(api, pid)
    assert wf_alerts()[0] == ("protection_updated", [])
    commit(full, {ci: b"name: ci v2\n# editado direto no repo\n"})  # edição local
    sync(api, pid)
    assert wf_alerts()[0] == ("governance_alert", [ci])
    assert gsync.WORKFLOWS_TITLE.startswith("Regras de proteção desatualizadas")



def test_platform_fixes_for_existing_projects(api, area, monkeypatch):
    """Correções da plataforma: 1 versão platform com as pendentes; personalizado → só aviso; nunca repete."""
    from vibe_studio.db import session as dbs
    from vibe_studio.db.models import Project
    from vibe_studio.github import sync as gsync
    from vibe_studio.services import platform_fixes as pf
    from vibe_studio.services import theme_fix
    from vibe_studio.services.versions import create_version, load_files

    monkeypatch.setattr(gsync, "SWITCH_CHECK_SECONDS", 0)
    mk = api.as_(MAKER)
    fmt = "client/src/lib/format.ts"

    def new_project(name, files):
        pid = mk.post("/api/projects", json={"areaId": area["id"], "name": name}).json()["project"]["id"]
        wait()
        with dbs.session_scope() as s:
            p = s.get(Project, pid)
            cur = load_files(s, p.draft_version_id)
            cur.update({k: v.encode() for k, v in files.items()})
            create_version(s, p, cur, source="agent", created_by=MAKER)
        return pid

    def draft(pid):
        with dbs.session_scope() as s:
            p = s.get(Project, pid)
            return {k: v.decode() for k, v in load_files(s, p.draft_version_id).items()}, p.draft_version_id

    def fix_acts(pid):
        return sorted((a["details"]["fix"], a["details"]["applied"])
                      for a in mk.get(f"/api/projects/{pid}/activity").json()["items"] if a["kind"] == pf.ACTIVITY_KIND)

    def sys_msgs(pid):
        return [m for m in mk.get(f"/api/projects/{pid}/messages").json()["items"] if m["role"] == "system"]

    # 1) tema antigo (pré-#21, cor do agente) + format.ts antigo → UMA versão com as duas correções
    green = theme_fix.OLD_THEME.replace("#ff3621", "#16a34a")
    pid = new_project("Fix Antigo", {theme_fix.THEME_FILE: green, fmt: pf.FORMAT_V1})
    _, before = draft(pid)
    sync(api, pid)
    files, after = draft(pid)
    assert after != before
    css = files[theme_fix.THEME_FILE]
    assert "--chart-cat-1: var(--brand-primary)" in css and ":root:not(.light)" in css
    assert "--brand-primary: #16a34a;" in css  # cor da marca preservada
    assert files[fmt] == pf.FORMAT_V2
    versions = mk.get(f"/api/projects/{pid}/versions").json()["items"]
    assert versions[0]["source"] == "platform" and versions[1]["id"] == before  # uma versão só
    assert fix_acts(pid) == [("format-numbers-v1", True), ("theme-chart-cat-v1", True)]
    msgs = sys_msgs(pid)
    assert len(msgs) == 1 and msgs[0]["versionId"] == versions[0]["id"]  # 'ver mudanças' da versão
    assert "Os gráficos passam a usar a cor principal" in msgs[0]["content"]
    assert "somam os números corretamente" in msgs[0]["content"]
    diff = mk.get(f"/api/projects/{pid}/versions/{versions[0]['id']}/diff").json()
    assert {f["path"] for f in diff["files"]} == {theme_fix.THEME_FILE, fmt}
    sync(api, pid)  # nunca repete
    assert draft(pid)[1] == after and len(sys_msgs(pid)) == 1
    # a correção do modo escuro foi substituída (não aplica depois)
    with dbs.session_scope() as s:
        assert "theme-dark-mode-v1" in pf.done_ids(s, pid)

    # 2) tema do #21 (já com modo escuro) → só theme-chart-cat-v1; format.ts já corrigido pelo agente → nada
    agent_fmt = pf.FORMAT_V1.replace("total + campo(linha)", "total + Number(campo(linha))")
    pid2 = new_project("Fix 21", {theme_fix.THEME_FILE: theme_fix.NEW_THEME, fmt: agent_fmt})
    sync(api, pid2)
    files2, _ = draft(pid2)
    assert "--chart-cat-1" in files2[theme_fix.THEME_FILE] and files2[fmt] == agent_fmt
    assert fix_acts(pid2) == [("theme-chart-cat-v1", True)]

    # 3) personalizados → só aviso (uma mensagem), nada sobrescrito, nunca repete
    custom_css = theme_fix.NEW_THEME.replace("--chart-2: #00a972;", "--chart-2: #123456;")
    custom_fmt = pf.FORMAT_V1.replace("maximumFractionDigits: 0 });", "maximumFractionDigits: 2 });", 1)
    pid3 = new_project("Fix Custom", {theme_fix.THEME_FILE: custom_css, fmt: custom_fmt})
    _, v3 = draft(pid3)
    sync(api, pid3)
    sync(api, pid3)
    files3, v3b = draft(pid3)
    assert v3b == v3 and files3[theme_fix.THEME_FILE] == custom_css and files3[fmt] == custom_fmt
    assert fix_acts(pid3) == [("format-numbers-v1", False), ("theme-chart-cat-v1", False)]
    warn = [m["content"] for m in sys_msgs(pid3)]
    assert len(warn) == 1 and warn[0].startswith("Aviso: não atualizamos automaticamente")

    # 4) já atualizado (template novo) → nada
    pid4 = new_project("Fix Novo", {theme_fix.THEME_FILE: pf.THEME_V2, fmt: pf.FORMAT_V2})
    _, v4 = draft(pid4)
    sync(api, pid4)
    assert draft(pid4)[1] == v4 and fix_acts(pid4) == [] and sys_msgs(pid4) == []

    # 5) fora do rascunho editável → espera
    pid5 = new_project("Fix Revisao", {theme_fix.THEME_FILE: theme_fix.OLD_THEME})
    with dbs.session_scope() as s:
        s.get(Project, pid5).state = "in_tech_review"
    _, v5 = draft(pid5)
    sync(api, pid5)
    assert draft(pid5)[1] == v5


def test_platform_fixes_contract():
    """A lista é contrato: ids estáveis, só caminhos graváveis pelo agente, conteúdo novo passa no run_checks."""
    from vibe_studio.agent import checks
    from vibe_studio.agent.paths import WRITABLE_CEILING
    from vibe_studio.services import platform_fixes as pf

    ids = [f.id for f in pf.FIXES]
    assert ids == ["theme-chart-cat-v1", "theme-dark-mode-v1", "format-numbers-v1"] and len(set(ids)) == len(ids)
    for f in pf.FIXES:
        assert f.path.startswith(pf.ALLOWED_PREFIXES)
        assert any(f.path.startswith(c.rstrip("*")) for c in WRITABLE_CEILING), f.path
        assert f.already_ok(f.new) and not f.already_ok(f.old[0])  # o novo já está ok; o antigo não
    probs = checks.run_checks({"client/src/theme.css": pf.THEME_V2.encode(), "client/src/lib/format.ts": pf.FORMAT_V2.encode()},
                              set(), changed={"client/src/theme.css", "client/src/lib/format.ts"})
    assert not [p for p in probs if not p.startswith("aviso")], probs
