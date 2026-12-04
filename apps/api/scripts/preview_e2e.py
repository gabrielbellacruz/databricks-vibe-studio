"""Verificação real do T7: UC (escolher tabela) → prévia no Databricks Apps (<slug>-dev) → URL acessível.

Usa como versão do app um diretório gerado pelo agente (ex.: saída de scripts/agent_e2e.py em /tmp/vs-e2e/app).
Uso: DATABRICKS_CONFIG_PROFILE=<p> uv run python scripts/preview_e2e.py --app-dir /tmp/vs-e2e/app --slug vs-teste
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

TABLE = "samples.bakehouse.sales_transactions"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--app-dir", required=True)
    ap.add_argument("--slug", default="vs-teste-padaria")
    ap.add_argument("--table", default=TABLE)
    args = ap.parse_args()
    out = Path(tempfile.mkdtemp(prefix="vs-prev-"))
    os.environ.update({"VS_AUTH_MODE": "dev", "VS_DATABASE_URL": f"sqlite:///{out / 'vs.db'}",
                       "VS_PLATFORM_ADMINS": "dev@example.com", "VS_SIMULATE_INTEGRATIONS": "true"})
    from fastapi.testclient import TestClient

    from vibe_studio.db import session as dbs
    from vibe_studio.db.models import Project
    from vibe_studio.main import create_app
    from vibe_studio.services.projects import load_template_dir
    from vibe_studio.services.versions import create_version
    from vibe_studio.settings import get_settings

    with TestClient(create_app()) as c:
        area = c.post("/api/areas", json={"name": "Varejo", "slug": "varejo", "githubOwner": "minha-org"}).json()
        p = c.post("/api/projects", json={"areaId": area["id"], "name": "Painel Padaria", "slug": args.slug}).json()
        pid = p["project"]["id"]
        for _ in range(50):
            if c.get(f"/api/projects/{pid}").json()["state"] == "building":
                break
            time.sleep(0.2)
        with dbs.session_scope() as s:  # versão = app gerado pelo agente (T6)
            proj = s.get(Project, pid)
            create_version(s, proj, load_template_dir(Path(args.app_dir)), source="agent", created_by="dev@example.com",
                           summary="Painel de vendas da padaria (gerado pelo assistente)")
        get_settings().simulate_integrations = False  # daqui em diante: Databricks de verdade
        cats = c.get("/api/data/catalogs").json()["items"]
        print("catálogos visíveis:", len(cats), "samples" in [x["name"] for x in cats])
        cat, sch, _ = args.table.split(".")
        tbls = c.get(f"/api/data/catalogs/{cat}/schemas/{sch}/tables").json()["items"]
        print(f"tabelas em {cat}.{sch}:", [t["name"] for t in tbls][:10])
        t = c.get(f"/api/data/tables/{args.table}", params={"sample": "true"}).json()
        print("colunas:", [x["name"] for x in t["columns"]], "| amostra:", len(t["sample"]["rows"]), "linhas")
        ds = c.put(f"/api/projects/{pid}/data-sources", json={"tables": [args.table]})
        assert ds.status_code == 200, ds.text
        print("data-sources:", ds.json()["warehouseId"], [x["fullName"] for x in ds.json()["tables"]])
        t0, last = time.time(), None
        while True:
            prev = c.get(f"/api/projects/{pid}/preview").json()
            line = f"{prev['status']}: {prev.get('message')}"
            if line != last:
                print(f"[{time.time() - t0:5.0f}s] {line}")
                last = line
            if prev["status"] in ("ready", "failed"):
                break
            if time.time() - t0 > 1500:
                print("tempo esgotado")
                return 1
            time.sleep(5)
        envs = c.get(f"/api/projects/{pid}/environments").json()["items"]
        print("ambientes:", [(e["environment"], e["status"]) for e in envs])
        (out / "preview.json").write_text(json.dumps(prev, ensure_ascii=False, indent=1))
        print("URL:", prev.get("url"), "\nsaída:", out)
        return 0 if prev["status"] == "ready" else 1


if __name__ == "__main__":
    sys.exit(main())
