---
name: testes
description: Criar e manter testes do app (Vitest para unidade/integração e Playwright para smoke), garantindo que o CI continue verde.
---

# Testes

| Pasta | Ferramenta | Roda onde | Para quê |
|---|---|---|---|
| `tests/unit/` | Vitest | CI de todo PR | Funções puras (`client/src/lib`), contrato do projeto (`contrato.test.ts`) |
| `tests/integration/` | Vitest + `@databricks/appkit/testing` | CI de todo PR | Sobe o app sem workspace e chama as consultas com dados simulados |
| `tests/smoke/` | Playwright (pacote próprio, `tests/smoke/package.json`) | Após implantar em teste/produção | Abre o app publicado e confere a página inicial |

## Regras

- **Não apague** `tests/unit/contrato.test.ts`; ele protege o padrão da empresa.
- Ao criar uma função em `client/src/lib/`, crie o teste em `tests/unit/<arquivo>.test.ts`.
- Ao criar uma consulta, adicione um caso em `tests/integration/app.integration.test.ts` usando
  `createSuccessfulSQLResponse(linhas, colunas)` com **dados fictícios** (nunca dados reais).
- Ao mudar textos da página inicial, ajuste os seletores de `tests/smoke/app.spec.ts`. Use só
  `getByRole`, `getByText`, `getByLabel`, `getByPlaceholder` (APIs do Playwright).
- Testes de integração: um app por vez; sempre `await app.close()` em `finally`.
- Não adicione dependências de teste no `package.json` da raiz: ele é instalado pelo Databricks Apps.

## Comandos

```bash
npm run test                                   # unidade + integração
SMOKE_URL=https://<app>.databricksapps.com SMOKE_TOKEN=$(databricks auth token ...) npm run test:smoke
```
