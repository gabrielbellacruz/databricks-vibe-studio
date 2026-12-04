import json

import yaml
from fastapi.testclient import TestClient

from vibe_studio.main import create_app
from vibe_studio.settings import get_settings


def test_health():
    client = TestClient(create_app())
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_contracts_are_loadable_and_consistent():
    d = get_settings().contracts_dir
    spec = yaml.safe_load((d / "openapi.yaml").read_text())
    sm = json.loads((d / "state-machine.json").read_text())
    assert set(spec["components"]["schemas"]["ProjectState"]["enum"]) == set(sm["states"])
    assert "/health" in spec["paths"]


def test_platform_admins_comma_separated(monkeypatch):
    from vibe_studio.settings import Settings

    monkeypatch.setenv("VS_PLATFORM_ADMINS", "A@x.com, b@x.com")
    assert Settings().platform_admins == ["a@x.com", "b@x.com"]
