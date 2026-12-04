# Vibe Studio — API (backend)

FastAPI + SQLAlchemy 2 + Alembic. O contrato está em [`contracts/openapi.yaml`](../../contracts/openapi.yaml)
e as regras da jornada em [`contracts/state-machine.json`](../../contracts/state-machine.json). Se este README
e os contratos divergirem, os contratos valem. Com a API rodando, a documentação interativa (gerada pelo
FastAPI) fica em `/api/docs`.

## Rodar localmente

```bash
cd apps/api
uv sync
# UI funcionando sem GitHub/Databricks (simulado; só com VS_AUTH_MODE=dev)
VS_AUTH_MODE=dev VS_SIMULATE_INTEGRATIONS=true VS_PLATFORM_ADMINS=dev@example.com \
  uv run uvicorn vibe_studio.main:app --reload --port 8000
VS_AUTH_MODE=dev uv run pytest -q        # testes
uv run ruff check src tests              # lint
```

- Em `VS_AUTH_MODE=dev`, o header `X-VS-Dev-User: <email>` troca o usuário. Ele serve para simular papéis
  e é **ignorado nos outros modos**. A API recusa subir em `dev` dentro de um Databricks App.
- `VS_DATABASE_URL`: `sqlite:///./vibe-studio.db` (dev), `postgresql+psycopg://...` ou `lakebase`. No modo
  `lakebase`, a URL é montada com `PGHOST/PGUSER/PGDATABASE/PGPORT/PGSSLMODE`, injetados pelo recurso
  `postgres` do app. O endpoint usado para gerar o token OAuth **não** é injetado: o instalador o grava em
  `LAKEBASE_ENDPOINT` (ou `VS_LAKEBASE_ENDPOINT`) no app.yaml (ex.:
  `projects/vibe-studio/branches/production/endpoints/primary`). O token é renovado a cada 30 min no
  `do_connect`. As tabelas ficam no
  schema `VS_DATABASE_SCHEMA` (padrão `vibe_studio`). SQLite em memória não é suportado, porque o worker de
  operações usa outra conexão.
- As migrações Alembic rodam no startup (`upgrade head`). Para gerar uma nova migração:
  `uv run alembic -x url=sqlite:////tmp/gen.db upgrade head && uv run alembic -x url=sqlite:////tmp/gen.db revision --autogenerate -m "..."`.

## Módulos

| Módulo | Responsabilidade |
|---|---|
| `api/` | Rotas `/api` (system, areas, projects, operations), serializers camelCase, paginação por cursor |
| `journey/machine.py` | Carrega `state-machine.json`; `fire()` valida estado/papel, resolve `@origin`, aplica efeitos e registra `Activity`; `try_fire()` é a versão idempotente (para o Syncer) |
| `journey/view.py` | View model do `GET /journey` e `allowedActions` (papel × estado × ocupado × segregação de funções) |
| `operations.py` | Operações 202 em background (thread pool). Garante uma operação ativa por projeto e marca operações/turns órfãos como `failed` no startup |
| `hooks.py` | Pontos de integração para T5/T6/T7: `setup_project`, `sync_project_hooks`, `effect_hooks`, `archive_hooks` |
| `services/` | Regras de negócio: acesso por área, criação/retry/arquivamento de projeto, armazenamento de versões |
| `auth.py` | Identidade por modo (`databricks_apps` via `X-Forwarded-*`, `alb_oidc` com JWT ES256 validado, `dev`) |
| `redaction.py` | C6: redação de tokens (Databricks, GitHub, JWT/OBO, chaves privadas, `Bearer`) em logs, tracebacks, Problem, Activity e Operation |
| `db/` | Modelos de todo o domínio (§5), tipos UTC e migrações |

### Como os módulos de integração se plugam (T5/T6/T7)

```python
from vibe_studio import hooks, operations
hooks.setup_project = github_setup            # (ctx: OpContext) -> dict | None; lança em caso de falha
hooks.sync_project_hooks.append(sync_prs)     # (session, project, actor) -> None; use journey.machine.try_fire
hooks.effect_hooks.append(on_effect)          # (session, project, effect, release_number) -> None
operations.register("publish", run, on_success=..., on_failure=...)
```

Registre-os em `main._register_integrations`.

## Motor conversacional (T6)

