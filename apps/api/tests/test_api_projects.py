from __future__ import annotations

from conftest import APPROVER, MAKER, MAKER2, OUTSIDER, REVIEWER, assert_contract, wait
from fakesecrets import GH_FAKE

from vibe_studio import hooks
from vibe_studio.db import session as dbs
from vibe_studio.db.models import Operation, Project, Release
from vibe_studio.errors import ApiError


def test_create_project_202_then_building(api, area):
    r = api.as_(MAKER).post("/api/projects", json={"areaId": area["id"], "name": "Painel de Vendas São Paulo",
                                                   "description": "Quero ver vendas por região",
                                                   "options": {"style.theme": "dark"}})
    body = assert_contract(r, "/projects", "post")
    assert r.status_code == 202
    p, op = body["project"], body["operation"]
    assert r.headers["location"] == f"/api/operations/{op['id']}"
    assert p["state"] == "creating_repo" and p["stage"] == 1 and p["allowedActions"] == ["sync"]
    assert p["slug"] == "painel-de-vendas-sao"
    assert p["appNames"] == {"dev": "painel-de-vendas-sao-dev", "staging": "painel-de-vendas-sao-stg",
                             "prod": "painel-de-vendas-sao"}
    assert p["options"] == {"style.theme": "dark", "database": "none", "tests.e2e": True}
    assert p["activeOperationId"] == op["id"]
    wait()
    op2 = assert_contract(api.as_(MAKER).get(f"/api/operations/{op['id']}"), "/operations/{operationId}")
    assert op2["status"] == "succeeded" and op2["progress"] == 100
    p2 = assert_contract(api.as_(MAKER).get(f"/api/projects/{p['id']}"), "/projects/{projectId}")
    assert p2["state"] == "building" and p2["stage"] == 2 and p2["activeOperationId"] is None
    assert p2["repo"]["url"] == f"https://github.com/acme/{p['slug']}" and p2["draftVersionId"]
    assert "publish" in p2["allowedActions"]
    acts = assert_contract(api.as_(MAKER).get(f"/api/projects/{p['id']}/activity"), "/projects/{projectId}/activity")
    assert [a["kind"] for a in acts["items"]] == ["project_ready", "project_created"]


def test_create_project_permissions_and_validation(api, area):
    base = {"areaId": area["id"], "name": "App"}
    for who in (REVIEWER, APPROVER):
        r = api.as_(who).post("/api/projects", json=base)
        assert r.status_code == 403 and r.json()["code"] == "forbidden_role", who
    r = api.as_(OUTSIDER).post("/api/projects", json=base)
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "areaId"
    r = api.as_(MAKER).post("/api/projects", json={**base, "options": {"database": "oracle"}})
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "options.database"
    r = api.as_(MAKER).post("/api/projects", json={**base, "options": {"foo": 1}})
    assert r.status_code == 422
    r = api.as_(MAKER).post("/api/projects", json={**base, "templateId": "nope"})
    assert r.status_code == 422
    r = api.as_(MAKER).post("/api/projects", json={**base, "slug": "1abc"})
    assert r.status_code == 422


def test_slug_uniqueness(api, area):
    mk = api.as_(MAKER)
    s1 = mk.post("/api/projects", json={"areaId": area["id"], "name": "Vendas"}).json()["project"]["slug"]
    s2 = mk.post("/api/projects", json={"areaId": area["id"], "name": "Vendas"}).json()["project"]["slug"]
    assert (s1, s2) == ("vendas", "vendas-2")
    r = mk.post("/api/projects", json={"areaId": area["id"], "name": "Xis", "slug": "vendas"})
    assert r.status_code == 409 and r.json()["code"] == "slug_taken"
    assert [e["field"] for e in r.json()["errors"]] == ["slug"]
    s3 = mk.post("/api/projects", json={"areaId": area["id"], "name": "2024 relatório"}).json()["project"]["slug"]
    assert s3 == "app-2024-relatorio"
    wait()


