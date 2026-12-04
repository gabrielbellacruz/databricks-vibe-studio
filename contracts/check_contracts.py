"""Valida os contratos: OpenAPI 3.1 válido e coerência com state-machine.json.

Uso: uv run --with openapi-spec-validator --with pyyaml python contracts/check_contracts.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import yaml
from openapi_spec_validator import validate

ROOT = Path(__file__).parent


def main() -> int:
    errors: list[str] = []
    spec = yaml.safe_load((ROOT / "openapi.yaml").read_text())
    validate(spec)  # levanta exceção se inválido

    sm = json.loads((ROOT / "state-machine.json").read_text())
    schemas = spec["components"]["schemas"]
    api_states = set(schemas["ProjectState"]["enum"])
    api_actions = set(schemas["ActionId"]["enum"])
    sm_states = set(sm["states"])
    sm_actions = set(sm["actions"])

    if api_states != sm_states:
        errors.append(f"ProjectState difere: api-sm={api_states - sm_states} sm-api={sm_states - api_states}")
    if api_actions != sm_actions:
        errors.append(f"ActionId difere: api-sm={api_actions - sm_actions} sm-api={sm_actions - api_actions}")
    if sm["initialState"] not in sm_states:
        errors.append("initialState inválido")

    stage_ids = [s["id"] for s in sm["stages"]]
    if stage_ids != schemas["Journey"]["properties"]["stages"]["items"]["properties"]["id"]["enum"]:
        errors.append("ids de etapa diferem entre state-machine e Journey")

    roles = set(sm["roles"])
    for name, action in sm["actions"].items():
        if not set(action["roles"]) <= roles:
            errors.append(f"ação {name} com papel desconhecido")

    reachable = {sm["initialState"]}
    for name, st in sm["states"].items():
        if not 1 <= st["stage"] <= 5:
            errors.append(f"estado {name} com etapa inválida")
        for a in st["actions"]:
            if a not in sm_actions:
                errors.append(f"estado {name}: ação desconhecida {a}")
    special = set(sm.get("specialTargets", {}))
    seen = set()
    for t in sm["transitions"]:
        if t["from"] not in sm_states:
            errors.append(f"transição com estado desconhecido: {t}")
        if t["to"] in special:
            origins = t.get("originStates") or []
            if not origins or not set(origins) <= sm_states:
                errors.append(f"transição {t['to']} sem originStates válidos: {t}")
            # cada origem precisa de fato levar ao estado 'from'
            for o in origins:
                if not any(x["from"] == o and x["to"] == t["from"] for x in sm["transitions"]):
                    errors.append(f"origem {o} não leva a {t['from']}")
        elif t["to"] not in sm_states:
            errors.append(f"transição com estado desconhecido: {t}")
        key = (t["from"], t["event"])
        if key in seen:
            errors.append(f"transição duplicada (não determinística): {key}")
        seen.add(key)
        for e in t.get("effects", []):
            if e not in sm["effects"]:
                errors.append(f"efeito desconhecido {e}")
    changed = True
    while changed:
        changed = False
        for t in sm["transitions"]:
            targets = t.get("originStates", []) if t["to"] in special else [t["to"]]
            for to in targets:
                if t["from"] in reachable and to not in reachable:
                    reachable.add(to)
                    changed = True
    if reachable != sm_states:
        errors.append(f"estados inalcançáveis: {sm_states - reachable}")

    for e in errors:
        print("ERRO:", e)
    if not errors:
        print(f"OK: openapi válido ({len(spec['paths'])} paths), {len(sm_states)} estados, "
              f"{len(sm['transitions'])} transições, {len(sm_actions)} ações coerentes")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
