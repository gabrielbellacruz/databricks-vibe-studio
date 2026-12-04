"""Git Data API: ler a árvore de uma ref e gravar um commit com a árvore completa (sem git local)."""

from __future__ import annotations

import base64
import hashlib
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from vibe_studio.github.client import GitHubError


def blob_sha(content: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(content) + content).hexdigest()


def ref_sha(gh: Any, repo: str, branch: str) -> str | None:
    try:
        return gh.get(f"/repos/{repo}/git/ref/heads/{branch}")["object"]["sha"]
    except GitHubError as e:
        if e.status == 404:
            return None
        raise


def tag_exists(gh: Any, repo: str, tag: str) -> bool:
    try:
        gh.get(f"/repos/{repo}/git/ref/tags/{tag}")
        return True
    except GitHubError as e:
        if e.status == 404:
            return False
        raise


def commit_info(gh: Any, repo: str, sha: str) -> dict[str, Any]:
    return gh.get(f"/repos/{repo}/git/commits/{sha}")


def tree_entries(gh: Any, repo: str, commit_sha: str) -> dict[str, dict[str, Any]]:
    tree = commit_info(gh, repo, commit_sha)["tree"]["sha"]
    t = gh.get(f"/repos/{repo}/git/trees/{tree}", params={"recursive": "1"})
    if t.get("truncated"):
        raise GitHubError(422, "repositório grande demais para importar")
    return {e["path"]: e for e in t["tree"] if e.get("type") == "blob"}


def read_files(gh: Any, repo: str, commit_sha: str, known: dict[str, bytes] | None = None) -> dict[str, bytes]:
    """path → conteúdo da árvore do commit. Ignora symlinks e submódulos. `known` evita baixar blobs iguais."""
    entries = {p: e for p, e in tree_entries(gh, repo, commit_sha).items() if e.get("mode") != "120000"}
    by_sha = {blob_sha(b): b for b in (known or {}).values()}
    out: dict[str, bytes] = {}
    missing = []
    for p, e in entries.items():
        if e["sha"] in by_sha:
            out[p] = by_sha[e["sha"]]
        else:
            missing.append((p, e["sha"]))

    def fetch(item: tuple[str, str]) -> tuple[str, bytes]:
        p, sha = item
        b = gh.get(f"/repos/{repo}/git/blobs/{sha}")
        return p, base64.b64decode(b["content"]) if b.get("encoding") == "base64" else b["content"].encode()

    with ThreadPoolExecutor(max_workers=6) as pool:
        for p, data in pool.map(fetch, missing):
            out[p] = data
    return out


def write_commit(gh: Any, repo: str, files: dict[str, bytes], parent: str | None, message: str,
                 parent_entries: dict[str, dict[str, Any]] | None = None) -> tuple[str, bool]:
    """Cria blobs (só os novos), a árvore completa e o commit. Retorna (sha, mudou?).

    Se a árvore for idêntica à do pai, não cria commit e devolve o próprio pai.
    """
    if parent and parent_entries is None:
        parent_entries = tree_entries(gh, repo, parent)
    existing = {e["sha"] for e in (parent_entries or {}).values()}
    entries = []
    uploads = []
    for p, data in sorted(files.items()):
        sha = blob_sha(data)
        mode = (parent_entries or {}).get(p, {}).get("mode", "100644")
        if mode not in ("100644", "100755"):
            mode = "100644"
        entries.append({"path": p, "mode": mode, "type": "blob", "sha": sha})
        if sha not in existing:
            uploads.append(data)
    if parent and parent_entries is not None:
        same = {p: e["sha"] for p, e in parent_entries.items() if e.get("mode") != "120000"}
        if same == {e["path"]: e["sha"] for e in entries}:
            return parent, False

    def up(data: bytes) -> None:
        gh.post(f"/repos/{repo}/git/blobs", {"content": base64.b64encode(data).decode(), "encoding": "base64"})

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(up, {blob_sha(d): d for d in uploads}.values()))
    tree = gh.post(f"/repos/{repo}/git/trees", {"tree": entries})["sha"]
    commit = gh.post(f"/repos/{repo}/git/commits",
                     {"message": message, "tree": tree, "parents": [parent] if parent else []})
    return commit["sha"], True


def create_branch(gh: Any, repo: str, branch: str, sha: str) -> None:
    try:
        gh.post(f"/repos/{repo}/git/refs", {"ref": f"refs/heads/{branch}", "sha": sha})
    except GitHubError as e:
        if e.status != 422 or "exists" not in e.message.lower():
            raise


def update_branch(gh: Any, repo: str, branch: str, sha: str) -> None:
    gh.patch(f"/repos/{repo}/git/refs/heads/{branch}", {"sha": sha, "force": False})
