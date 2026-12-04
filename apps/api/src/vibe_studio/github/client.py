"""Cliente da GitHub REST API (httpx). Autenticação por GitHub App (recomendado) ou token (PAT/testes).

Somente as chamadas usadas pela plataforma. Erros viram `GitHubError(status, message)`. Testes e o modo
simulado substituem o cliente com `set_github_client()` (ver `github/fake.py`).
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any

import httpx

from vibe_studio.redaction import redact_text
from vibe_studio.settings import Settings, get_settings

log = logging.getLogger(__name__)
API = "https://api.github.com"


class GitHubError(Exception):
    def __init__(self, status: int, message: str, body: Any = None):
        super().__init__(f"GitHub {status}: {message}")
        self.status, self.message, self.body = status, message, body


def business_detail(e: GitHubError) -> str:
    """Texto de negócio para um erro do GitHub (a mensagem técnica fica só no log)."""
    if e.status == 404:
        return ("O repositório não foi encontrado no GitHub. Ele pode ter sido removido ou a plataforma pode ter "
                "perdido o acesso. Fale com a equipe de tecnologia.")
    if e.status in (401, 403):
        return "A plataforma não tem permissão para fazer isso no GitHub. Fale com a equipe de tecnologia."
    if e.status in (409, 422):
        return "O GitHub recusou a alteração (o repositório pode ter regras ou mudanças que impedem). Tente de novo."
    if e.status in (405,):
        return "O GitHub ainda não permite concluir esta etapa (verificações pendentes ou regras de proteção)."
    return "O GitHub está instável no momento. Tente novamente em instantes."


class _AppToken:
    """Token de instalação do GitHub App (1 h), renovado 5 min antes de expirar."""

    def __init__(self, app_id: str, private_key: str, installation_id: str):
        self.app_id, self.key, self.installation_id = app_id, private_key, installation_id
        self._token: str | None = None
        self._exp = 0.0
        self._lock = threading.Lock()

    def get(self) -> str:
        with self._lock:
            if self._token is None or time.time() > self._exp - 300:
                import jwt

                now = int(time.time())
                assertion = jwt.encode({"iat": now - 60, "exp": now + 540, "iss": self.app_id}, self.key,
                                       algorithm="RS256")
                r = httpx.post(f"{API}/app/installations/{self.installation_id}/access_tokens",
                               headers={"Authorization": f"Bearer {assertion}",
                                        "Accept": "application/vnd.github+json"}, timeout=20)
                if r.status_code >= 400:
                    raise GitHubError(r.status_code, "não foi possível autenticar o GitHub App")
                self._token = r.json()["token"]
                self._exp = time.time() + 3600
            return self._token


class GitHubClient:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.is_app = settings.github_auth == "app"
        if self.is_app:
            if not settings.github_configured:
                raise GitHubError(500, "GitHub App não configurado")
            self._app = _AppToken(settings.github_app_id, settings.github_app_private_key.get_secret_value(),
                                  settings.github_installation_id)
        elif settings.github_token is None:
            raise GitHubError(500, "VS_GITHUB_TOKEN não configurado")
        self._http = httpx.Client(base_url=API, timeout=30)

    @property
    def app_id(self) -> int | None:
        return int(self.settings.github_app_id) if self.is_app and self.settings.github_app_id else None

    def _token(self) -> str:
        return self._app.get() if self.is_app else self.settings.github_token.get_secret_value()

    def request(self, method: str, path: str, *, json: Any = None, params: dict | None = None,
                ok: tuple[int, ...] = (200, 201, 202, 204), api_version: str = "2022-11-28") -> Any:
        headers = {"Authorization": f"Bearer {self._token()}", "Accept": "application/vnd.github+json",
                   "X-GitHub-Api-Version": api_version, "User-Agent": "vibe-studio"}
        for attempt in range(4):
            try:
                r = self._http.request(method, path, json=json, params=params, headers=headers)
            except httpx.HTTPError as e:
                if attempt == 3:
                    raise GitHubError(503, "sem conexão com o GitHub") from e
                time.sleep(1.5 * (attempt + 1))
                continue
            limited = r.status_code == 403 and r.headers.get("x-ratelimit-remaining") == "0"
            if (r.status_code in (502, 503, 504) or limited) and attempt < 3:
                time.sleep(2.0 * (attempt + 1))
                continue
            break
        if r.status_code not in ok:
            try:
                body = r.json()
            except ValueError:
                body = r.text
            msg = body.get("message", "") if isinstance(body, dict) else str(body)[:200]
            log.info("GitHub %s %s → %s %s", method, path, r.status_code, redact_text(msg)[:200])
            raise GitHubError(r.status_code, msg, body)
        if r.status_code == 204 or not r.content:
            return None
        return r.json()

    def text(self, path: str, limit: int = 2_000_000) -> str:
        """GET que segue o redirect e devolve texto (ex.: logs de job do Actions)."""
        headers = {"Authorization": f"Bearer {self._token()}", "Accept": "application/vnd.github+json",
                   "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "vibe-studio"}
        r = self._http.get(path, headers=headers, follow_redirects=True)
        if r.status_code >= 400:
            raise GitHubError(r.status_code, "não foi possível ler o log")
        return r.text[-limit:]

    # --- atalhos ------------------------------------------------------------------------------------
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

    def authenticated_login(self) -> str | None:
        if self.is_app:
            return None
        try:
            return self.get("/user").get("login")
        except GitHubError:
            return None


_client: Any = None
_lock = threading.Lock()


def github() -> Any:
    """Cliente atual (real, fake injetado ou fake do modo simulado)."""
    global _client
    with _lock:
        if _client is None:
            s = get_settings()
            if s.simulate_integrations and not s.github_configured:
                from vibe_studio.github.fake import FakeGitHub

                _client = FakeGitHub(auto_ci=True)
                from vibe_studio.github.setup import template_repo

                _client.seed_template(template_repo(), s.template_dir)
            else:
                _client = GitHubClient(s)
        return _client


def set_github_client(client: Any) -> Any:
    """Substitui o cliente (testes). Devolve o anterior; `None` volta ao padrão."""
    global _client
    with _lock:
        previous, _client = _client, client
    return previous
