"""GitHub em memória com a mesma interface do `GitHubClient` (request/get/post/put/patch/delete).

Usado nos testes e no modo `VS_SIMULATE_INTEGRATIONS` (com `auto_ci=True`: check `ci` verde em todo commit,
workflow `deploy-staging` ao fazer merge em `release/*` e `deploy-prod` + tag `vN` ao fazer merge em `main`).
Implementa só as rotas que a plataforma usa. Regras: repo privado com plano free → 403 em rulesets/environments;
ruleset de `release/**` com reviews > 0 exige review APPROVED para o merge.
"""

from __future__ import annotations

import base64
import hashlib
import itertools
import json
import re
import threading
from pathlib import Path
from typing import Any

from vibe_studio.github.client import GitHubError

_ids = itertools.count(1000)


def git_blob_sha(content: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(content) + content).hexdigest()


def _sha(obj: Any) -> str:
    return hashlib.sha1(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


class FakeRepo:
    def __init__(self, owner: dict[str, Any], name: str, private: bool, template: str | None = None,
                 is_template: bool = False):
        self.id = next(_ids)
        self.owner, self.name, self.private = owner, name, private
        self.visibility = "private" if private else "public"
        self.is_template, self.template = is_template, template
        self.blobs: dict[str, bytes] = {}
        self.trees: dict[str, list[dict[str, Any]]] = {}
        self.commits: dict[str, dict[str, Any]] = {}
        self.refs: dict[str, str] = {}
        self.pulls: list[dict[str, Any]] = []
        self.reviews: dict[int, list[dict[str, Any]]] = {}
        self.comments: dict[int, list[str]] = {}
        self.rulesets: list[dict[str, Any]] = []
        self.environments: dict[str, dict[str, Any]] = {}
        self.variables: dict[str, str] = {}
        self.security: dict[str, Any] = {}
        self.collaborators: dict[str, str] = {}
        self.teams: dict[str, str] = {}
        self.runs: list[dict[str, Any]] = []
        self.checks: dict[str, list[dict[str, Any]]] = {}
        self.fork_approval: str | None = None
        self.actions_policies: list[dict[str, Any]] = []
        self.topics: list[str] = []
        self.deployments: list[dict[str, Any]] = []
        self.vulnerability_alerts = False
        self.security_fixes = True  # padrão que pode variar por conta/org

    @property
    def full_name(self) -> str:
        return f"{self.owner['login']}/{self.name}"

    def json(self) -> dict[str, Any]:
        d = {"id": self.id, "name": self.name, "full_name": self.full_name, "private": self.private,
             "visibility": self.visibility, "html_url": f"https://github.com/{self.full_name}",
             "default_branch": "main", "is_template": self.is_template,
             "owner": {"login": self.owner["login"], "id": self.owner["id"], "type": self.owner["type"]},
             "security_and_analysis": self.security}
        if self.template:
            d["template_repository"] = {"full_name": self.template}
        return d

    # git helpers
    def write_tree(self, files: dict[str, bytes]) -> str:
        entries = []
        for p, b in sorted(files.items()):
            sha = git_blob_sha(b)
            self.blobs[sha] = b
            entries.append({"path": p, "mode": "100644", "type": "blob", "sha": sha, "size": len(b)})
        tsha = _sha(entries)
        self.trees[tsha] = entries
        return tsha

    def commit(self, tree: str, parents: list[str], message: str) -> str:
        c = {"tree": tree, "parents": parents, "message": message, "n": next(_ids)}
        sha = _sha(c)
        self.commits[sha] = c
        return sha

    def files_at(self, commit_sha: str) -> dict[str, bytes]:
        tree = self.trees[self.commits[commit_sha]["tree"]]
        return {e["path"]: self.blobs[e["sha"]] for e in tree}


class FakeGitHub:
    def __init__(self, auto_ci: bool = True, login: str = "vibe-bot", plan: str | None = None):
        self.auto_ci = auto_ci
        self.login = login
        self.users: dict[str, dict[str, Any]] = {}
        self.repos: dict[str, FakeRepo] = {}
        self.calls: list[tuple[str, str]] = []
        self.fail: dict[tuple[str, str], tuple[int, str]] = {}  # (método, regex) → (status, msg)
        self.run_conclusion: dict[str, str] = {}  # workflow → conclusion
        self.run_annotations: dict[str, list[dict[str, str]]] = {}  # workflow → anotações do próximo run com falha
        self.env_urls: dict[str, str] = {}  # environment -> URL publicada pelo workflow no deployment
        self.run_logs: dict[str, str] = {}  # workflow -> log do job do próximo run com falha  # workflow -> log do job do próximo run com falha
        self.is_app = False
        self.app_id = None
        self._lock = threading.RLock()
        self.add_user(login, plan=plan)

    # --- configuração ---------------------------------------------------------------------------------
    def add_user(self, login: str, type_: str = "User", plan: str | None = None) -> dict[str, Any]:
        u = {"login": login, "id": next(_ids), "type": type_, "plan": {"name": plan} if plan else None}
        self.users[login.lower()] = u
        return u

    def seed_template(self, full_name: str, template_dir: Path | None = None,
                      files: dict[str, bytes] | None = None) -> FakeRepo:
        owner, name = full_name.split("/", 1)
        u = self.users.get(owner.lower()) or self.add_user(owner)
        if files is None:
            if template_dir and Path(template_dir).is_dir():
                from vibe_studio.services.projects import load_template_dir

                files = load_template_dir(Path(template_dir))
            else:
                files = minimal_template()
        repo = FakeRepo(u, name, private=False, is_template=True)
        repo.refs["heads/main"] = repo.commit(repo.write_tree(files), [], "Template inicial")
        self.repos[full_name.lower()] = repo
        return repo

    def repo(self, full_name: str) -> FakeRepo:
        return self.repos[full_name.lower()]

    def authenticated_login(self) -> str | None:
        return self.login

    def text(self, path: str, limit: int = 2_000_000) -> str:
        m = re.fullmatch(r"/repos/([^/]+)/([^/]+)/actions/jobs/(\d+)/logs", path)
        if not m:
            raise GitHubError(404, "Not Found")
        r = self._repo(m.group(1), m.group(2))
        run = next((x for x in r.runs if int(x["id"]) * 10 == int(m.group(3))), None)
        return (run or {}).get("log", "")

    # --- interface ------------------------------------------------------------------------------------
    def get(self, path: str, **kw: Any) -> Any:
        return self.request("GET", path, **kw)

    def post(self, path: str, json: Any = None, **kw: Any) -> Any:
        return self.request("POST", path, json=json, **kw)

    def put(self, path: str, json: Any = None, **kw: Any) -> Any:
        return self.request("PUT", path, json=json, **kw)

    def patch(self, path: str, json: Any = None, **kw: Any) -> Any:
        return self.request("PATCH", path, json=json, **kw)

    def delete(self, path: str, **kw: Any) -> Any:
        return self.request("DELETE", path, **kw)

    def request(self, method: str, path: str, *, json: Any = None, params: dict | None = None,
                ok: Any = None, api_version: str | None = None) -> Any:
        with self._lock:
            self.calls.append((method, path))
            for (m, pat), (status, msg) in self.fail.items():
                if m == method and re.search(pat, path):
                    raise GitHubError(status, msg)
            for m, pat, fn in _ROUTES:
                if m != method:
                    continue
                mt = re.fullmatch(pat, path)
                if mt:
                    return fn(self, *mt.groups(), body=json or {}, params=params or {})
            raise GitHubError(404, f"rota não simulada: {method} {path}")

    # --- helpers --------------------------------------------------------------------------------------
    def _repo(self, owner: str, name: str) -> FakeRepo:
        r = self.repos.get(f"{owner}/{name}".lower())
        if r is None:
            raise GitHubError(404, "Not Found")
        return r

    def _plan_free(self, r: FakeRepo) -> bool:
        plan = (r.owner.get("plan") or {}).get("name")
        return r.private and plan == "free"

    def on_merge(self, r: FakeRepo, pr: dict[str, Any], merge_sha: str) -> None:
        if not self.auto_ci:
            return
        base = pr["base"]["ref"]
        if base.startswith("release/"):
            self._run(r, "deploy-staging.yml", base, merge_sha)
        elif base == "main":
            ok = self._run(r, "deploy-prod.yml", "main", merge_sha)
            m = re.search(r"release/v(\d+)", pr["head"]["ref"])
            if ok and m:
                r.refs[f"tags/v{m.group(1)}"] = merge_sha

    def _run(self, r: FakeRepo, workflow: str, branch: str, sha: str) -> bool:
        conclusion = self.run_conclusion.get(workflow, "success")
        env = "staging" if workflow == "deploy-staging.yml" else "prod" if workflow == "deploy-prod.yml" else None
        if env and conclusion == "success" and env in self.env_urls:
            r.deployments.append({"id": next(_ids), "environment": env, "sha": sha,
                                  "statuses": [{"state": "success", "environment_url": self.env_urls[env]}]})
        rid = next(_ids)
        r.runs.append({"id": rid, "workflow": workflow, "head_branch": branch, "head_sha": sha, "status": "completed",
                       "conclusion": conclusion, "event": "push",
                       "annotations": self.run_annotations.get(workflow, []) if conclusion != "success" else [],
                       "log": self.run_logs.get(workflow, "") if conclusion != "success" else "",
                       "html_url": f"https://github.com/{r.full_name}/actions/runs/{rid}"})
        return conclusion == "success"

    # utilidades para o modo simulado/testes (o "time de TI" no GitHub)
    def review(self, full_name: str, number: int, state: str, body: str = "", user: str = "ti-revisor") -> None:
        r = self.repo(full_name)
        r.reviews.setdefault(number, []).append({"id": next(_ids), "state": state, "body": body,
                                                 "user": {"login": user}, "submitted_at": f"2026-12-03T00:00:{next(_ids) % 60:02d}Z"})

    def merge(self, full_name: str, number: int) -> dict[str, Any]:
        r = self.repo(full_name)
        return _merge_pr(self, r.owner["login"], r.name, str(number), body={}, params={}, enforce=False)

    def close(self, full_name: str, number: int) -> None:
        pr = next(p for p in self.repo(full_name).pulls if p["number"] == number)
        pr["state"] = "closed"


def minimal_template() -> dict[str, bytes]:
    manifest = {"schemaVersion": 1, "project": {"name": "Meu App", "slug": "vibe-app", "area": "geral"},
                "apps": {"dev": "vibe-app-dev", "staging": "vibe-app-stg", "prod": "vibe-app"},
                "style": {"theme": "databricks", "primaryColor": "#FF3621"},
                "agent": {"writable": ["client/src/**", "server/**", "config/queries/**", "shared/appkit-types/**",
                                       "tests/**", "README.md"],
                          "protected": [".github/**", "CODEOWNERS", "terraform/**", "databricks.yml", "app.yaml",
                                        "vibe.project.json", "AGENTS.md", "CLAUDE.md", "skills/**",
                                        "config/data-sources.json"]}}
    return {
        "vibe.project.json": json.dumps(manifest, ensure_ascii=False, indent=2).encode() + b"\n",
        "README.md": b"# Meu App\n",
        "AGENTS.md": b"# Instrucoes do agente\n\n(simulado)\n",
        "CODEOWNERS": b"/.github/ @OWNER/TECH-TEAM\n/CODEOWNERS @OWNER/TECH-TEAM\n",
        "app.yaml": b"command: ['npm', 'run', 'start']\n",
        "databricks.yml": b"bundle:\n  name: vibe-app\n\nvariables:\n  app_slug:\n    default: vibe-app\n"
                          b"  warehouse_id:\n    default: ''\n",
        "package.json": b'{\n  "name": "vibe-app",\n  "version": "1.0.0"\n}\n',
        "client/index.html": b'<!doctype html>\n<html lang="pt-BR">\n<head><title>Meu App</title></head>\n</html>\n',
        "client/src/App.tsx": b"export const NOME_DO_APP = 'Meu App';\nexport default function App() { return <h1>Ola!</h1>; }\n",
        "config/data-sources.json": b'{\n  "schemaVersion": 1,\n  "warehouseId": "",\n  "tables": []\n}\n',
    }


# --- rotas --------------------------------------------------------------------------------------------
R = r"([^/]+)"


def _user(gh: FakeGitHub, login: str, **_: Any) -> Any:
    u = gh.users.get(login.lower())
    if u is None:
        raise GitHubError(404, "Not Found")
    return {k: v for k, v in u.items() if k != "plan"}


def _me(gh: FakeGitHub, **_: Any) -> Any:
    return gh.users[gh.login.lower()]


def _org(gh: FakeGitHub, login: str, **_: Any) -> Any:
    u = gh.users.get(login.lower())
    if u is None or u["type"] != "Organization":
        raise GitHubError(404, "Not Found")
    return u


def _get_repo(gh: FakeGitHub, o: str, n: str, **_: Any) -> Any:
    return gh._repo(o, n).json()


def _generate(gh: FakeGitHub, to: str, tn: str, body: dict, **_: Any) -> Any:
    tpl = gh._repo(to, tn)
    owner = gh.users.get(body["owner"].lower()) or gh.add_user(body["owner"])
    key = f"{body['owner']}/{body['name']}".lower()
    if key in gh.repos:
        raise GitHubError(422, "Name already exists on this account")
    r = FakeRepo(owner, body["name"], private=bool(body.get("private")), template=tpl.full_name)
    files = tpl.files_at(tpl.refs["heads/main"])
    r.refs["heads/main"] = r.commit(r.write_tree(files), [], "Initial commit")
    gh.repos[key] = r
    return r.json()


def _patch_repo(gh: FakeGitHub, o: str, n: str, body: dict, **_: Any) -> Any:
    r = gh._repo(o, n)
    if "security_and_analysis" in body:
        r.security.update(body["security_and_analysis"])
    if "visibility" in body:
        r.visibility = body["visibility"]
        r.private = body["visibility"] != "public"
    return r.json()


def _vuln(gh: FakeGitHub, o: str, n: str, **_: Any) -> Any:
    gh._repo(o, n).vulnerability_alerts = True


def _vuln_get(gh: FakeGitHub, o: str, n: str, **_: Any) -> Any:
    if not gh._repo(o, n).vulnerability_alerts:
        raise GitHubError(404, "Vulnerability alerts are disabled")


def _fixes_get(gh: FakeGitHub, o: str, n: str, **_: Any) -> Any:
    return {"enabled": gh._repo(o, n).security_fixes, "paused": False}


def _fixes_delete(gh: FakeGitHub, o: str, n: str, **_: Any) -> Any:
    gh._repo(o, n).security_fixes = False


def _fork_approval(gh: FakeGitHub, o: str, n: str, body: dict, **_: Any) -> Any:
    gh._repo(o, n).fork_approval = body.get("approval_policy")


def _get_ref(gh: FakeGitHub, o: str, n: str, ref: str, **_: Any) -> Any:
    r = gh._repo(o, n)
    if ref not in r.refs:
        raise GitHubError(404, "Not Found")
    return {"ref": f"refs/{ref}", "object": {"sha": r.refs[ref], "type": "commit"}}


def _create_ref(gh: FakeGitHub, o: str, n: str, body: dict, **_: Any) -> Any:
    r = gh._repo(o, n)
    ref = body["ref"].removeprefix("refs/")
    if ref in r.refs:
        raise GitHubError(422, "Reference already exists")
    if body["sha"] not in r.commits:
        raise GitHubError(422, "Object does not exist")
    r.refs[ref] = body["sha"]
    if gh.auto_ci:
        r.checks.setdefault(body["sha"], _green())
    return {"ref": body["ref"], "object": {"sha": body["sha"]}}


def _update_ref(gh: FakeGitHub, o: str, n: str, ref: str, body: dict, **_: Any) -> Any:
    r = gh._repo(o, n)
    if ref not in r.refs:
        raise GitHubError(422, "Reference does not exist")
    new = body["sha"]
    if not body.get("force") and not _is_ancestor(r, r.refs[ref], new):
        raise GitHubError(422, "Update is not a fast forward")
    if ref == "heads/main" and any(rs["name"] == "vibe-studio-main" for rs in r.rulesets):
        raise GitHubError(422, "Repository rule violations found: changes must be made through a pull request")
    r.refs[ref] = new
    if gh.auto_ci:
        r.checks.setdefault(new, _green())
    return {"ref": f"refs/{ref}", "object": {"sha": new}}


def _is_ancestor(r: FakeRepo, old: str, new: str) -> bool:
    seen, stack = set(), [new]
    while stack:
        c = stack.pop()
        if c == old:
            return True
        if c in seen or c not in r.commits:
            continue
        seen.add(c)
        stack.extend(r.commits[c]["parents"])
    return False


def _green() -> list[dict[str, Any]]:
    return [{"name": c, "status": "completed", "conclusion": "success"} for c in ("ci", "protected-paths",
                                                                                 "promotion-source")]


def _get_commit(gh: FakeGitHub, o: str, n: str, sha: str, **_: Any) -> Any:
    r = gh._repo(o, n)
    c = r.commits.get(sha)
    if c is None:
        raise GitHubError(404, "Not Found")
    return {"sha": sha, "tree": {"sha": c["tree"]}, "parents": [{"sha": p} for p in c["parents"]],
            "message": c["message"]}


def _create_commit(gh: FakeGitHub, o: str, n: str, body: dict, **_: Any) -> Any:
    r = gh._repo(o, n)
    if body["tree"] not in r.trees:
        raise GitHubError(422, "Tree does not exist")
    sha = r.commit(body["tree"], list(body.get("parents") or []), body["message"])
    return {"sha": sha, "tree": {"sha": body["tree"]}}


def _list_commits(gh: FakeGitHub, o: str, n: str, params: dict, **_: Any) -> Any:
    r = gh._repo(o, n)
    sha = r.refs.get(f"heads/{params.get('sha', 'main')}") or params.get("sha")
    out = []
    while sha and len(out) < int(params.get("per_page", 30)):
        c = r.commits[sha]
        out.append({"sha": sha, "commit": {"message": c["message"]}})
        sha = c["parents"][0] if c["parents"] else None
    return out


def _get_tree(gh: FakeGitHub, o: str, n: str, sha: str, **_: Any) -> Any:
    r = gh._repo(o, n)
    if sha not in r.trees:
        raise GitHubError(404, "Not Found")
    return {"sha": sha, "tree": r.trees[sha], "truncated": False}


def _create_tree(gh: FakeGitHub, o: str, n: str, body: dict, **_: Any) -> Any:
    r = gh._repo(o, n)
    if body.get("base_tree"):
        raise GitHubError(422, "fake: base_tree não suportado")
    entries = []
    for e in body["tree"]:
        if e.get("sha") not in r.blobs:
            raise GitHubError(422, f"blob inexistente para {e['path']}")
        entries.append({"path": e["path"], "mode": e["mode"], "type": "blob", "sha": e["sha"],
                        "size": len(r.blobs[e["sha"]])})
    entries.sort(key=lambda e: e["path"])
    tsha = _sha(entries)
    r.trees[tsha] = entries
    return {"sha": tsha}


def _get_blob(gh: FakeGitHub, o: str, n: str, sha: str, **_: Any) -> Any:
    r = gh._repo(o, n)
    if sha not in r.blobs:
        raise GitHubError(404, "Not Found")
    return {"sha": sha, "encoding": "base64", "content": base64.b64encode(r.blobs[sha]).decode(),
            "size": len(r.blobs[sha])}


def _create_blob(gh: FakeGitHub, o: str, n: str, body: dict, **_: Any) -> Any:
    r = gh._repo(o, n)
    data = base64.b64decode(body["content"]) if body.get("encoding") == "base64" else body["content"].encode()
    sha = git_blob_sha(data)
    r.blobs[sha] = data
    return {"sha": sha}


def _list_rulesets(gh: FakeGitHub, o: str, n: str, **_: Any) -> Any:
    return [{"id": rs["id"], "name": rs["name"]} for rs in gh._repo(o, n).rulesets]


def _create_ruleset(gh: FakeGitHub, o: str, n: str, body: dict, **_: Any) -> Any:
    r = gh._repo(o, n)
    if gh._plan_free(r):
        raise GitHubError(403, "Upgrade to GitHub Pro or make this repository public to enable this feature.")
    rs = {**body, "id": next(_ids)}
    r.rulesets.append(rs)
    return rs


def _get_ruleset(gh: FakeGitHub, o: str, n: str, rid: str, **_: Any) -> Any:
    for rs in gh._repo(o, n).rulesets:
        if str(rs["id"]) == rid:
            return rs
    raise GitHubError(404, "Not Found")


def _get_env(gh: FakeGitHub, o: str, n: str, env: str, **_: Any) -> Any:
    e = gh._repo(o, n).environments.get(env)
    if e is None:
        raise GitHubError(404, "Not Found")
    return {"name": env, "can_admins_bypass": e.get("can_admins_bypass", True)}


def _update_ruleset(gh: FakeGitHub, o: str, n: str, rid: str, body: dict, **_: Any) -> Any:
    r = gh._repo(o, n)
    for i, rs in enumerate(r.rulesets):
        if str(rs["id"]) == rid:
            r.rulesets[i] = {**body, "id": rs["id"]}
            return r.rulesets[i]
    raise GitHubError(404, "Not Found")


def _put_env(gh: FakeGitHub, o: str, n: str, env: str, body: dict, **_: Any) -> Any:
    r = gh._repo(o, n)
    if gh._plan_free(r) and body.get("deployment_branch_policy"):
        raise GitHubError(403, "Upgrade to GitHub Pro or make this repository public to enable this feature.")
    e = r.environments.setdefault(env, {"variables": {}, "policies": []})
    e["deployment_branch_policy"] = body.get("deployment_branch_policy")
    e["can_admins_bypass"] = body.get("can_admins_bypass", True)  # padrão da API do GitHub
    return {"name": env}


def _list_policies(gh: FakeGitHub, o: str, n: str, env: str, **_: Any) -> Any:
    e = gh._repo(o, n).environments.get(env)
    if e is None:
        raise GitHubError(404, "Not Found")
    return {"branch_policies": [{"name": p} for p in e["policies"]]}


def _add_policy(gh: FakeGitHub, o: str, n: str, env: str, body: dict, **_: Any) -> Any:
    e = gh._repo(o, n).environments[env]
    if body["name"] in e["policies"]:
        raise GitHubError(303, "already exists")
    e["policies"].append(body["name"])
    return {"name": body["name"]}


def _env_var_create(gh: FakeGitHub, o: str, n: str, env: str, body: dict, **_: Any) -> Any:
    e = gh._repo(o, n).environments[env]
    if body["name"] in e["variables"]:
        raise GitHubError(409, "Already exists")
    e["variables"][body["name"]] = body["value"]


def _env_var_update(gh: FakeGitHub, o: str, n: str, env: str, name: str, body: dict, **_: Any) -> Any:
    gh._repo(o, n).environments[env]["variables"][name] = body["value"]


def _env_var_get(gh: FakeGitHub, o: str, n: str, env: str, name: str, **_: Any) -> Any:
    e = gh._repo(o, n).environments.get(env) or {}
    if name not in e.get("variables", {}):
        raise GitHubError(404, "Not Found")
    return {"name": name, "value": e["variables"][name]}


def _repo_var_create(gh: FakeGitHub, o: str, n: str, body: dict, **_: Any) -> Any:
    r = gh._repo(o, n)
    if body["name"] in r.variables:
        raise GitHubError(409, "Already exists")
    r.variables[body["name"]] = body["value"]


def _repo_var_update(gh: FakeGitHub, o: str, n: str, name: str, body: dict, **_: Any) -> Any:
    gh._repo(o, n).variables[name] = body["value"]


def _collab(gh: FakeGitHub, o: str, n: str, user: str, body: dict, **_: Any) -> Any:
    gh._repo(o, n).collaborators[user] = body.get("permission", "push")


def _team_repo(gh: FakeGitHub, org: str, team: str, o: str, n: str, body: dict, **_: Any) -> Any:
    gh._repo(o, n).teams[f"{org}/{team}"] = body.get("permission", "push")


def _codeowners_errors(gh: FakeGitHub, o: str, n: str, params: dict, **_: Any) -> Any:
    r = gh._repo(o, n)
    files = r.files_at(r.refs["heads/main"])
    errors = []
    for i, line in enumerate(files.get("CODEOWNERS", b"").decode().splitlines(), 1):
        if "@OWNER/" in line:
            errors.append({"line": i, "kind": "Unknown owner", "source": line})
    return {"errors": errors}


def _list_actions_policies(gh: FakeGitHub, o: str, n: str, **_: Any) -> Any:
    return gh._repo(o, n).actions_policies


def _create_actions_policy(gh: FakeGitHub, o: str, n: str, body: dict, **_: Any) -> Any:
    r = gh._repo(o, n)
    if any(p["name"] == body["name"] for p in r.actions_policies):
        raise GitHubError(422, "Name must be unique")
    pol = {**body, "id": next(_ids)}
    r.actions_policies.append(pol)
    return pol


def _update_actions_policy(gh: FakeGitHub, o: str, n: str, pid: str, body: dict, **_: Any) -> Any:
    r = gh._repo(o, n)
    for i, p in enumerate(r.actions_policies):
        if str(p["id"]) == pid:
            r.actions_policies[i] = {**body, "id": p["id"]}
            return r.actions_policies[i]
    raise GitHubError(404, "Not Found")


def _create_status(gh: FakeGitHub, o: str, n: str, sha: str, body: dict, **_: Any) -> Any:
    r = gh._repo(o, n)
    r.checks.setdefault(sha, []).append({"name": body["context"], "status": "completed",
                                         "conclusion": body["state"], "app": {"id": gh.app_id}})
    return {"id": next(_ids)}


def _get_topics(gh: FakeGitHub, o: str, n: str, **_: Any) -> Any:
    return {"names": gh._repo(o, n).topics}


def _put_topics(gh: FakeGitHub, o: str, n: str, body: dict, **_: Any) -> Any:
    gh._repo(o, n).topics = list(body.get("names") or [])
    return {"names": gh._repo(o, n).topics}


def _deployments(gh: FakeGitHub, o: str, n: str, params: dict, **_: Any) -> Any:
    return [{"id": d["id"]} for d in reversed(gh._repo(o, n).deployments)
            if d["environment"] == params.get("environment") and (not params.get("sha") or d["sha"] == params["sha"])]


def _deployment_statuses(gh: FakeGitHub, o: str, n: str, did: str, **_: Any) -> Any:
    d = next((x for x in gh._repo(o, n).deployments if str(x["id"]) == did), None)
    if d is None:
        raise GitHubError(404, "Not Found")
    return d["statuses"]


def _list_pulls(gh: FakeGitHub, o: str, n: str, params: dict, **_: Any) -> Any:
    r = gh._repo(o, n)
    head = params.get("head", "").split(":")[-1]
    out = [p for p in r.pulls if (not head or p["head"]["ref"] == head)
           and (not params.get("base") or p["base"]["ref"] == params["base"])
           and (params.get("state", "open") == "all" or p["state"] == params.get("state", "open"))]
    return out


def _create_pull(gh: FakeGitHub, o: str, n: str, body: dict, **_: Any) -> Any:
    r = gh._repo(o, n)
    for ref in (body["head"], body["base"]):
        if f"heads/{ref}" not in r.refs:
            raise GitHubError(422, f"branch {ref} não existe")
    if any(p["state"] == "open" and p["head"]["ref"] == body["head"] and p["base"]["ref"] == body["base"]
           for p in r.pulls):
        raise GitHubError(422, "A pull request already exists")
    num = len(r.pulls) + 1
    pr = {"number": num, "html_url": f"https://github.com/{r.full_name}/pull/{num}", "title": body["title"],
          "body": body.get("body", ""), "state": "open", "merged": False, "merge_commit_sha": None,
          "head": {"ref": body["head"], "sha": r.refs[f"heads/{body['head']}"]},
          "base": {"ref": body["base"]}, "user": {"login": gh.login}, "updated_at": "2026-12-03T00:00:00Z"}
    r.pulls.append(pr)
    return pr


def _get_pull(gh: FakeGitHub, o: str, n: str, num: str, **_: Any) -> Any:
    r = gh._repo(o, n)
    for p in r.pulls:
        if p["number"] == int(num):
            p["head"]["sha"] = r.refs.get(f"heads/{p['head']['ref']}", p["head"]["sha"])
            return p
    raise GitHubError(404, "Not Found")


def _patch_pull(gh: FakeGitHub, o: str, n: str, num: str, body: dict, **_: Any) -> Any:
    p = _get_pull(gh, o, n, num)
    p.update({k: v for k, v in body.items() if k in ("title", "body", "state")})
    return p


def _reviews(gh: FakeGitHub, o: str, n: str, num: str, **_: Any) -> Any:
    return gh._repo(o, n).reviews.get(int(num), [])


def _merge_pr(gh: FakeGitHub, o: str, n: str, num: str, body: dict, params: dict, enforce: bool = True,
              **_: Any) -> Any:
    r = gh._repo(o, n)
    pr = _get_pull(gh, o, n, num)
    if pr["state"] != "open":
        raise GitHubError(405, "Pull Request is not mergeable")
    base = pr["base"]["ref"]
    if enforce:
        for rs in r.rulesets:
            inc = rs.get("conditions", {}).get("ref_name", {}).get("include", [])
            applies = (base == "main" and "~DEFAULT_BRANCH" in inc) or (
                base.startswith("release/") and "refs/heads/release/**" in inc)
            if not applies:
                continue
            bypass = bool(rs.get("bypass_actors"))
            for rule in rs.get("rules", []):
                if rule["type"] == "pull_request" and not bypass:
                    need = rule["parameters"].get("required_approving_review_count", 0)
                    approved = {x["user"]["login"] for x in r.reviews.get(pr["number"], []) if x["state"] == "APPROVED"}
                    if len(approved) < need:
                        raise GitHubError(405, "At least 1 approving review is required by reviewers with write access.")
                if rule["type"] == "required_status_checks" and not bypass:
                    checks = r.checks.get(pr["head"]["sha"], [])
                    if not any(c["name"] == "ci" and c["conclusion"] == "success" for c in checks):
                        raise GitHubError(405, "Required status check \"ci\" is expected.")
    head_sha = r.refs[f"heads/{pr['head']['ref']}"]
    base_sha = r.refs[f"heads/{base}"]
    merge_sha = r.commit(r.commits[head_sha]["tree"], [base_sha, head_sha], f"Merge pull request #{pr['number']}")
    r.refs[f"heads/{base}"] = merge_sha
    if gh.auto_ci:
        r.checks.setdefault(merge_sha, _green())
    pr.update({"state": "closed", "merged": True, "merge_commit_sha": merge_sha})
    gh.on_merge(r, pr, merge_sha)
    return {"merged": True, "sha": merge_sha}


def _comment(gh: FakeGitHub, o: str, n: str, num: str, body: dict, **_: Any) -> Any:
    gh._repo(o, n).comments.setdefault(int(num), []).append(body["body"])
    return {"id": next(_ids)}


def _check_runs(gh: FakeGitHub, o: str, n: str, sha: str, **_: Any) -> Any:
    runs = gh._repo(o, n).checks.get(sha, [])
    return {"total_count": len(runs), "check_runs": runs}


def _workflow_runs(gh: FakeGitHub, o: str, n: str, wf: str, params: dict, **_: Any) -> Any:
    r = gh._repo(o, n)
    runs = [x for x in r.runs if x["workflow"] == wf and (not params.get("head_sha") or x["head_sha"] == params["head_sha"])
            and (not params.get("branch") or x["head_branch"] == params["branch"])]
    return {"total_count": len(runs), "workflow_runs": list(reversed(runs))}


def _run_jobs(gh: FakeGitHub, o: str, n: str, rid: str, **_: Any) -> Any:
    r = gh._repo(o, n)
    run = next((x for x in r.runs if str(x["id"]) == rid), None)
    if run is None:
        raise GitHubError(404, "Not Found")
    return {"jobs": [{"id": int(rid) * 10, "conclusion": run["conclusion"]}]}


def _annotations(gh: FakeGitHub, o: str, n: str, cid: str, **_: Any) -> Any:
    r = gh._repo(o, n)
    run = next((x for x in r.runs if int(x["id"]) * 10 == int(cid)), None)
    return list((run or {}).get("annotations") or [])


def _rerun(gh: FakeGitHub, o: str, n: str, rid: str, **_: Any) -> Any:
    r = gh._repo(o, n)
    for x in r.runs:
        if str(x["id"]) == rid:
            gh._run(r, x["workflow"], x["head_branch"], x["head_sha"])
            if x["workflow"] == "deploy-prod.yml" and gh.run_conclusion.get("deploy-prod.yml", "success") == "success":
                m = [p for p in r.pulls if p.get("merge_commit_sha") == x["head_sha"]]
                mm = re.search(r"release/v(\d+)", m[0]["head"]["ref"]) if m else None
                if mm:
                    r.refs[f"tags/v{mm.group(1)}"] = x["head_sha"]
            return None
    raise GitHubError(404, "Not Found")


_ROUTES = [
    ("GET", r"/user", _me),
    ("GET", rf"/users/{R}", _user),
    ("GET", rf"/orgs/{R}", _org),
    ("GET", rf"/repos/{R}/{R}", _get_repo),
    ("PATCH", rf"/repos/{R}/{R}", _patch_repo),
    ("POST", rf"/repos/{R}/{R}/generate", _generate),
    ("PUT", rf"/repos/{R}/{R}/vulnerability-alerts", _vuln),
    ("GET", rf"/repos/{R}/{R}/vulnerability-alerts", _vuln_get),
    ("GET", rf"/repos/{R}/{R}/automated-security-fixes", _fixes_get),
    ("DELETE", rf"/repos/{R}/{R}/automated-security-fixes", _fixes_delete),
    ("PUT", rf"/repos/{R}/{R}/actions/permissions/fork-pr-contributor-approval", _fork_approval),
    ("GET", rf"/repos/{R}/{R}/git/ref/(.+)", _get_ref),
    ("POST", rf"/repos/{R}/{R}/git/refs", _create_ref),
    ("PATCH", rf"/repos/{R}/{R}/git/refs/(.+)", _update_ref),
    ("GET", rf"/repos/{R}/{R}/git/commits/{R}", _get_commit),
    ("POST", rf"/repos/{R}/{R}/git/commits", _create_commit),
    ("GET", rf"/repos/{R}/{R}/commits", _list_commits),
    ("GET", rf"/repos/{R}/{R}/git/trees/{R}", _get_tree),
    ("POST", rf"/repos/{R}/{R}/git/trees", _create_tree),
    ("GET", rf"/repos/{R}/{R}/git/blobs/{R}", _get_blob),
    ("POST", rf"/repos/{R}/{R}/git/blobs", _create_blob),
    ("GET", rf"/repos/{R}/{R}/rulesets", _list_rulesets),
    ("POST", rf"/repos/{R}/{R}/rulesets", _create_ruleset),
    ("PUT", rf"/repos/{R}/{R}/rulesets/{R}", _update_ruleset),
    ("GET", rf"/repos/{R}/{R}/rulesets/{R}", _get_ruleset),
    ("GET", rf"/repos/{R}/{R}/environments/{R}", _get_env),
    ("PUT", rf"/repos/{R}/{R}/environments/{R}", _put_env),
    ("GET", rf"/repos/{R}/{R}/environments/{R}/deployment-branch-policies", _list_policies),
    ("POST", rf"/repos/{R}/{R}/environments/{R}/deployment-branch-policies", _add_policy),
    ("POST", rf"/repos/{R}/{R}/environments/{R}/variables", _env_var_create),
    ("PATCH", rf"/repos/{R}/{R}/environments/{R}/variables/{R}", _env_var_update),
    ("GET", rf"/repos/{R}/{R}/environments/{R}/variables/{R}", _env_var_get),
    ("POST", rf"/repos/{R}/{R}/actions/variables", _repo_var_create),
    ("PATCH", rf"/repos/{R}/{R}/actions/variables/{R}", _repo_var_update),
    ("PUT", rf"/repos/{R}/{R}/collaborators/{R}", _collab),
    ("PUT", rf"/orgs/{R}/teams/{R}/repos/{R}/{R}", _team_repo),
    ("GET", rf"/repos/{R}/{R}/codeowners/errors", _codeowners_errors),
    ("GET", rf"/repos/{R}/{R}/actions/policies", _list_actions_policies),
    ("POST", rf"/repos/{R}/{R}/actions/policies", _create_actions_policy),
    ("PUT", rf"/repos/{R}/{R}/actions/policies/{R}", _update_actions_policy),
    ("POST", rf"/repos/{R}/{R}/statuses/{R}", _create_status),
    ("GET", rf"/repos/{R}/{R}/topics", _get_topics),
    ("PUT", rf"/repos/{R}/{R}/topics", _put_topics),
    ("GET", rf"/repos/{R}/{R}/deployments", _deployments),
    ("GET", rf"/repos/{R}/{R}/deployments/(\d+)/statuses", _deployment_statuses),
    ("GET", rf"/repos/{R}/{R}/pulls", _list_pulls),
    ("POST", rf"/repos/{R}/{R}/pulls", _create_pull),
    ("GET", rf"/repos/{R}/{R}/pulls/(\d+)", _get_pull),
    ("PATCH", rf"/repos/{R}/{R}/pulls/(\d+)", _patch_pull),
    ("GET", rf"/repos/{R}/{R}/pulls/(\d+)/reviews", _reviews),
    ("PUT", rf"/repos/{R}/{R}/pulls/(\d+)/merge", _merge_pr),
    ("POST", rf"/repos/{R}/{R}/issues/(\d+)/comments", _comment),
    ("GET", rf"/repos/{R}/{R}/commits/{R}/check-runs", _check_runs),
    ("GET", rf"/repos/{R}/{R}/actions/workflows/{R}/runs", _workflow_runs),
    ("POST", rf"/repos/{R}/{R}/actions/runs/(\d+)/rerun-failed-jobs", _rerun),
    ("GET", rf"/repos/{R}/{R}/actions/runs/(\d+)/jobs", _run_jobs),
    ("GET", rf"/repos/{R}/{R}/check-runs/(\d+)/annotations", _annotations),
]
