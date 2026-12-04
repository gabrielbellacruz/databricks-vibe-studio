# Meu App

App de dados criado com o **Databricks Vibe Studio**: Databricks App (AppKit: React + Node.js),
publicado por GitHub Actions com Databricks Asset Bundle.

## Como as versões chegam ao ar

| Etapa | Branch | O que acontece |
|---|---|---|
| Construir | rascunho no Vibe Studio | Prévia no app `<slug>-dev` |
| Revisão técnica | `feature/vN` → PR para `release/vN` | CI `ci` + revisão da TI |
| Validação do negócio | merge em `release/vN` | `deploy-staging` implanta `<slug>-stg` |
| No ar | PR `release/vN` → `main` | `deploy-prod` implanta `<slug>` e cria a tag `vN` |

## Estrutura

| Caminho | Conteúdo | Quem altera |
|---|---|---|
| `client/src/` | Interface (React + `@databricks/appkit-ui`) | Assistente / time |
| `server/` | Servidor AppKit | Assistente / time |
| `config/queries/*.obo.sql` | Consultas SQL (permissão do usuário) | Assistente / time |
| `config/data-sources.json` | Tabelas e warehouse escolhidos (revisados no PR) | Vibe Studio |
| `shared/appkit-types/` | Tipos das consultas | Assistente / `npm run typegen` |
| `tests/` | Vitest (unidade/integração) e Playwright (smoke) | Assistente / time |
| `skills/`, `AGENTS.md` | Instruções do assistente | TI |
| `.github/`, `CODEOWNERS`, `terraform/`, `databricks.yml`, `app.yaml`, `vibe.project.json` | Governança e implantação | **TI (protegido)** |

## Desenvolvimento local

Pré-requisitos: Node.js 22+, Databricks CLI autenticado (`databricks auth login -p <perfil>`).

```bash
npm install
cp .env.example .env            # preencha DATABRICKS_HOST e DATABRICKS_WAREHOUSE_ID
npm run dev                     # http://localhost:8000
npm run check                   # lint + tipos + testes (o mesmo que o CI)
npm run typegen                 # regenera shared/appkit-types a partir do warehouse
```

Implantar manualmente no ambiente de desenvolvimento:

```bash
databricks bundle deploy -t dev -p <perfil> --var warehouse_id=<id>
databricks bundle run app -t dev -p <perfil>
```

## Configuração do pipeline (feita pelo Vibe Studio/TI)

Por GitHub Environment (`staging`, `prod`): variáveis `DATABRICKS_HOST`, `DATABRICKS_CLIENT_ID`,
`DATABRICKS_WAREHOUSE_ID`, `DATABRICKS_TOKEN_AUDIENCE` (ID da conta) e, só se não houver OIDC, o
secret `DATABRICKS_CLIENT_SECRET`. Veja [`terraform/README.md`](terraform/README.md).
Variável opcional do repositório: `SMOKE_TEST=false` desliga o smoke test pós-deploy.
