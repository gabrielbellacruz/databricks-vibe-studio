"""C6 (redação), autenticação por modo, migrações, recuperação após reinício, paridade com o contrato."""

from __future__ import annotations

import logging

import pytest
from conftest import MAKER, SPEC, wait
from fakesecrets import BEARER_FAKE, DAPI_FAKE, GH_FAKE, GH_PAT_FAKE, GHS_FAKE, fake_jwt, fake_pem
from fastapi.testclient import TestClient

from vibe_studio import operations
from vibe_studio.auth import CurrentUser
from vibe_studio.db import session as dbs
from vibe_studio.db.models import Operation, Project, Turn
from vibe_studio.ids import uuid7
from vibe_studio.redaction import REDACTED, RedactingFilter, redact, redact_text
from vibe_studio.settings import Settings, get_settings

SECRETS = [  # montados em tempo de execução (tests/fakesecrets.py); mesmos formatos cobertos pela redação
    DAPI_FAKE,
    GH_FAKE,
    GHS_FAKE,
    GH_PAT_FAKE,
    fake_jwt("user@x.com"),
    fake_pem(),
    BEARER_FAKE,
]


@pytest.mark.parametrize("secret", SECRETS)
def test_redact_text_patterns(secret):
    out = redact_text(f"erro ao chamar api com {secret} no meio")
    assert REDACTED in out
    assert secret.split("\n")[0][8:] not in out


def test_redact_dict_sensitive_keys_and_headers():
    data = {"headers": {"Authorization": "x", "X-Forwarded-Access-Token": "y", "Accept": "json"},
            "client_secret": "s", "nested": [{"password": "p"}, "ok"], "count": 3}
    out = redact(data)
    assert out["headers"] == {"Authorization": REDACTED, "X-Forwarded-Access-Token": REDACTED, "Accept": "json"}
    assert out["client_secret"] == REDACTED and out["nested"][0]["password"] == REDACTED
    assert out["nested"][1] == "ok" and out["count"] == 3


def test_logging_filter_redacts_message_and_args(caplog):
    logger = logging.getLogger("vibe_studio.test")
    caplog.handler.addFilter(RedactingFilter())
    with caplog.at_level(logging.INFO):
        logger.info("token obo %s recebido", SECRETS[4])
        try:
            raise RuntimeError(f"falhou com {SECRETS[1]}")
        except RuntimeError:
            logger.exception("erro")
    text = caplog.text
    assert SECRETS[4] not in text and SECRETS[1] not in text and REDACTED in text


def test_current_user_repr_hides_obo_token():
    u = CurrentUser(email="a@x.com", display_name="a", obo_token=SECRETS[4])
    assert SECRETS[4] not in repr(u) and SECRETS[4] not in str(u)


def test_databricks_apps_auth_headers(env, monkeypatch):
    monkeypatch.setenv("VS_AUTH_MODE", "databricks_apps")
    monkeypatch.setenv("VS_SIMULATE_INTEGRATIONS", "false")
    get_settings.cache_clear()
    from vibe_studio.main import create_app

    with TestClient(create_app()) as c:
        r = c.get("/api/me")
        assert r.status_code == 401 and r.json()["code"] == "unauthenticated"
        # o header de dev é ignorado fora do modo dev
        assert c.get("/api/me", headers={"X-VS-Dev-User": "admin@empresa.com"}).status_code == 401
        r = c.get("/api/me", headers={"X-Forwarded-Email": "Admin@Empresa.com",
                                      "X-Forwarded-Preferred-Username": "Admin",
                                      "X-Forwarded-Access-Token": SECRETS[4]})
        assert r.status_code == 200
        assert r.json() == {"email": "admin@empresa.com", "displayName": "Admin", "isPlatformAdmin": True,
                            "areas": []}
        assert SECRETS[4] not in r.text


def test_alb_mode_rejects_missing_or_forged_identity(env, monkeypatch):
    monkeypatch.setenv("VS_AUTH_MODE", "alb_oidc")
    monkeypatch.setenv("VS_SIMULATE_INTEGRATIONS", "false")
    monkeypatch.setenv("VS_ALB_REGION", "us-east-1")
    monkeypatch.setenv("VS_ALB_ARN", "arn:aws:elasticloadbalancing:us-east-1:1:loadbalancer/app/x/1")
    get_settings.cache_clear()
    from vibe_studio.main import create_app

    with TestClient(create_app()) as c:
        assert c.get("/api/me").status_code == 401
        forged = fake_jwt("a@x.com", header={"alg": "ES256", "kid": "k", "signer": "arn:evil"}, signature="sig")
        assert c.get("/api/me", headers={"X-Amzn-Oidc-Data": forged}).status_code == 401


def test_dev_mode_and_simulation_guards(monkeypatch):
    monkeypatch.setenv("DATABRICKS_APP_NAME", "vibe-studio")
    with pytest.raises(RuntimeError, match="dev"):
        Settings(auth_mode="dev").assert_safe()
    monkeypatch.delenv("DATABRICKS_APP_NAME")
    with pytest.raises(RuntimeError, match="SIMULATE"):
        Settings(auth_mode="databricks_apps", simulate_integrations=True).assert_safe()


def test_platform_admins_parsing():
    assert Settings(platform_admins="A@x.com, b@x.com").platform_admins == ["a@x.com", "b@x.com"]
    assert Settings(platform_admins='["c@x.com"]').platform_admins == ["c@x.com"]
    assert Settings(platform_admins="").platform_admins == []


def test_in_memory_sqlite_rejected():
    with pytest.raises(ValueError):
        dbs.make_engine("sqlite://")


