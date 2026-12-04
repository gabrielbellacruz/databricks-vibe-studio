from __future__ import annotations

from conftest import ADMIN, APPROVER, MAKER, OUTSIDER, assert_contract


def test_health_me_config_templates(api):
    assert_contract(api.get("/api/health"), "/health")
    me = assert_contract(api.get("/api/me"), "/me")
    assert me["email"] == ADMIN and me["isPlatformAdmin"] is True
    cfg = assert_contract(api.get("/api/config"), "/config")
    assert cfg["authMode"] == "dev" and cfg["limits"]["turnPollIntervalMs"] == 1000
    t = assert_contract(api.get("/api/templates"), "/templates")
    assert t["items"][0]["id"] == "appkit-default"


def test_only_platform_admin_creates_area(api):
    r = api.as_(MAKER).post("/api/areas", json={"name": "Xis", "slug": "xx", "githubOwner": "acme"})
    assert r.status_code == 403 and r.headers["content-type"].startswith("application/problem+json")
    assert assert_contract(r, "/areas", "post")["code"] == "forbidden_role"
    r = api.post("/api/areas", json={"name": "Financeiro", "slug": "financeiro", "githubOwner": "acme"})
    body = assert_contract(r, "/areas", "post")
    assert body["myRoles"] == ["admin"] and r.headers["location"] == f"/api/areas/{body['id']}"
    r = api.post("/api/areas", json={"name": "Outra", "slug": "financeiro", "githubOwner": "acme"})
    assert r.status_code == 409 and r.json()["code"] == "slug_taken"
    assert [e["field"] for e in r.json()["errors"]] == ["slug"]  # contrato §8: a UI marca o campo


def test_area_validation_errors_are_problem_json(api):
    r = api.post("/api/areas", json={"name": "A", "slug": "Com Espaço", "githubOwner": ""})
    body = assert_contract(r, "/areas", "post")
    assert r.status_code == 422 and body["code"] == "validation_error"
    assert {e["field"] for e in body["errors"]} >= {"name", "slug", "githubOwner"}


def test_area_visibility_and_members(api, area):
    assert [a["id"] for a in api.as_(MAKER).get("/api/areas").json()["items"]] == [area["id"]]
    assert api.as_(OUTSIDER).get("/api/areas").json()["items"] == []
    assert api.as_(OUTSIDER).get(f"/api/areas/{area['id']}").status_code == 404
    got = assert_contract(api.as_(APPROVER).get(f"/api/areas/{area['id']}"), "/areas/{areaId}")
    assert got["myRoles"] == ["business_approver"]
    members = assert_contract(api.as_(MAKER).get(f"/api/areas/{area['id']}/members"), "/areas/{areaId}/members")
    assert len(members["items"]) == 5
    me = api.as_(MAKER).get("/api/me").json()
    assert me["areas"] == [{"areaId": area["id"], "roles": ["maker"]}]


def test_members_management_rules(api, area):
    url = f"/api/areas/{area['id']}/members"
    r = api.as_(MAKER).put(url, json={"items": [{"email": MAKER, "roles": ["admin"]}]})
    assert r.status_code == 403
    r = api.put(url, json={"items": [{"email": MAKER, "roles": ["maker"]}]})
    assert r.status_code == 422 and "administrador" in r.json()["detail"]
    r = api.put(url, json={"items": [{"email": "X@Empresa.com", "roles": ["admin", "maker"]},
                                     {"email": "x@empresa.com", "roles": ["maker"]}]})
    assert r.status_code == 422 and "repetido" in r.json()["detail"]
    r = api.put(url, json={"items": [{"email": "Novo@Empresa.com", "roles": ["admin", "maker", "maker"]}]})
    body = assert_contract(r, "/areas/{areaId}/members", "put")
    assert body["items"] == [{"email": "novo@empresa.com", "roles": ["admin", "maker"]}]
    # platform admin continua administrando mesmo sem ser membro
    assert api.get(f"/api/areas/{area['id']}").json()["myRoles"] == ["admin"]
    assert api.as_(MAKER).get(f"/api/areas/{area['id']}").status_code == 404


def test_update_area_requires_area_admin(api, area):
    url = f"/api/areas/{area['id']}"
    assert api.as_(MAKER).patch(url, json={"name": "Novo"}).status_code == 403
    body = assert_contract(api.patch(url, json={"name": "Comercial BR", "defaultCatalog": "main"}),
                           "/areas/{areaId}", "patch")
    assert body["name"] == "Comercial BR" and body["defaultCatalog"] == "main" and body["slug"] == "comercial"


def test_unknown_api_route_is_problem_404(api):
    r = api.get("/api/nao-existe")
    assert r.status_code == 404 and r.json()["code"] == "not_found"



def test_validation_messages_in_portuguese(api, area):
    url = f"/api/areas/{area['id']}/members"
    r = api.put(url, json={"items": [{"email": "a@empresa.com", "roles": ["admin"]},
                                     {"email": "b@empresa.com", "roles": ["maker"]},
                                     {"email": "nao-e-email", "roles": ["chefe"]}]})
    body = r.json()
    assert r.status_code == 422 and body["code"] == "validation_error"
    by_field = {e["field"]: e["message"] for e in body["errors"]}
    assert by_field["items.2.email"] == "Informe um e-mail válido."
    assert by_field["items.2.roles.0"].startswith("Valor inválido. Use um destes:")
    r = api.post("/api/areas", json={"slug": "x" * 40, "githubOwner": "acme", "description": "d" * 600})
    by_field = {e["field"]: e["message"] for e in r.json()["errors"]}
    assert by_field["name"] == "Campo obrigatório."
    assert by_field["slug"] == "Formato inválido."
    assert by_field["description"] == "Muito longo: use no máximo 500 caracteres."
    assert all(not any(w in m for w in ("value is", "Field required", "should")) for m in by_field.values())
    r = api.get("/api/projects?limit=0")
    assert r.json()["errors"][0] == {"field": "limit", "message": "Use um valor a partir de 1."}


def test_area_host_null_means_platform_workspace(api):
    """Contrato: stagingWorkspaceHost/prodWorkspaceHost aceitam null (= workspace da plataforma)."""
    r = api.post("/api/areas", json={"name": "Nula", "slug": "nula", "githubOwner": "acme",
                                     "prodWorkspaceHost": None, "stagingWorkspaceHost": None})
    body = assert_contract(r, "/areas", "post")
    assert body.get("prodWorkspaceHost") is None and body.get("stagingWorkspaceHost") is None  # ausente = plataforma
    r = api.patch(f"/api/areas/{body['id']}", json={"prodWorkspaceHost": "https://dbc-x.cloud.databricks.com",
                                                   "prodWarehouseId": "wh-x"})
    assert r.status_code == 200
    r = api.patch(f"/api/areas/{body['id']}", json={"prodWorkspaceHost": None, "prodWarehouseId": None})
    out = assert_contract(r, "/areas/{areaId}", "patch")
    assert out.get("prodWorkspaceHost") is None and "prodWarehouseId" not in out