def test_setup_failure_then_retry(api, area):
    calls = {"n": 0}

    def flaky(ctx):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ApiError(502, "github_error", "O GitHub não respondeu",
                           f"Falhou com token {GH_FAKE}")
        return {"ok": True}

    hooks.setup_project = flaky
    mk = api.as_(MAKER)
    body = mk.post("/api/projects", json={"areaId": area["id"], "name": "Flaky"}).json()
    pid, opid = body["project"]["id"], body["operation"]["id"]
    wait()
    op = assert_contract(mk.get(f"/api/operations/{opid}"), "/operations/{operationId}")
    assert op["status"] == "failed" and op["error"]["code"] == "github_error"
    assert "ghp_" not in op["error"]["detail"]  # C6
    j = assert_contract(mk.get(f"/api/projects/{pid}/journey"), "/projects/{projectId}/journey")
    assert j["state"] == "setup_failed" and j["stages"][0]["status"] == "error"
    assert j["lastError"]["title"] == "O GitHub não respondeu" and "ghp_" not in j["lastError"]["detail"]
    assert {a["id"]: a["enabled"] for a in j["actions"]} == {"retry_setup": True, "sync": True}
    # revisor técnico não pode tentar de novo
    assert api.as_(REVIEWER).post(f"/api/projects/{pid}/retry-setup").status_code == 403
    r = mk.post(f"/api/projects/{pid}/retry-setup")
    assert_contract(r, "/projects/{projectId}/retry-setup", "post")
    assert r.status_code == 202 and r.json()["kind"] == "retry_setup"
    wait()
    assert mk.get(f"/api/projects/{pid}").json()["state"] == "building"
    assert mk.get(f"/api/projects/{pid}/journey").json()["lastError"] is None
    r = mk.post(f"/api/projects/{pid}/retry-setup")
    assert r.status_code == 409 and r.json()["code"] == "invalid_transition"


def test_unconfigured_github_fails_with_clear_message(api, area):
    hooks.reset()
    from vibe_studio.services.projects import register_operations
    register_operations()
    body = api.as_(MAKER).post("/api/projects", json={"areaId": area["id"], "name": "Sem GitHub"}).json()
    wait()
    j = api.as_(MAKER).get(f"/api/projects/{body['project']['id']}/journey").json()
    assert j["state"] == "setup_failed" and "GitHub" in j["lastError"]["title"]


def test_operation_lock_returns_409(api, project):
    with dbs.session_scope() as s:
        p = s.get(Project, project["id"])
        p.state = "setup_failed"
        op = Operation(project_id=p.id, kind="create_project", status="running", created_by=MAKER)
        s.add(op)
        s.flush()
        p.active_operation_id = op.id
    r = api.as_(MAKER).post(f"/api/projects/{project['id']}/retry-setup")
    assert r.status_code == 409 and r.json()["code"] == "operation_in_progress"
    j = api.as_(MAKER).get(f"/api/projects/{project['id']}/journey").json()
    assert {a["id"]: a.get("disabledReason") for a in j["actions"]}["retry_setup"].startswith("Aguarde")


def test_visibility_list_filters_and_pagination(api, area):
    mk = api.as_(MAKER)
    ids = [mk.post("/api/projects", json={"areaId": area["id"], "name": f"Proj {i}"}).json()["project"]["id"]
           for i in range(5)]
    wait()
    assert api.as_(OUTSIDER).get(f"/api/projects/{ids[0]}").status_code == 404
    assert api.as_(OUTSIDER).get("/api/projects").json()["items"] == []
    page1 = assert_contract(mk.get("/api/projects?limit=2"), "/projects")
    assert [p["id"] for p in page1["items"]] == ids[::-1][:2] and page1["nextCursor"]
    page2 = mk.get(f"/api/projects?limit=2&cursor={page1['nextCursor']}").json()
    page3 = mk.get(f"/api/projects?limit=2&cursor={page2['nextCursor']}").json()
    assert [p["id"] for p in page2["items"] + page3["items"]] == ids[::-1][2:]
    assert page3["nextCursor"] is None
    assert len(mk.get("/api/projects?state=building").json()["items"]) == 5
    assert mk.get("/api/projects?state=creating_repo").json()["items"] == []
    assert mk.get("/api/projects?state=xyz").status_code == 422
    assert mk.get(f"/api/projects?areaId={area['id']}").json()["items"]
    assert mk.get("/api/projects?areaId=outra").json()["items"] == []
    assert mk.get("/api/projects?limit=0").status_code == 422
    assert mk.get("/api/projects?cursor=@@@").status_code == 422