def test_uuid7_monotonic_and_versioned():
    ids = [uuid7() for _ in range(5000)]
    assert ids == sorted(ids) and len(set(ids)) == len(ids)
    assert all(i[14] == "7" and i[19] in "89ab" for i in ids)


def test_migrations_match_models(env, tmp_path):
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    from vibe_studio.db.models import Base

    engine = dbs.configure(f"sqlite:///{tmp_path / 'mig.db'}")
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == []


def test_recover_marks_orphans_failed(api, area):
    body = api.as_(MAKER).post("/api/projects", json={"areaId": area["id"], "name": "Orfao"}).json()
    wait()
    pid = body["project"]["id"]
    with dbs.session_scope() as s:
        p = s.get(Project, pid)
        p.state = "creating_repo"
        op = Operation(project_id=pid, kind="create_project", status="running", created_by=MAKER)
        t = Turn(project_id=pid, status="running")
        s.add_all([op, t])
        s.flush()
        p.active_operation_id, p.active_turn_id = op.id, t.id
        op_id, turn_id = op.id, t.id
    assert operations.recover() == 1
    with dbs.session_scope() as s:
        p = s.get(Project, pid)
        assert p.state == "setup_failed" and p.active_operation_id is None and p.active_turn_id is None
        assert s.get(Operation, op_id).error["code"] == "interrupted"
        assert s.get(Turn, turn_id).status == "failed"


def test_implemented_routes_exist_in_contract(api):
    """Toda rota exposta em /api tem o mesmo path, método e operationId em contracts/openapi.yaml."""
    generated = api.client.app.openapi()["paths"]
    contract = {(p, m): op["operationId"] for p, item in SPEC["paths"].items()
                for m, op in item.items() if m in ("get", "post", "put", "patch", "delete")}
    implemented = {}
    for path, item in generated.items():
        assert path.startswith("/api/"), path
        for method, op in item.items():
            implemented[(path[len("/api"):], method)] = op["operationId"]
    missing = {k: v for k, v in implemented.items() if contract.get(k) != v}
    assert not missing, f"rotas fora do contrato: {missing}"
    t4 = {"getHealth", "getMe", "getConfig", "listAreas", "createArea", "getArea", "updateArea",
          "listAreaMembers", "replaceAreaMembers", "listTemplates", "listProjects", "createProject",
          "getProject", "updateProject", "archiveProject", "retryProjectSetup", "getJourney", "listActivity",
          "syncProject", "getOperation"}
    assert t4 <= set(implemented.values())


@pytest.mark.parametrize("value,ok", [("vs1a2b3c4d", True), ("abcd", True), ("abc", False), ("Vs78", False),
                                      ("vs-78c1", False), ("a" * 13, False)])
def test_installation_id_format(value, ok):
    from pydantic import ValidationError

    if ok:
        assert Settings(installation_id=value).installation_id == value
    else:
        with pytest.raises(ValidationError):
            Settings(installation_id=value)


def test_invalid_installation_id_blocks_startup(env, monkeypatch):
    from pydantic import ValidationError

    monkeypatch.setenv("VS_INSTALLATION_ID", "Inválido!")
    get_settings.cache_clear()
    from vibe_studio.main import create_app

    with pytest.raises(ValidationError):
        create_app()


def test_lakebase_url_requires_endpoint(monkeypatch):
    from vibe_studio.db.session import _lakebase_url

    for k, v in {"PGHOST": "h.lakebase", "PGUSER": "sp-id", "PGDATABASE": "databricks_postgres"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("LAKEBASE_ENDPOINT", raising=False)
    monkeypatch.delenv("VS_LAKEBASE_ENDPOINT", raising=False)
    with pytest.raises(RuntimeError, match="LAKEBASE_ENDPOINT"):
        _lakebase_url()
    monkeypatch.setenv("VS_LAKEBASE_ENDPOINT", "projects/vibe-studio/branches/production/endpoints/primary")
    url, token = _lakebase_url()
    assert url.host == "h.lakebase" and url.query["sslmode"] == "require"
    assert token.endpoint.endswith("/endpoints/primary")


def test_migration_renames_protection_activity(tmp_path):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import text

    from vibe_studio.db import session as dbs

    engine = dbs.make_engine(f"sqlite:///{tmp_path / 'm.db'}")
    cfg = Config()
    cfg.set_main_option("script_location", str(dbs.Path(dbs.__file__).parent / "migrations"))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0010")
        conn.execute(text("INSERT INTO areas (id, name, slug, github_owner, created_by, created_at) "
                          "VALUES ('a', 'A', 'aa', 'o', 'x', '2026-01-01')"))
        conn.execute(text("INSERT INTO projects (id, area_id, name, slug, template_id, options, repo_visibility, "
                          "app_name_dev, app_name_staging, app_name_prod, state, state_changed_at, stage_completed_at, "
                          "current_release_number, created_by, created_at, updated_at, row_version) VALUES "
                          "('p', 'a', 'P', 'pp', 't', '{}', 'public', 'pp-dev', 'pp-stg', 'pp', 'building', "
                          "'2026-01-01', '{}', 1, 'x', '2026-01-01', '2026-01-01', 1)"))
        conn.execute(text("INSERT INTO activities (id, project_id, at, actor, kind, title) VALUES "
                          "('x1', 'p', '2026-01-01', 'system', 'protections_updated', 't')"))
        command.upgrade(cfg, "head")
        assert conn.execute(text("SELECT kind FROM activities WHERE id='x1'")).scalar() == "protection_updated"
