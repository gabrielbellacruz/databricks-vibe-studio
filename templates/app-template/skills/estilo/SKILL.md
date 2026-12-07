---
name: estilo
description: Aplicar o estilo padrão da empresa (cores, tipografia, espaçamento) e ajustar a identidade visual do app.
---

# Estilo do app

- Tema em `client/src/theme.css`. Para mudar a cor principal, altere **apenas**
  `--brand-primary` (e `--brand-primary-foreground` se o texto sobre ela precisar ser escuro).
  A cor escolhida no Vibe Studio fica registrada em `vibe.project.json` → `style.primaryColor`
  (arquivo gerenciado pela plataforma; não edite).
- **Não mude o seletor do bloco de mapeamento** (`:root, :root:not(.light), .dark { --primary: ... }`) em
  `theme.css`: ele precisa vencer o modo escuro do AppKit; com só `:root`, a cor some quando o sistema está no
  modo escuro. Novas variáveis da marca vão no primeiro bloco `:root`.
- Cor diferente só no modo claro ou só no escuro (ex.: `--background`): a do claro vai em `:root`; a do escuro vai
  em **dois** lugares, `@media (prefers-color-scheme: dark) { :root:not(.light) { ... } }` **e** `:root.dark { ... }`.
  Um `.dark { ... }` sozinho perde para o modo escuro do AppKit quando o sistema está no escuro.
- Use as classes semânticas do Tailwind/AppKit: `bg-background`, `text-foreground`,
  `text-muted-foreground`, `bg-primary`, `text-primary-foreground`, `border`, `bg-muted`,
  `text-destructive`. **Não** use cores fixas (`bg-red-500`, `#123456`) nos componentes.
- Espaçamento: páginas com `space-y-6`, grades com `gap-4`, cartões com `Card`.
- Tipografia: título da página `text-2xl font-bold`; subtítulo `text-sm text-muted-foreground`.
- Modo escuro: os componentes AppKit já respeitam; não force cores de fundo.
- Textos: português do Brasil, frases curtas, sem jargão técnico.
- Nome do app no cabeçalho: constante `NOME_DO_APP` em `client/src/App.tsx`.
