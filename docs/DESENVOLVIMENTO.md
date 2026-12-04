# Desenvolvimento local

Para quem vai alterar a plataforma. Para instalar, use [INSTALACAO.md](INSTALACAO.md).

Requisitos: Python 3.11+, [uv](https://docs.astral.sh/uv/), Node 20+.

```bash
make install       # uv sync + npm install
make contracts     # valida contracts/openapi.yaml e contracts/state-machine.json
make dev-api       # FastAPI em :8000 (VS_AUTH_MODE=dev, integrações simuladas)
make dev-web       # Vite em :5173 (proxy /api → :8000)
make dev-web-mock  # só a interface, com dados simulados (sem backend)
make test          # contratos + pytest + typecheck/vitest/build da web
make run           # SPA + API num único processo, como no Databricks Apps
make package       # monta build/app (artefato do Databricks App)
```

- Configuração local: copie `.env.example` para `.env` (o `.env` nunca é versionado). Para falar com um
  workspace real em vez da simulação, use um profile do Databricks CLI (`DATABRICKS_CONFIG_PROFILE`), não
  tokens no arquivo.
- `VS_AUTH_MODE=dev` e `VS_SIMULATE_INTEGRATIONS=true` são **só para desenvolvimento**. A API se recusa a
  subir em modo `dev` dentro do Databricks Apps.
- Testes ponta a ponta da interface (Playwright): `cd tests/e2e && npm install && npx playwright install chromium && npx playwright test`.

## Contratos

`contracts/openapi.yaml` e `contracts/state-machine.json` são a fonte da verdade entre backend e
interface. Depois de alterá-los, rode `make contracts` e `make gen-api` (regenera o cliente TypeScript em
`apps/web/src/api/schema.d.ts`). Se a documentação e os contratos divergirem, valem os contratos.

## Estrutura

| Caminho | Conteúdo |
|---|---|
| `apps/api/src/vibe_studio/` | `api/` rotas · `journey/` máquina de estados · `agent/` assistente · `preview/` prévia · `github/` integração GitHub · `sync/` sincronização de status · `databricks/` clientes do SDK · `db/` modelos e migrações |
| `apps/web/src/` | `pages/` · `features/` (áreas, projetos, jornada, construção) · `api/` cliente gerado |
| `templates/app-template/` | Fonte do repositório template dos apps |
| `tests/e2e/` | Playwright das 5 etapas |
