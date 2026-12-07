"""Correção das cores no modo escuro para projetos criados antes do template PR #21.

O AppKit define o modo escuro com `@media (prefers-color-scheme: dark) { :root:not(.light) { --primary … } }`,
que vence o `:root` do `client/src/theme.css` antigo. Resultado: no sistema escuro, nenhuma mudança de cor
aparecia na prévia.

Decisão do tech-lead: não mexer no GitHub. A plataforma cria uma `AppVersion` `source=platform` no rascunho
(Activity + mensagem `system` no chat), e a mudança segue o fluxo normal (prévia → publicar → PR → revisão).
Só aplica se o `theme.css` do rascunho tiver a estrutura do template antigo. A comparação normaliza os valores
de `--brand-primary`/`--brand-primary-foreground`, porque a personalização e o agente só mudam esses valores, e
eles são preservados. Se a pessoa editou o arquivo de outro jeito, a plataforma só avisa no chat, sem
sobrescrever. Roda uma vez por projeto (marcador: Activity `theme_updated` com `details.fix`).
"""

from __future__ import annotations

import logging
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from vibe_studio import hooks
from vibe_studio.db.models import Activity, Message, Project
from vibe_studio.services.versions import create_version, load_files

log = logging.getLogger(__name__)

FIX_ID = "theme-dark-mode-v1"
THEME_FILE = "client/src/theme.css"
EDITABLE_STATES = ("building", "changes_requested")
ACTOR = "vibe-studio"

OLD_THEME = """/*
 * Tema do app (estilo padrão da empresa).
 * Para mudar a cor principal, altere apenas --brand-primary (e --brand-primary-foreground
 * se o texto sobre a cor precisar ser escuro). Os componentes AppKit usam --primary.
 * Veja skills/estilo/SKILL.md.
 */
:root {
  --brand-primary: #ff3621;
  --brand-primary-foreground: #ffffff;
  --brand-navy: #1b3139;

  --radius: 0.5rem;
  --primary: var(--brand-primary);
  --primary-foreground: var(--brand-primary-foreground);
  --ring: var(--brand-primary);
  --chart-1: var(--brand-primary);
  --chart-2: #00a972;
  --chart-3: #2272b4;
  --chart-4: #ffab00;
  --chart-5: #98102a;
}
"""

NEW_THEME = """/*
 * Tema do app (estilo padrão da empresa).
 * Para mudar a cor principal, altere apenas --brand-primary (e --brand-primary-foreground
 * se o texto sobre a cor precisar ser escuro). Os componentes AppKit usam --primary.
 * Veja skills/estilo/SKILL.md.
 */
:root {
  --brand-primary: #ff3621;
  --brand-primary-foreground: #ffffff;
  --brand-navy: #1b3139;
  --radius: 0.5rem;
}

/* Mapeamento para o AppKit. O seletor precisa vencer o modo escuro do AppKit
 * (`@media (prefers-color-scheme: dark) { :root:not(.light) }` e `.dark`), senão a cor some no escuro. */
:root,
:root:not(.light),
.dark {
  --primary: var(--brand-primary);
  --primary-foreground: var(--brand-primary-foreground);
  --ring: var(--brand-primary);
  --chart-1: var(--brand-primary);
  --chart-2: #00a972;
  --chart-3: #2272b4;
  --chart-4: #ffab00;
  --chart-5: #98102a;
}
"""

APPLIED_MESSAGE = ("Atualizamos as cores do tema para funcionar no modo escuro. Agora a cor principal do app "
                   "aparece também quando o computador está no modo escuro. A mudança entra na próxima "
                   "publicação, como qualquer outra.")
SKIPPED_MESSAGE = ("Aviso: o tema deste app (client/src/theme.css) foi personalizado e, por isso, não foi "
                   "atualizado automaticamente. No modo escuro do computador, a cor principal pode não aparecer. "
                   "Peça ao assistente: \"ajuste o tema para a cor funcionar no modo escuro\".")

_VALUE = re.compile(r"(--brand-primary(?:-foreground)?\s*:\s*)([^;]+);")


def _normalize(css: str) -> str:
    css = css.replace("\r\n", "\n")
    css = _VALUE.sub(lambda m: f"{m.group(1)}#;", css)
    return "\n".join(line.rstrip() for line in css.strip().splitlines())


def _values(css: str) -> dict[str, str]:
    return {m.group(1).split(":")[0].strip(): m.group(2).strip() for m in _VALUE.finditer(css)}


def fixed_theme(current: str) -> str:
    """O tema novo com as cores atuais do projeto (valores de --brand-primary*)."""
    vals = _values(current)

    def put(m: re.Match[str]) -> str:
        name = m.group(1).split(":")[0].strip()
        return f"{m.group(1)}{vals.get(name, m.group(2).strip())};"

    return _VALUE.sub(put, NEW_THEME)


def is_old_structure(css: str) -> bool:
    return _normalize(css) == _normalize(OLD_THEME)


def _done(session: Session, project_id: str) -> bool:
    for a in session.scalars(select(Activity).where(Activity.project_id == project_id,
                                                    Activity.kind == "theme_updated")):
        if (a.details or {}).get("fix") == FIX_ID:
            return True
    return False


def apply(session: Session, p: Project) -> str | None:
    """`applied` | `skipped_custom` | None (nada a fazer agora; tenta de novo depois)."""
    if p.state not in EDITABLE_STATES or p.active_turn_id or p.active_operation_id or not p.draft_version_id:
        return None  # só no rascunho editável e sem turn/operação em andamento
    if _done(session, p.id):
        return None
    files = load_files(session, p.draft_version_id)
    raw = files.get(THEME_FILE)
    if raw is None:
        return None
    css = raw.decode("utf-8", errors="replace")
    if ":root:not(.light)" in re.sub(r"/\*.*?\*/", " ", css, flags=re.DOTALL):
        return None  # já corrigido (template novo ou o agente corrigiu)
    if not is_old_structure(css):
        session.add(Message(project_id=p.id, role="system", author="sistema", content=SKIPPED_MESSAGE))
        session.add(Activity(project_id=p.id, actor="system", kind="theme_updated",
                             title="Tema personalizado: correção do modo escuro não aplicada",
                             details={"fix": FIX_ID, "applied": False}))
        log.info("theme_fix: %s com tema personalizado; só avisado", p.id)
        return "skipped_custom"
    files[THEME_FILE] = fixed_theme(css).encode()
    v = create_version(session, p, files, source="platform", created_by=ACTOR,
                       summary="Cores do tema ajustadas para funcionar no modo escuro")
    session.add(Message(project_id=p.id, role="system", author="sistema", content=APPLIED_MESSAGE,
                        version_id=v.id))
    session.add(Activity(project_id=p.id, actor="system", kind="theme_updated",
                         title="Cores do tema atualizadas para o modo escuro",
                         details={"fix": FIX_ID, "applied": True, "versionNumber": v.number}))
    for fn in hooks.preview_hooks:
        fn(session, p, v.id, ACTOR)
    log.info("theme_fix: %s → versão %s", p.id, v.number)
    return "applied"
