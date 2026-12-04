from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker

from vibe_studio import hooks, operations
from vibe_studio.databricks.preflight import probe_host as REAL_PROBE_HOST  # noqa: F401 - usado nos testes
from vibe_studio.settings import get_settings

ADMIN = "admin@empresa.com"
MAKER = "maker@empresa.com"
MAKER2 = "maker2@empresa.com"
REVIEWER = "ti@empresa.com"
APPROVER = "negocio@empresa.com"
OUTSIDER = "fora@empresa.com"

_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "testserver", None}


def _hermetic_network() -> None:
    """Testes herméticos (CI público): DNS e conexões para fora de loopback falham com mensagem clara.

    Quem precisa simular rede (ex.: sonda de host) faz monkeypatch de socket.getaddrinfo/httpx.get no próprio teste.
    """
    import socket

    real_gai, real_connect = socket.getaddrinfo, socket.socket.connect

    def getaddrinfo(host, *a, **k):
        if host not in _LOCAL_HOSTS:
            raise RuntimeError(f"teste tentou resolver DNS real ({host}); faça mock da rede")
        return real_gai(host, *a, **k)

    def connect(self, address):
        if self.family in (socket.AF_INET, socket.AF_INET6) and address[0] not in _LOCAL_HOSTS:
            raise RuntimeError(f"teste tentou abrir conexão real ({address!r}); faça mock da rede")
        return real_connect(self, address)

    socket.getaddrinfo = getaddrinfo
    socket.socket.connect = connect


_hermetic_network()

CONTRACTS = Path(__file__).resolve().parents[3] / "contracts"
SPEC = yaml.safe_load((CONTRACTS / "openapi.yaml").read_text())


def _resolve(node: dict[str, Any]) -> dict[str, Any]:
    while "$ref" in node:
        parts = node["$ref"].lstrip("#/").split("/")
        cur: Any = SPEC
        for part in parts:
            cur = cur[part]
        node = cur
    return node


def contract_schema(path: str, method: str, status: int) -> dict[str, Any]:
    op = SPEC["paths"][path][method.lower()]
    resp = _resolve(op["responses"][str(status)])
    content = resp["content"]
    media = content.get("application/json") or content.get("application/problem+json")
    return {**media["schema"], "components": SPEC["components"]}


def assert_contract(response, path: str, method: str = "get") -> Any:
    """Valida o corpo da resposta contra o schema do openapi.yaml para (path, método, status)."""
    body = response.json()
    schema = contract_schema(path, method, response.status_code)
    errors = sorted(Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(body),
                    key=lambda e: list(e.path))
    assert not errors, "\n".join(f"{list(e.path)}: {e.message}" for e in errors[:10])
    return body


class Api:
    """TestClient com troca de usuário (header X-VS-Dev-User, aceito só em VS_AUTH_MODE=dev)."""

    def __init__(self, client: TestClient):
        self.client = client
        self.user = ADMIN

    def as_(self, email: str) -> Api:
        other = Api(self.client)
        other.user = email
        return other

    def _h(self, kw: dict) -> dict:
        headers = dict(kw.pop("headers", {}) or {})
        headers.setdefault("X-VS-Dev-User", self.user)
        kw["headers"] = headers
        return kw

    def get(self, url: str, **kw):
        return self.client.get(url, **self._h(kw))

    def post(self, url: str, **kw):
        return self.client.post(url, **self._h(kw))

    def put(self, url: str, **kw):
        return self.client.put(url, **self._h(kw))

    def patch(self, url: str, **kw):
        return self.client.patch(url, **self._h(kw))

    def delete(self, url: str, **kw):
        return self.client.delete(url, **self._h(kw))


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    # Arquivo (não :memory:): o worker de operações usa outra conexão/thread, como em produção.
    monkeypatch.setenv("VS_AUTH_MODE", "dev")
    monkeypatch.setenv("VS_DATABASE_URL", f"sqlite:///{tmp_path / 'vs.db'}")
    monkeypatch.setenv("VS_PLATFORM_ADMINS", ADMIN)
    monkeypatch.setenv("VS_SIMULATE_INTEGRATIONS", "true")
    monkeypatch.delenv("DATABRICKS_APP_NAME", raising=False)
    monkeypatch.delenv("VS_WORKSPACE_ROOT", raising=False)
    monkeypatch.setenv("DATABRICKS_CLIENT_ID", "sp-plataforma")  # como no Databricks Apps (raiz das prévias, D3)
    get_settings.cache_clear()
    hooks.reset()
    from vibe_studio.databricks import preflight

    monkeypatch.setattr(preflight, "probe_host", lambda host: "ok")  # sem rede nos testes (há teste próprio)
    # o original fica em REAL_PROBE_HOST (capturado no import do conftest)
    from vibe_studio.github.client import set_github_client

    set_github_client(None)
    yield
    from vibe_studio.agent import llm, turns

    operations.wait_all()
    turns.wait_all()
    from vibe_studio.databricks import client as dbx
    from vibe_studio.preview import provisioner

    provisioner.wait_idle()
    operations.shutdown()
    turns.shutdown()
    provisioner.shutdown()
    dbx.set_platform_client(None)
    from vibe_studio.github.client import set_github_client

    set_github_client(None)
    dbx.set_user_client_factory(None)
    llm.set_llm(None)
    hooks.reset()
    get_settings.cache_clear()


@pytest.fixture
def api(env: None) -> Iterator[Api]:
    from vibe_studio.main import create_app

    with TestClient(create_app()) as c:
        yield Api(c)


def wait() -> None:
    """Espera operações e turns em background (um turn pode nascer ao fim de uma operação)."""
    from vibe_studio.agent import turns
    from vibe_studio.preview import provisioner

    for _ in range(3):
        operations.wait_all()
        turns.wait_all()
        provisioner.wait_idle()


@pytest.fixture
def area(api: Api) -> dict[str, Any]:
    r = api.post("/api/areas", json={"name": "Comercial", "slug": "comercial", "githubOwner": "acme"})
    assert r.status_code == 201, r.text
    a = r.json()
    members = [
        {"email": ADMIN, "roles": ["admin"]},
        {"email": MAKER, "roles": ["maker"]},
        {"email": MAKER2, "roles": ["maker", "business_approver"]},
        {"email": REVIEWER, "roles": ["tech_reviewer"]},
        {"email": APPROVER, "roles": ["business_approver"]},
    ]
    r = api.put(f"/api/areas/{a['id']}/members", json={"items": members})
    assert r.status_code == 200, r.text
    return a


@pytest.fixture
def project(api: Api, area: dict[str, Any]) -> dict[str, Any]:
    r = api.as_(MAKER).post("/api/projects", json={"areaId": area["id"], "name": "Painel de Vendas"})
    assert r.status_code == 202, r.text
    wait()
    return api.as_(MAKER).get(f"/api/projects/{r.json()['project']['id']}").json()


def dump(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2)
