"""Verificação real do T6: um prompt → Claude (Databricks Model Serving) → app gerado → lint/typecheck/testes.

Uso (custa 1 turn do modelo):
  cd apps/api && DATABRICKS_CONFIG_PROFILE=<profile> VS_LLM_ENDPOINT=databricks-claude-opus-5-5 \\
    uv run python scripts/agent_e2e.py --out /tmp/vs-e2e
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TEMPLATE = ROOT / "templates" / "app-template"
PROMPT = ("Quero um painel de vendas da padaria: na página inicial, mostre o faturamento total, a quantidade de "
          "itens vendidos e o ticket médio, e um gráfico de barras com o faturamento por produto. Use a tabela "
          "de vendas que escolhi.")
TABLE = "samples.bakehouse.sales_transactions"
COLUMNS = [{"name": n, "type": t} for n, t in [
    ("transactionID", "bigint"), ("customerID", "bigint"), ("franchiseID", "bigint"), ("dateTime", "timestamp"),
    ("product", "string"), ("quantity", "bigint"), ("unitPrice", "bigint"), ("totalPrice", "bigint"),
    ("paymentMethod", "string"), ("cardNumber", "bigint")]]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=tempfile.mkdtemp(prefix="vs-e2e-"))
    ap.add_argument("--prompt", default=PROMPT)
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    os.environ.update({"VS_AUTH_MODE": "dev", "VS_DATABASE_URL": f"sqlite:///{out / 'vs.db'}",
                       "VS_PLATFORM_ADMINS": "dev@example.com", "VS_SIMULATE_INTEGRATIONS": "true",
                       "VS_TEMPLATE_DIR": str(TEMPLATE), "VS_AGENT_NODE_MODULES": str(TEMPLATE / "node_modules")})
    assert os.environ.get("VS_LLM_ENDPOINT"), "defina VS_LLM_ENDPOINT"

    from fastapi.testclient import TestClient

    from vibe_studio.db import session as dbs
    from vibe_studio.db.models import DataSource
    from vibe_studio.main import create_app
    from vibe_studio.services.versions import load_files

    with TestClient(create_app()) as c:
        area = c.post("/api/areas", json={"name": "Varejo", "slug": "varejo", "githubOwner": "minha-org"}).json()
        pr = c.post("/api/projects", json={"areaId": area["id"], "name": "Painel Padaria"}).json()["project"]
        pid = pr["id"]
        for _ in range(50):
            if c.get(f"/api/projects/{pid}").json()["state"] == "building":
                break
            time.sleep(0.2)
        with dbs.session_scope() as s:
            s.add(DataSource(project_id=pid, table_full_name=TABLE, columns_snapshot=COLUMNS, added_by="dev@example.com"))
        t0 = time.time()
        r = c.post(f"/api/projects/{pid}/messages", json={"text": args.prompt})
        assert r.status_code == 202, r.text
        tid = r.json()["turn"]["id"]
        after, events = 0, []
        while True:
            ev = c.get(f"/api/projects/{pid}/turns/{tid}/events", params={"after": after}).json()
            for e in ev["items"]:
                events.append(e)
                if e["type"] == "tool_call" and e["data"]["status"] != "started":
                    print(f"[{time.time() - t0:5.0f}s] {e['data']['status']:8} {e['data']['label']}")
                elif e["type"] in ("version_created", "error", "done"):
                    print(f"[{time.time() - t0:5.0f}s] {e['type']}: {json.dumps(e['data'], ensure_ascii=False)}")
            after = ev["lastSeq"]
            if ev["turnStatus"] in ("succeeded", "failed", "cancelled") and any(e["type"] == "done" for e in events):
                break
            time.sleep(1)
        turn = c.get(f"/api/projects/{pid}/turns/{tid}").json()
        msgs = c.get(f"/api/projects/{pid}/messages").json()["items"]
        files = c.get(f"/api/projects/{pid}/versions/draft/files").json()["items"]
        changed = [f for f in files if f.get("changedInVersion")]
        (out / "events.json").write_text(json.dumps(events, ensure_ascii=False, indent=1))
        print(f"\nturn: {turn['status']} em {time.time() - t0:.0f}s; eventos: {len(events)}")
        print("resposta:", msgs[-1]["content"])
        print("arquivos alterados:", json.dumps([(f["path"], f["changedInVersion"]) for f in changed], ensure_ascii=False))
        with dbs.session_scope() as s:
            from vibe_studio.db.models import Project
            app_files = load_files(s, s.get(Project, pid).draft_version_id)

    app = out / "app"
    for p, b in app_files.items():
        (app / p).parent.mkdir(parents=True, exist_ok=True)
        (app / p).write_bytes(b)
    if not (app / "node_modules").exists():
        (app / "node_modules").symlink_to(TEMPLATE / "node_modules", target_is_directory=True)
    ok = turn["status"] == "succeeded" and bool(changed)
    for name in ("lint", "typecheck", "test"):
        res = subprocess.run(["npm", "run", "-s", name], cwd=app, capture_output=True, text=True, check=False)
        print(f"npm run {name}: {'OK' if res.returncode == 0 else 'FALHOU'}")
        (out / f"{name}.log").write_text(res.stdout + res.stderr)
        if res.returncode != 0:
            print("\n".join((res.stdout + res.stderr).splitlines()[-30:]))
            ok = False
    print(f"\nsaída em {out}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
