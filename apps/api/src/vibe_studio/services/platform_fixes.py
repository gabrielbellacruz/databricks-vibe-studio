"""Correções da plataforma para projetos existentes (lista revisada como contrato).

Decisões do tech-lead:
- cada correção cria uma `AppVersion` `source=platform` no rascunho, com mensagem `system` no chat e Activity
  `platform_fix` (`details.fix` = id estável). O fluxo normal segue: prévia → publicar → PR → revisão. Nada vai direto
  ao GitHub;
- só aplica se o arquivo do rascunho tiver uma estrutura antiga conhecida (normalizada). Se o arquivo já está
  corrigido, nada acontece; se foi editado de outro jeito, só avisa no chat (uma vez);
- só caminhos graváveis pelo agente (teto 'ao vivo': client/src/**, server/**, config/queries/**). Arquivos
  protegidos seguem o fluxo governado da TI;
- várias correções pendentes no mesmo projeto entram numa única versão, com uma mensagem só;
- `theme-chart-cat-v1` substitui `theme-dark-mode-v1`: um projeto com o tema antigo recebe uma versão só, com
  os dois ids marcados.

v1.1: ler esta lista de uma pasta versionada do template em vez de embutir o conteúdo aqui.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from vibe_studio import hooks
from vibe_studio.agent import checks
from vibe_studio.db.models import Activity, Message, Project
from vibe_studio.services import theme_fix
from vibe_studio.services.versions import create_version, load_files

log = logging.getLogger(__name__)

ACTOR = "vibe-studio"
ACTIVITY_KIND = "platform_fix"
MARKER_KINDS = (ACTIVITY_KIND, "theme_updated")  # theme_updated: correções anteriores (theme-dark-mode-v1)
EDITABLE_STATES = ("building", "changes_requested")
ALLOWED_PREFIXES = ("client/src/", "server/", "config/queries/")

THEME_V2 = '/*\n * Tema do app (estilo padrão da empresa).\n * Para mudar a cor principal, altere apenas --brand-primary (e --brand-primary-foreground\n * se o texto sobre a cor precisar ser escuro). Os componentes AppKit usam --primary.\n * Veja skills/estilo/SKILL.md.\n */\n:root {\n  --brand-primary: #ff3621;\n  --brand-primary-foreground: #ffffff;\n  --brand-navy: #1b3139;\n  --radius: 0.5rem;\n}\n\n/* Mapeamento para o AppKit. O seletor precisa vencer o modo escuro do AppKit\n * (`@media (prefers-color-scheme: dark) { :root:not(.light) }` e `.dark`), senão a cor some no escuro. */\n:root,\n:root:not(.light),\n.dark {\n  --primary: var(--brand-primary);\n  --primary-foreground: var(--brand-primary-foreground);\n  --ring: var(--brand-primary);\n  /* Cores dos gráficos: o AppKit lê --chart-cat-N (o --chart-N dele aponta para --chart-cat-N). */\n  --chart-cat-1: var(--brand-primary);\n  --chart-cat-2: #00a972;\n  --chart-cat-3: #2272b4;\n  --chart-cat-4: #ffab00;\n  --chart-cat-5: #98102a;\n}\n'

FORMAT_V1 = "/** Formatação em pt-BR usada pelos componentes do app. */\n\nconst moeda = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL', maximumFractionDigits: 0 });\nconst inteiro = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 0 });\nconst percentual = new Intl.NumberFormat('pt-BR', { style: 'percent', maximumFractionDigits: 1 });\n\nexport function formatarMoeda(valor: number): string {\n  return moeda.format(valor);\n}\n\nexport function formatarNumero(valor: number): string {\n  return inteiro.format(valor);\n}\n\nexport function formatarPercentual(valor: number): string {\n  return percentual.format(valor);\n}\n\n/** Soma um campo numérico de uma lista de linhas. */\nexport function somar<T>(linhas: readonly T[], campo: (linha: T) => number): number {\n  return linhas.reduce((total, linha) => total + campo(linha), 0);\n}\n\n/** Margem = (receita - despesas) / receita; 0 quando não há receita. */\nexport function margem(receita: number, despesas: number): number {\n  return receita > 0 ? (receita - despesas) / receita : 0;\n}\n"

FORMAT_V2 = '/** Formatação em pt-BR usada pelos componentes do app. */\n\nconst moeda = new Intl.NumberFormat(\'pt-BR\', { style: \'currency\', currency: \'BRL\', maximumFractionDigits: 0 });\nconst inteiro = new Intl.NumberFormat(\'pt-BR\', { maximumFractionDigits: 0 });\nconst percentual = new Intl.NumberFormat(\'pt-BR\', { style: \'percent\', maximumFractionDigits: 1 });\n\n/**\n * Valor numérico vindo de uma consulta. Colunas DECIMAL/BIGINT chegam como TEXTO em tempo de execução\n * (ex.: "65000.00"), mesmo com o tipo `number` em analytics.d.ts. Sempre converta com `paraNumero`.\n */\nexport type Numerico = number | string | null | undefined;\n\n/** Converte para número; texto inválido, vazio ou nulo vira 0. */\nexport function paraNumero(valor: Numerico): number {\n  if (valor === null || valor === undefined || valor === \'\') return 0;\n  const n = typeof valor === \'number\' ? valor : Number(valor);\n  return Number.isFinite(n) ? n : 0;\n}\n\nexport function formatarMoeda(valor: Numerico): string {\n  return moeda.format(paraNumero(valor));\n}\n\nexport function formatarNumero(valor: Numerico): string {\n  return inteiro.format(paraNumero(valor));\n}\n\nexport function formatarPercentual(valor: Numerico): string {\n  return percentual.format(paraNumero(valor));\n}\n\n/** Soma um campo numérico de uma lista de linhas (aceita valores em texto). */\nexport function somar<T>(linhas: readonly T[], campo: (linha: T) => Numerico): number {\n  return linhas.reduce((total, linha) => total + paraNumero(campo(linha)), 0);\n}\n\n/** Margem = (receita - despesas) / receita; 0 quando não há receita. */\nexport function margem(receita: Numerico, despesas: Numerico): number {\n  const r = paraNumero(receita);\n  return r > 0 ? (r - paraNumero(despesas)) / r : 0;\n}\n'


def _normalize_text(text: str) -> str:
    text = text.replace("\r\n", "\n")
    return "\n".join(line.rstrip() for line in text.strip().splitlines())


def _normalize_theme(css: str) -> str:
    return theme_fix._normalize(css)


def _carry_theme(current: str, new: str) -> str:
    """Leva para o tema novo as cores da marca do projeto (--brand-primary e --brand-primary-foreground)."""
    vals = theme_fix._values(current)

    def put(m: re.Match[str]) -> str:
        name = m.group(1).split(":")[0].strip()
        return f"{m.group(1)}{vals.get(name, m.group(2).strip())};"

    return theme_fix._VALUE.sub(put, new)


def _no_css_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", " ", css, flags=re.DOTALL)


def _theme_has_chart_cat(css: str) -> bool:
    return "--chart-cat-1" in _no_css_comments(css)


def _theme_has_dark(css: str) -> bool:
    return ":root:not(.light)" in _no_css_comments(css)


def _format_ok(ts: str) -> bool:
    """Sem soma que bloqueia no run_checks (reduce com 0 e '+' sem conversão)."""
    return not [p for p in checks.sum_problems("client/src/lib/format.ts", ts) if not p.startswith("aviso")]


@dataclass(frozen=True)
class PlatformFix:
    id: str
    path: str
    old: tuple[str, ...]
    new: str
    normalize: Callable[[str], str]
    carry: Callable[[str, str], str]
    already_ok: Callable[[str], bool]
    applied: str  # o que mudou, em linguagem de negócio (vira um item da mensagem)
    skipped: str  # aviso quando o arquivo foi personalizado
    supersedes: tuple[str, ...] = field(default_factory=tuple)


FIXES: tuple[PlatformFix, ...] = (
    PlatformFix(
        id="theme-chart-cat-v1", path=theme_fix.THEME_FILE,
        old=(theme_fix.OLD_THEME, theme_fix.NEW_THEME), new=THEME_V2,
        normalize=_normalize_theme, carry=_carry_theme, already_ok=_theme_has_chart_cat,
        applied="Os gráficos passam a usar a cor principal do app, e a cor também aparece no modo escuro.",
        skipped="as cores dos gráficos (client/src/theme.css), porque o tema foi personalizado. Peça ao assistente: "
                "\"faça os gráficos usarem a cor principal\"",
        supersedes=("theme-dark-mode-v1",)),
    PlatformFix(
        id="theme-dark-mode-v1", path=theme_fix.THEME_FILE,
        old=(theme_fix.OLD_THEME,), new=theme_fix.NEW_THEME,
        normalize=_normalize_theme, carry=_carry_theme, already_ok=_theme_has_dark,
        applied="A cor principal do app passa a aparecer também no modo escuro.",
        skipped="as cores do tema (client/src/theme.css), porque o tema foi personalizado. Peça ao assistente: "
                "\"ajuste o tema para a cor funcionar no modo escuro\""),
    PlatformFix(
        id="format-numbers-v1", path="client/src/lib/format.ts",
        old=(FORMAT_V1,), new=FORMAT_V2,
        normalize=_normalize_text, carry=lambda current, new: new, already_ok=_format_ok,
        applied="Os indicadores somam os números corretamente (antes, valores como a Receita podiam aparecer como "
                "um número gigante).",
        skipped="a soma dos indicadores (client/src/lib/format.ts), porque o arquivo foi personalizado. Peça ao "
                "assistente: \"confira se as somas dos indicadores convertem os valores para número\""),
)

for _f in FIXES:  # (a) do tech-lead: só caminhos graváveis pelo agente
    if not _f.path.startswith(ALLOWED_PREFIXES):
        raise RuntimeError(f"correção {_f.id} fora do teto gravável: {_f.path}")


def done_ids(session: Session, project_id: str) -> set[str]:
    out: set[str] = set()
    for a in session.scalars(select(Activity).where(Activity.project_id == project_id,
                                                    Activity.kind.in_(MARKER_KINDS))):
        d = a.details or {}
        if d.get("fix"):
            out.add(d["fix"])
        out.update(d.get("supersedes") or [])
    return out


def plan(files: dict[str, bytes], done: set[str]) -> tuple[dict[str, bytes], list[PlatformFix], list[PlatformFix]]:
    """(arquivos novos, correções aplicadas, correções só avisadas), sem gravar nada."""
    new_files = dict(files)
    applied: list[PlatformFix] = []
    skipped: list[PlatformFix] = []
    handled_paths: set[str] = set()
    for fx in FIXES:  # ordem da lista: a mais nova de cada arquivo vem primeiro
        if fx.id in done or fx.path in handled_paths:
            continue
        raw = files.get(fx.path)
        if raw is None:
            continue
        text = raw.decode("utf-8", errors="replace")
        if fx.already_ok(text):
            continue
        handled_paths.add(fx.path)
        if fx.normalize(text) in {fx.normalize(o) for o in fx.old}:
            new_files[fx.path] = fx.carry(text, fx.new).encode()
            applied.append(fx)
        else:
            skipped.append(fx)
    return new_files, applied, skipped


def apply(session: Session, p: Project) -> dict[str, list[str]] | None:
    """Aplica as correções pendentes no rascunho do projeto. None = nada a fazer agora (tenta de novo depois)."""
    if p.state not in EDITABLE_STATES or p.active_turn_id or p.active_operation_id or not p.draft_version_id:
        return None
    files = load_files(session, p.draft_version_id)
    new_files, applied, skipped = plan(files, done_ids(session, p.id))
    if not applied and not skipped:
        return None
    version = None
    if applied:
        summary = "Correções do modelo padrão: " + ", ".join(fx.id for fx in applied)
        version = create_version(session, p, new_files, source="platform", created_by=ACTOR, summary=summary[:2000])
        body = "Atualizamos o app com correções do modelo padrão:\n" + "\n".join(f"- {fx.applied}" for fx in applied)
        body += "\n\nVeja as mudanças na versão e confira a prévia. Elas entram na próxima publicação, como qualquer outra."
        session.add(Message(project_id=p.id, role="system", author="sistema", content=body, version_id=version.id))
        for fx in applied:
            session.add(Activity(project_id=p.id, actor="system", kind=ACTIVITY_KIND,
                                 title="Correção do modelo padrão aplicada",
                                 details={"fix": fx.id, "applied": True, "versionNumber": version.number,
                                          "path": fx.path, "supersedes": list(fx.supersedes)}))
    if skipped:
        body = "Aviso: não atualizamos automaticamente " + "; nem ".join(fx.skipped for fx in skipped) + "."
        session.add(Message(project_id=p.id, role="system", author="sistema", content=body))
        for fx in skipped:
            session.add(Activity(project_id=p.id, actor="system", kind=ACTIVITY_KIND,
                                 title="Arquivo personalizado: correção do modelo não aplicada",
                                 details={"fix": fx.id, "applied": False, "path": fx.path,
                                          "supersedes": list(fx.supersedes)}))
    if version is not None:
        for fn in hooks.preview_hooks:
            fn(session, p, version.id, ACTOR)
    log.info("platform_fixes %s: aplicadas=%s avisadas=%s", p.id, [f.id for f in applied], [f.id for f in skipped])
    return {"applied": [f.id for f in applied], "skipped": [f.id for f in skipped]}
