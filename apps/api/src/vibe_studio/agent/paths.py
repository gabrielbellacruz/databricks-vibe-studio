"""Caminhos de arquivo: normalização (C7) e allowlist de escrita do agente (C1).

- `normalize_path` aceita só caminhos POSIX relativos, sem `..`, `.`, `\\`, NUL, `%`, controles ou absolutos.
- `WritePolicy` = lista base FIXA (teto) ∩ `vibe.project.json.agent.writable` da versão base, menos
  `PROTECTED_FIXED` ∪ `agent.protected`. O manifesto só pode restringir. Comparação após NFC + casefold
  (`.GitHub/` no macOS é `.github/`). Qualquer segmento `.git*` e qualquer `CODEOWNERS` é bloqueado.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache

from vibe_studio.errors import ApiError

MAX_PATH_LEN = 400

# Teto do que o agente pode gravar (o manifesto do repo só pode restringir).
WRITABLE_CEILING: tuple[str, ...] = (
    "client/src/**",
    "server/**",
    "config/queries/**",
    "shared/appkit-types/**",
    "tests/**",
    "README.md",
)
# Sempre protegido, independentemente do manifesto (governança: revisados pela TI).
PROTECTED_FIXED: tuple[str, ...] = (
    ".github/**",
    "**/CODEOWNERS",
    "CODEOWNERS",
    "terraform/**",
    "databricks.yml",
    "databricks.yaml",
    "app.yaml",
    "app.yml",
    "vibe.project.json",
    "config/data-sources.json",
    "package.json",
    "package-lock.json",
    ".npmrc",
    "AGENTS.md",
    "CLAUDE.md",
    "skills/**",
)

_BAD_CHARS = re.compile(r"[\x00-\x1f\x7f\\%]")


def invalid_path(detail: str = "Caminho de arquivo inválido.") -> ApiError:
    return ApiError(422, "invalid_path", "Caminho de arquivo inválido", detail)


def normalize_path(path: object) -> str:
    """Retorna o caminho normalizado (NFC, POSIX, relativo) ou lança 422 `invalid_path`."""
    if not isinstance(path, str) or not path:
        raise invalid_path()
    p = unicodedata.normalize("NFC", path)
    if len(p) > MAX_PATH_LEN or _BAD_CHARS.search(p):
        raise invalid_path()
    if p.startswith(("/", "~")) or re.match(r"^[A-Za-z]:", p):
        raise invalid_path("Use um caminho relativo à raiz do app.")
    parts = p.split("/")
    if any(seg in ("", ".", "..") for seg in parts):
        raise invalid_path()
    if any(seg.strip() != seg for seg in parts):
        raise invalid_path()
    return p


def _fold(s: str) -> str:
    return unicodedata.normalize("NFC", s).casefold()


@lru_cache(maxsize=512)
def _glob_re(pattern: str) -> re.Pattern[str]:
    """Glob com `**` (qualquer coisa, inclusive `/`) e `*` (sem `/`)."""
    pat = _fold(pattern)
    out = ""
    i = 0
    while i < len(pat):
        if pat.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif pat.startswith("**", i):
            out += ".*"
            i += 2
        elif pat[i] == "*":
            out += "[^/]*"
            i += 1
        elif pat[i] == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(pat[i])
            i += 1
    return re.compile(f"^{out}$")


def matches(path: str, patterns: Iterable[str]) -> bool:
    folded = _fold(path)
    return any(_glob_re(p).match(folded) for p in patterns)


def _always_blocked(path: str) -> bool:
    for seg in _fold(path).split("/"):
        if seg.startswith((".git", ".env")) or seg == "codeowners":
            return True
    return False


@dataclass(frozen=True)
class WritePolicy:
    writable: tuple[str, ...]
    protected: tuple[str, ...]

    @classmethod
    def from_manifest(cls, manifest_bytes: bytes | None) -> WritePolicy:
        writable: tuple[str, ...] = WRITABLE_CEILING
        protected: tuple[str, ...] = PROTECTED_FIXED
        if manifest_bytes:
            try:
                agent = json.loads(manifest_bytes.decode("utf-8")).get("agent") or {}
            except (ValueError, UnicodeDecodeError, AttributeError):
                agent = {}
            w = agent.get("writable")
            if isinstance(w, list) and all(isinstance(x, str) for x in w):
                writable = tuple(w)  # interseção com o teto é feita em `can_write`
            pr = agent.get("protected")
            if isinstance(pr, list) and all(isinstance(x, str) for x in pr):
                protected = PROTECTED_FIXED + tuple(pr)
        return cls(writable, protected)

    def can_write(self, path: str) -> bool:
        p = normalize_path(path)
        if _always_blocked(p):
            return False
        if matches(p, self.protected):
            return False
        return matches(p, WRITABLE_CEILING) and matches(p, self.writable)

    def check_write(self, path: str) -> str:
        p = normalize_path(path)
        if not self.can_write(p):
            raise ApiError(403, "protected_path", "Arquivo protegido",
                           f"O assistente não pode alterar \"{p}\". Mudanças nesse arquivo são feitas pela "
                           "equipe de tecnologia na revisão técnica.")
        return p


LANGUAGES = {
    ".ts": "typescript", ".tsx": "typescript", ".js": "javascript", ".mjs": "javascript", ".jsx": "javascript",
    ".json": "json", ".sql": "sql", ".yml": "yaml", ".yaml": "yaml", ".md": "markdown", ".css": "css",
    ".html": "html", ".py": "python", ".tf": "hcl", ".sh": "shell", ".toml": "toml", ".svg": "xml",
}


def language_of(path: str) -> str | None:
    name = path.rsplit("/", 1)[-1].lower()
    if "." not in name:
        return None
    return LANGUAGES.get("." + name.rsplit(".", 1)[-1])