Fluxo: `POST /projects/{id}/messages` → 202 `{message, turn}` → worker (`agent/runner.py`) → eventos em
`GET .../turns/{turnId}/events?after=<seq>` (polling ~1 s) → nova `AppVersion` (source=agent) e prévia
(hook do T7).

| Peça | Arquivo | Notas |
|---|---|---|
| Modelo | `agent/llm.py` | SDK oficial `anthropic`. Padrão: `{DATABRICKS_HOST}/serving-endpoints/anthropic` com o token OAuth do SP e `model=VS_LLM_ENDPOINT` (ex.: `databricks-claude-opus-5-5`). Alternativa: `VS_LLM_PROVIDER=anthropic` + `ANTHROPIC_API_KEY` (`VS_LLM_MODEL`, padrão `claude-opus-5-5`). `VS_LLM_THINKING=adaptive`, `VS_LLM_EFFORT=high`, streaming |
| Ferramentas | `agent/tools.py` | `list_files`, `read_file`, `write_file`, `edit_file`, `delete_file`, `list_data_sources`, `describe_table`, `sample_table` (hook do T7, com token OBO só em memória), `add_query`/`delete_query` (grava `.obo.sql` e atualiza `shared/appkit-types/analytics.d.ts`), `run_checks`, `finish` |
| Allowlist (C1) | `agent/paths.py` | Teto fixo ∩ `agent.writable` da versão base, menos `PROTECTED_FIXED` (`.github/**`, CODEOWNERS, `terraform/**`, `databricks.yml`, `app.yaml`, `vibe.project.json`, `package*.json`, `.npmrc`, `AGENTS.md`, `CLAUDE.md`, `skills/**`) ∪ `agent.protected`. Bloqueia qualquer `.git*`, `.env*` e CODEOWNERS. Comparação NFC + casefold |
| Caminhos (C7) | `agent/paths.py` | `normalize_path`: 422 `invalid_path` para `..`, `.`, absolutos, `\`, NUL, `%`, `~`, segmentos vazios. Vale também para a API de arquivos |
| Prompt | `agent/prompt.py` | Regras da plataforma + `AGENTS.md` + `skills/*/SKILL.md` da versão base (bloco com cache) + dados escolhidos em `<data>` (C9) + árvore de arquivos |
| Checagens | `agent/checks.py` | JSON/YAML, imports relativos, consultas, tipo de cada consulta, segredos, URLs externas. **Consultas (D1):** parser `sqlglot` (dialeto databricks); um único `SELECT`/`WITH`; toda tabela com nome completo `catálogo.schema.tabela` e na allowlist dos dados escolhidos (CTEs e `VALUES` valem; nomes de 1–2 partes são recusados, não resolvidos); funções só da allowlist `ALLOWED_FUNCTIONS`, de modo que `read_files`, `IDENTIFIER`, `http_request`, `ai_query`, `remote_query`, `secret` e qualquer função de tabela são recusadas; erro de parse = recusa. Sem dados escolhidos, nenhuma tabela é permitida. Opcional: `VS_AGENT_NODE_MODULES=<node_modules do template>` roda `npm run typecheck` e `npm run test` |
| Limites | `settings.py` | `VS_AGENT_MAX_ITERATIONS=25` rodadas, `VS_AGENT_MAX_TOOL_CALLS=100`, `VS_AGENT_MAX_SECONDS=600`; `finish` nunca é bloqueado. Um turn ativo por projeto (409 `turn_in_progress`) |

Comportamentos:
- Se o projeto está `live`, a primeira mensagem aplica `change_started` (novo ciclo).
- A `description` do projeto vira a primeira mensagem e dispara um turn ao fim do setup.
- Cancelar descarta as alterações do turn e registra uma mensagem de sistema.
- Erros do modelo encerram o turn como `failed`, com evento `error` e mensagem de sistema em linguagem de
  negócio.
- `restore` volta só os arquivos graváveis; os protegidos ficam como estão no rascunho (C1).
- Modo local: `VS_SIMULATE_INTEGRATIONS=true` usa um modelo simulado se `VS_LLM_ENDPOINT` não estiver
  definido. `VS_TEMPLATE_DIR=../../templates/app-template` importa o template real como v1.
- Verificação real: `scripts/agent_e2e.py` (prompt → Claude → app → `npm run lint`, `typecheck` e `test`).

## Dados e prévia no Databricks (T7)

- **Dados (UC):** `/data/warehouses`, `/data/catalogs`, `.../schemas`, `.../tables` e
  `/data/tables/{fullName}?sample=&warehouseId=` usam o **token OBO** do usuário (`X-Forwarded-Access-Token`), ou
  seja, só o que ele já pode ver. Sem token: 401 (em `dev`, usa o profile local). Erros: 403 `forbidden_data`,
  404, 502 `databricks_error`. Para a amostra, o warehouse é escolhido nesta ordem: o informado, o da área,
  `VS_DEFAULT_WAREHOUSE_ID`, o primeiro serverless visível.
- **Data-sources:** `PUT /projects/{id}/data-sources` confere com OBO que o usuário lê cada tabela, guarda o
  esquema e grava `config/data-sources.json` numa nova versão (`source=platform`). Esse arquivo é protegido
  para o agente. A mudança dispara a prévia.
- **Prévia (`preview/provisioner.py`):**
  - Cada versão nova (agente, restore, dados) cria um `Deployment(dev, pending)`. Pendentes antigos são
    descartados (debounce) e há um worker por projeto.
  - O worker exporta os arquivos de runtime para `VS_WORKSPACE_ROOT/<area>/<projeto>/dev/src` (sem
    `.github`, `terraform`, `skills`). Faz upload em paralelo e repete em 429.
  - Cria ou atualiza o app `<slug>-dev` (recurso `sql-warehouse` CAN_USE, `user_api_scopes: [sql]`), liga o app
    se estiver parado e dá CAN_USE aos membros da área.
  - Faz `apps deploy` SNAPSHOT, com até 3 tentativas em "Error installing packages" (o proxy npm preenche o
    cache sob demanda).
  - Status em linguagem de negócio em `Deployment.message`.
  - No startup, deploys órfãos voltam para a fila. Prévias sem uso há `VS_PREVIEW_IDLE_HOURS` (2 h) são
    desligadas, e arquivar o projeto também desliga a prévia.
- **Rotas:** `GET /projects/{id}/environments` (sempre dev, staging e prod; `not_deployed` se nunca publicado,
  `stopped` se parado), `GET /preview` (registra o uso) e `POST /preview` (202).
- **Simulação:** com `VS_SIMULATE_INTEGRATIONS`, a prévia fica pronta em `/api/_simulated-preview/{id}`.
- **Verificação real:** `scripts/preview_e2e.py --app-dir <app gerado>`.
- **Permissões do SP da plataforma:** CAN_USE no warehouse (para anexar `sql-warehouse` ao app de prévia;
  CAN_MANAGE não é necessário, validado pelo devops no T3 com SP não admin), CAN_QUERY no endpoint do modelo,
  CAN_CONNECT_AND_CREATE no Lakebase, criar apps e escrever em `VS_WORKSPACE_ROOT`. Nenhum grant de UC: dados
  sempre com OBO.
- **Preflight de OBO:** apps com `user_api_scopes` exigem `enable_obo_user_apps=true` no workspace. Sem ele, a
  criação dá 403 "user token passthrough…". Criar ou editar uma área com hosts de staging/prod confere o setting
  (o workspace da plataforma ou outro via OAuth M2M do SP; não verificável = segue) e responde 422 nos campos
  `stagingWorkspaceHost`/`prodWorkspaceHost`. `/health` tem `checks.oboApps`, e a prévia mostra a mensagem de
  negócio.
- **Pasta das prévias (D3):** `VS_WORKSPACE_ROOT`, com padrão no home do SP da plataforma
  (`/Workspace/Users/<DATABRICKS_CLIENT_ID>/vibe-studio`). Não use `/Workspace/Shared`, que herda `users: CAN_MANAGE`.
  No startup e no `/health` (cache de 10 min), a ACL da raiz é conferida: `users`/`account users` com acesso →
  `checks.workspaceRoot=error`, `status=degraded` e log de erro; sem permissão para ler a ACL → `skipped`.
- **Warehouse da área:** POST/PATCH `/areas` confere `defaultWarehouseId` (workspace da plataforma, com o SP) e
  `stagingWarehouseId`/`prodWarehouseId` (no host do ambiente, via M2M) com `warehouses.get`. Não encontrado → 422
  no campo. Sem credencial, sem acesso ou timeout → aceita com `warnings[]` `{code: warehouse_unverified, field}`
  (a validação final é o primeiro deploy, fail-closed). A Databricks responde "not authorized" também para ID
  inexistente, então sem permissão não vira 422 (§13.1). Host não verificável → `warnings[]` `host_unverified`.
- **Embed:** o app não envia `X-Frame-Options` nem CSP `frame-ancestors`, mas o cookie de sessão é
  `SameSite=None`, então o iframe depende de cookies de terceiros. A UI precisa do botão "Abrir em nova aba" (R1).

## GitHub (T5)

- **Cliente** (`github/client.py`): REST com `VS_GITHUB_AUTH=app` (JWT → token de instalação renovado) ou
  `token`. Erros viram `GitHubError`. `set_github_client(fake)` troca o cliente nos testes. No modo simulado
  usa o `FakeGitHub` (`github/fake.py`), um GitHub em memória com rulesets, CI e workflows automáticos.
- **Setup** (`github/setup.py`, §7.1), idempotente:
  1. `generate` do `VS_TEMPLATE_REPO`. Repo `owner/slug` já existente e gerado do nosso template é
     reaproveitado; um repo alheio dá `slug_taken`.
  2. Commit de personalização em `main`, com o trailer `Vibe-Studio-Setup`, que não se repete no retry.
     Altera `vibe.project.json`, `databricks.yml` (nome, `app_slug`, `warehouse_id`), `package.json`,
     `NOME_DO_APP`, `<title>` e o tema do `index.html`, `--brand-primary`, CODEOWNERS (`@OWNER/TECH-TEAM` →
     `Area.techReviewTeam` → `VS_TECH_REVIEW_TEAM` → `@owner`), `config/data-sources.json` e
     `terraform/vibe-studio.auto.tfvars.json` (`github_oidc_ids`, C5).
  3. Acesso de escrita para o time de revisão.
  4. Rulesets `vibe-studio-main` (bypass só em modo PR; checks `ci` + `promotion-source`, mais
     `protected-paths` quando reviews=0, mais `vibe-studio/business-approval` do App em modo app),
     `vibe-studio-release-creation` (C3c: só a plataforma cria `release/**`; em modo token o bypass é o papel
     admin, desvio registrado no log e no PR) e `vibe-studio-release`
     (`VS_RELEASE_REQUIRED_REVIEWS`, code owners; checks `ci`, e `protected-paths` quando reviews=0, todos
     com `integration_id=15368`).
  5. Environments `staging`/`prod` com branch policy e variáveis: `VS_APP_NAME`, `DATABRICKS_HOST` (da área ou
     da plataforma), `DATABRICKS_CLIENT_ID` (SP escolhido do pool `VS_STAGING|PROD_DEPLOY_CLIENT_IDS`, C5b) e
     `DATABRICKS_WAREHOUSE_ID`. A plataforma não grava `DATABRICKS_TOKEN_AUDIENCE`: quem grava é o
     `infra/scripts/publicar-credencial.sh` da TI, junto com `VS_DEPLOY_CREDENTIALS=ready`, porque a plataforma
     não tem papel de conta. `VS_PROJECT_ID` vai nas variáveis do repo; `SMOKE_TEST=false` e
     `PROTECTED_PATHS_ENFORCE=true` entram quando cabem.
  6. C8: secret scanning, push protection, Dependabot e aprovação de forks. Também cria a policy de Actions
     `vibe-studio-protected-paths`, que libera `pull_request_target` só para `protected-paths.yml` e
     `promotion-source.yml`. O GitHub bloqueia esse evento em repos públicos desde 02/12/2026; se a policy
     falhar, o setup falha.
  7. Validação do CODEOWNERS (placeholder ou `codeowners/errors` → falha).
  8. Importa `main` como v1.
- **Credencial de deploy por repo (C5b rev.):** a plataforma **não chama a API de conta**.
  - **Escolha do SP:** um por ambiente, nos pools `VS_STAGING_DEPLOY_CLIENT_IDS` e `VS_PROD_DEPLOY_CLIENT_IDS`
    (`applicationId[:idNumérico]`), pela contagem de projetos ativos no banco, com teto
    `VS_DEPLOY_PROJECTS_PER_SP` (padrão 18). O mesmo SP nos dois pools é recusado no startup. Pool cheio →
    `setup_failed` com `deploy_capacity`.
  - **O que é gravado:** `DATABRICKS_CLIENT_ID` e `VS_APP_NAME` nos Environments, `VS_PROJECT_ID` no repo e
    `Project.deploy_identities` com `pending=true` (`policyId` `vs-<installId>-<slug>-<stg|prod>`, subject
    numérico).
  - **Aviso:** `Journey.notices` traz `deploy_credentials_pending`, não bloqueante; o setup conclui.
  - **Liberação:** a TI roda `infra/scripts/publicar-credencial.sh` (account admin, fora da plataforma), que cria
    as policies e grava `VS_DEPLOY_CREDENTIALS=ready` nos Environments. O Syncer lê a variável e registra
    `deploy_credentials_ready`. Se o deploy de staging tinha falhado por falta de credencial, o Syncer o
    re-executa uma única vez.
  - **Falha por credencial:** com o marcador `VS_ERR_DEPLOY_CREDENTIAL` (anotação ou log do job), o projeto vai
    para `staging_failed` com "A TI ainda não liberou a credencial de publicação deste app".
    `POST /projects/{id}/staging/retry` (ação `retry_staging`) re-executa o deploy de staging; um run verde no
    mesmo sha leva a `in_business_review`.
  - **Para o script da TI:** `GET /projects?repo=owner/name` (exato, só ativos, visibilidade normal) e
    `Project.repo.id`/`ownerId`. A reconciliação de policies é do job da TI.
- **Erros de plano (R9):** `POST /projects` privado com plano `free` dá 422 `repoVisibility`, sem criar nada.
  Um 403 em rulesets ou environments dá `setup_failed` ("Sua conta GitHub não permite proteger repositórios
  privados…").
- **Publicar** (`github/publishing.py`, §7.4):
  1. Recusa mudanças em arquivos protegidos em relação a `release/vN` (409 `protected_path_changed`, C3b).
  2. Aplica `publish_requested` e registra o publicador (C4).
  3. Cria `release/vN` a partir de `main`, com retry enquanto o CI de `main` roda.
  4. Commit da árvore completa em `feature/vN` com os trailers `Vibe-Studio-Version`/`Co-authored-by`.
     Commits de terceiros na branch passam por merge de 3 vias (versão `github_sync`); se houver conflito,
     409 `git_conflict` e o projeto volta ao estado de origem.
  5. Abre ou reutiliza o PR `feature/vN → release/vN`.
- **Syncer** (`github/sync.py`): polling a cada `VS_SYNC_INTERVAL_SECONDS` e em `POST /sync`.
  - Review `CHANGES_REQUESTED` → `changes_requested`, com o comentário no chat.
  - Merge → `deploying_staging`; PR fechado → `building`.
  - Workflow `deploy-staging.yml`/`deploy-prod.yml` do commit de merge → `staging_deployed`/`prod_deployed`
    ou falha (`lastError` com o link do run).
- **Auditoria de `main` (C3c):** o Syncer segue o primeiro pai de `main` desde o último commit auditado. Commit
  que não é merge de PR `release→main` de release aprovada → Activity `governance_alert` + `lastError`
  "Alteração em produção sem aprovação do negócio", sem mudar o estado.
- **Aprovação** (§7.6): `POST /approvals` faz a segregação de funções (403 `segregation_of_duties`;
  `adminOverride` só para admin, com justificativa de no mínimo 10 caracteres após o strip, auditado). O flag só
  tem efeito quando há bloqueio de segregação (o admin publicou a release). Sem bloqueio, ele é ignorado: a
  aprovação é comum, o comentário é opcional e o registro fica com `adminOverride=false`. Não-admin com o flag →
  403. Reprovação exige comentário não vazio após o strip. Aprovado → operação `promote`: PR
  `release/vN → main` com comentário de auditoria e merge, aguardando os checks. Reprovado → `building` e
  ciclo N+1. `POST /promote/retry` reexecuta o `deploy-prod` que falhou.
- **Simulado:** `POST /api/_simulated-github/{projectId}/{approve|request_changes|merge|close|fail_next_staging|fail_next_prod}`
  faz o papel da TI/CI (só com `VS_SIMULATE_INTEGRATIONS`).
- **Verificação real:** `VS_GITHUB_TOKEN=$(gh auth token) uv run python scripts/github_e2e.py --owner <login> --merge`.

- **Interruptores de governança (D2):** a cada 10 min por projeto, o Syncer confere `is_template` do repo e,
  com `VS_RELEASE_REQUIRED_REVIEWS=0`, a variável `PROTECTED_PATHS_ENFORCE`. Desligado → `governance_alert`
  (um por transição; religado → `protection_updated` com `details.switch`). Só detecta, não reverte: a TI pode
  ter desligado numa manutenção.
- **Workflows de governança iguais ao template:** na mesma cadência de 10 min, o blob SHA em `main` de
  `ci.yml`, `protected-paths.yml`, `promotion-source.yml`, `deploy-staging.yml`, `deploy-prod.yml` e
  `.github/actions/databricks-deploy/action.yml` é comparado com o `main` de `VS_TEMPLATE_REPO` (cache de 10 min).
  Divergiu → `governance_alert` "Regras de proteção desatualizadas — peça à TI para atualizar pelo fluxo normal"
  com `details.files` (novo alerta só se a lista mudar); igualou → `protection_updated`. A personalização não
  toca em `.github/**`. Só detecta; o PR automático fica para a v1.1.

## Erros (RFC 7807, `application/problem+json`)

| status | `code` | quando |
|---|---|---|
| 401 | `unauthenticated` | Sem identidade (headers do proxy ausentes ou JWT do ALB inválido) |
| 403 | `forbidden_role` | Papel insuficiente na área |
| 403 | `segregation_of_duties` | A pessoa que aprova publicou algum commit da release (C4). Implementado em T5, na rota de aprovações |
| 404 | `not_found` | Recurso inexistente **ou não visível** para o usuário (não revela áreas de outras pessoas) |
| 409 | `invalid_transition` | Ação não permitida no estado atual (`detail` em linguagem de negócio, `state` no corpo) |
| 409 | `operation_in_progress` | Já existe uma operação ativa no projeto (`operationId` no corpo) |
| 409 | `slug_taken` | Identificador de área ou projeto já usado (os nomes de app são globais no workspace) |
| 409 | `concurrent_update` | O projeto mudou durante a requisição (lock otimista `row_version`) |
| 409 | `protected_path_changed` | Publicar com mudança em arquivo protegido em relação a `release/vN` (C3b) |
| 409 | `git_conflict` | O mesmo arquivo mudou no GitHub e no rascunho |
| 403 | `segregation_of_duties` | Quem aprova publicou commit da release (C4) |
| 409 | `github_plan` | Plano do GitHub não permite proteger o repo (R9) → `setup_failed` |
| 409/502 | `github_error` | Falha do GitHub (mensagem em linguagem de negócio) |
| 409 | `turn_in_progress` | Já existe um pedido ao assistente em andamento |
| 403 | `protected_path` | (interno, devolvido ao modelo) arquivo fora da allowlist |
| 422 | `invalid_path` | Caminho inválido em `files/content` (C7) |
| 403 | `forbidden_data` | O usuário não tem permissão no UC para a tabela, schema ou catálogo |
| 502 | `databricks_error` | Falha inesperada do Databricks |
| 503 | `llm_unavailable` | Assistente não configurado (`VS_LLM_ENDPOINT`) |
| 422 | `validation_error` | Corpo, query ou opções do template inválidos (`errors[].field` em camelCase) |
| 500 | `internal_error` | Erro inesperado (detalhe só no log, já redigido) |

`Operation.error` usa o mesmo formato. Uma operação interrompida por reinício termina com `code=interrupted`.

## Regras implementadas em T4

- Áreas: só `VS_PLATFORM_ADMINS` (separados por vírgula) criam áreas, e quem cria vira `admin`. Admins da
  plataforma são `admin` implícitos em todas as áreas. A área precisa manter pelo menos um `admin`.
- Projetos: `maker` ou `admin` da área criam. O slug é derivado do nome (sem acentos, ≤ 20 caracteres,
  começa por letra, recebe sufixo `-2`, `-3`... se já existir). Os nomes de app seguem `slug-dev`,
  `slug-stg` e `slug`. As opções são validadas contra o template e recebem os valores padrão.
- Arquivar: quem criou o projeto (`maker`) ou um `admin` da área. O projeto some das listas e passa a dar 404.
- Jornada: `publish_failed` volta ao estado de origem (`@origin`, guardado em
  `Project.state_before_publish`). Os efeitos `start_next_cycle`, `abandon_release` e `tag_release`
  (parte de banco) são aplicados aqui; a parte no GitHub fica em `effect_hooks` (T5). A data de conclusão
  de cada etapa vai em `stages[].completedAt`.
- `approve` vem desabilitado no `/journey` para quem está em `Release.publishers`, com `disabledReason`.
  Para um `admin` da área, o motivo menciona a aprovação excepcional com justificativa (`adminOverride`,
  validado em T5).