def test_update_and_archive(api, project):
    url = f"/api/projects/{project['id']}"
    assert api.as_(APPROVER).patch(url, json={"name": "Novo"}).status_code == 403
    body = assert_contract(api.as_(MAKER).patch(url, json={"name": "Painel Novo", "description": "x"}),
                           "/projects/{projectId}", "patch")
    assert body["name"] == "Painel Novo" and body["slug"] == project["slug"]
    assert api.as_(MAKER2).delete(url).status_code == 403  # maker que não criou
    assert api.as_(MAKER).delete(url).status_code == 204
    assert api.as_(MAKER).get(url).status_code == 404
    assert api.as_(MAKER).get("/api/projects").json()["items"] == []


def test_journey_view_by_role(api, project):
    url = f"/api/projects/{project['id']}/journey"
    j = assert_contract(api.as_(MAKER).get(url), "/projects/{projectId}/journey")
    assert j["title"] == "Construa o seu app" and j["waitingOn"] == "user" and j["currentStage"] == 2
    assert all(a["enabled"] for a in j["actions"])
    assert j["links"]["repoUrl"].startswith("https://github.com/acme/")
    j = api.as_(APPROVER).get(url).json()
    disabled = {a["id"]: a["disabledReason"] for a in j["actions"] if not a["enabled"]}
    assert set(disabled) == {"send_message", "select_data", "restore_version", "refresh_preview", "publish"}
    p = api.as_(APPROVER).get(f"/api/projects/{project['id']}").json()
    assert p["allowedActions"] == ["sync"]


def test_segregation_reason_on_journey(api, project):
    with dbs.session_scope() as s:
        p = s.get(Project, project["id"])
        p.state = "in_business_review"
        s.add(Release(project_id=p.id, number=1, feature_branch="feature/v1", release_branch="release/v1",
                      publishers=[MAKER2]))
    j = api.as_(MAKER2).get(f"/api/projects/{project['id']}/journey").json()
    approve = next(a for a in j["actions"] if a["id"] == "approve")
    assert approve["enabled"] is False and "não pode aprová-la" in approve["disabledReason"]
    j = api.as_(APPROVER).get(f"/api/projects/{project['id']}/journey").json()
    assert next(a for a in j["actions"] if a["id"] == "approve")["enabled"] is True


def test_sync_calls_hooks(api, project):
    from vibe_studio.journey.machine import try_fire

    def fake_sync(session, p, actor):
        p.state = "in_tech_review"
        try_fire(session, p, "feature_pr_merged", actor="github")

    hooks.sync_project_hooks.append(fake_sync)
    body = assert_contract(api.as_(REVIEWER).post(f"/api/projects/{project['id']}/sync"),
                           "/projects/{projectId}/sync", "post")
    assert body["state"] == "deploying_staging" and body["stage"] == 4


def test_operation_not_visible_to_outsiders(api, project):
    with dbs.session_scope() as s:
        op_id = s.query(Operation).filter_by(project_id=project["id"]).one().id
    assert api.as_(OUTSIDER).get(f"/api/operations/{op_id}").status_code == 404
    assert api.as_(MAKER).get("/api/operations/nao-existe").status_code == 404
