---
name: estilo
description: Aplicar o estilo padrão da empresa (cores, tipografia, espaçamento) e ajustar a identidade visual do app.
---

# Estilo do app

- Tema em `client/src/theme.css`. Para mudar a cor principal, altere **apenas**
  `--brand-primary` (e `--brand-primary-foreground` se o texto sobre ela precisar ser escuro).
  A cor escolhida no Vibe Studio fica registrada em `vibe.project.json` → `style.primaryColor`
  (arquivo gerenciado pela plataforma; não edite).
- Use as classes semânticas do Tailwind/AppKit: `bg-background`, `text-foreground`,
  `text-muted-foreground`, `bg-primary`, `text-primary-foreground`, `border`, `bg-muted`,
  `text-destructive`. **Não** use cores fixas (`bg-red-500`, `#123456`) nos componentes.
- Espaçamento: páginas com `space-y-6`, grades com `gap-4`, cartões com `Card`.
- Tipografia: título da página `text-2xl font-bold`; subtítulo `text-sm text-muted-foreground`.
- Modo escuro: os componentes AppKit já respeitam; não force cores de fundo.
- Textos: português do Brasil, frases curtas, sem jargão técnico.
- Nome do app no cabeçalho: constante `NOME_DO_APP` em `client/src/App.tsx`.
