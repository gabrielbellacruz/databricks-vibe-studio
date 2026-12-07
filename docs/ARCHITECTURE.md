# Databricks Vibe Studio — Arquitetura e Especificação

> Status: **v1 — consolidado após o E2E (T12)**. Dono: Tech Lead. Mudanças de contrato passam por PR com revisão do Tech Lead.
> Contratos executáveis: [`contracts/openapi.yaml`](../contracts/openapi.yaml) e
> [`contracts/state-machine.json`](../contracts/state-machine.json). **Se este documento e os contratos
> divergirem, os contratos valem.**

## 1. Visão geral

O Vibe Studio é uma plataforma web conversacional ("vibe coding") para que pessoas de negócio
(citizens de dados) criem **Databricks Apps** sem escrever código. A jornada tem 5 etapas em linguagem
de negócio:

| # | Etapa (UI)            | O que acontece tecnicamente                                                        |
|---|-----------------------|-------------------------------------------------------------------------------------|
| 1 | **Começar**           | Área + projeto criados; repositório GitHub gerado a partir do template padrão        |
| 2 | **Construir**         | Chat com o agente; arquivos gerados; preview no app `dev`; escolha de dados do UC    |
| 3 | **Revisão técnica**   | Publicar: commit + push em `feature/vN`, PR `feature/vN → release/vN` revisado por TI |
| 4 | **Validação do negócio** | Merge em `release/vN` → CI implanta em **staging**; negócio aprova ou pede ajustes |
| 5 | **No ar**             | Aprovação → PR `release/vN → main` mergeado → CI implanta em **prod**; tag `vN`      |

Princípios:

1. **GitHub é a fonte da verdade do código publicado**; o banco da plataforma guarda o rascunho
   (versões) e o estado da jornada.
2. **A plataforma não implanta staging/prod** — quem implanta é o CI do repositório (GitHub Actions +
   Databricks Asset Bundle). A plataforma só implanta o **preview (dev)**.
3. **Nada de segredos em repositório.** Credenciais ficam em Databricks Secrets / GitHub Environments /
   OIDC.
4. **Operações longas são assíncronas** (o proxy do Databricks Apps corta requisições em 120 s):
   toda ação longa retorna `202` + recurso consultável (`Operation` ou `Turn`).
5. **Linguagem de negócio na UI**, termos técnicos (PR, branch, bundle) só em detalhes expansíveis.

## 2. Stack (decisão — ADR-001)

| Camada                 | Escolha                                                                 | Motivo |
|------------------------|-------------------------------------------------------------------------|--------|
| Plataforma — backend   | **Python 3.11+, FastAPI, Pydantic v2, SQLAlchemy 2 + Alembic, httpx, databricks-sdk** | SDK Databricks maduro (Apps, Workspace, UC, Serving), loop de agente com tool-use simples, roda nativo em Databricks Apps (`uvicorn`) e em Docker |
| Plataforma — frontend  | **React 18 + Vite + TypeScript, TanStack Query, React Router, Tailwind + shadcn/ui (Radix)**, cliente tipado gerado por `openapi-typescript` + `openapi-fetch` | SPA estática servida pelo próprio FastAPI (um único app/porta) |
| Persistência           | **Postgres (Lakebase)** em produção; **SQLite** em dev/local/testes. Mesmo modelo SQLAlchemy; `VS_DATABASE_URL` | Filesystem do Databricks Apps é efêmero |
| LLM                    | **Claude via Databricks Model Serving** (Foundation Model API, endpoint configurável `VS_LLM_ENDPOINT`, recurso `serving-endpoint` CAN_QUERY). Provider alternativo: Anthropic API (`VS_LLM_PROVIDER=anthropic`) | Sem chave externa por padrão; governança e billing no Databricks |
| Git                    | **GitHub REST API** (Template generate, Git Data API para commits, Pulls, Actions, Branch protection). Auth: **GitHub App** (recomendado) ou **fine-grained PAT** (testes) | Commits sem `git` local (container efêmero) |
| App gerado (template)  | **Databricks AppKit** (Node/TypeScript + React) + Databricks Asset Bundle + Terraform + GitHub Actions | Padrão recomendado para Databricks Apps; type-safe SQL (`config/queries/*.obo.sql`, executadas com OBO) |
| CI → Databricks        | **GitHub OIDC → Databricks workload identity federation** (service principal com federation policy). Fallback: client id/secret do SP em *GitHub Environment secrets* | Sem segredo de longa duração |
| Testes                 | pytest + respx (API), vitest + Testing Library (web), Playwright (E2E/QA) | |
| Gerência de pacotes    | `uv` (Python), `npm` (web)                                              | |

Alternativa considerada: AppKit também para a plataforma (Node). Rejeitada para v1 porque o
provisionamento (Workspace import, Apps deploy, UC browse, grants) e o loop do agente ficam mais
simples com o Python SDK, e o time de backend é Python. Os apps **gerados** usam AppKit.

## 3. Componentes

```mermaid
flowchart LR
  subgraph Browser
    UI[Web SPA<br/>React/Vite<br/>stepper · chat · preview · arquivos · dados]
  end

  subgraph DBApp["Databricks App: vibe-studio (plataforma)"]
    API[FastAPI /api]
    AG[Agent Runner<br/>loop tool-use Claude]
    PV[Preview Provisioner]
    GH[GitHub Gateway]
    SY[Status Syncer<br/>poller PR / Actions / Apps]
    SM[Journey State Machine]
    DB[(Lakebase Postgres<br/>ou SQLite local)]
  end

  subgraph Databricks["Workspace Databricks"]
    FM[Model Serving<br/>Claude endpoint]
    UC[Unity Catalog<br/>+ SQL Warehouse]
    WS[Workspace Files<br/>/vibe-studio/projetos]
    DEV[App dev<br/>slug-dev]
    STG[App staging<br/>slug-stg]
    PRD[App prod<br/>slug]
  end

  subgraph GitHub
    TPL[Repo template<br/>vibe-studio-app-template]
    REPO[Repo do projeto<br/>main · release/vN · feature/vN]
    ACT[GitHub Actions<br/>CI · deploy staging/prod]
  end

  UI -- REST JSON / polling --> API
  API --> SM
  API --> AG
  AG --> FM
  AG -- schemas/amostras --> UC
  API -- browse UC (OBO) --> UC
  API --> DB
  AG --> DB
  PV -- import + apps deploy --> WS --> DEV
  GH -- generate --> TPL
  GH -- commits/PRs --> REPO
  REPO --> ACT
  ACT -- bundle deploy (OIDC) --> STG
  ACT -- bundle deploy (OIDC) --> PRD
  SY -- poll --> REPO
  SY -- poll --> ACT
  SY -- poll --> DEV
  SY -- poll --> STG
  SY -- poll --> PRD
  SY --> SM
```

| Componente | Módulo (backend) | Responsabilidade | Dono |
|---|---|---|---|
| Web SPA | `apps/web` | UI: shell, áreas/projetos, stepper, chat, preview (iframe/abrir em nova aba), árvore de arquivos (somente leitura), seletor de dados, revisão/aprovação | frontend |
| API | `vibe_studio.api` | Rotas REST do `openapi.yaml`, auth, validação, erros `application/problem+json` | backend |
| Journey State Machine | `vibe_studio.journey` | Aplica transições de `state-machine.json`; calcula o *view model* do stepper (`GET /journey`) | backend |
| Agent Runner | `vibe_studio.agent` | Executa *turns* em background: prompt de sistema = skills do repo + contexto de dados; ferramentas sobre o rascunho; gera nova `AppVersion` | backend |
| Preview Provisioner | `vibe_studio.preview` | Materializa a versão no Workspace e roda `apps deploy` do app `dev`; debounce (só a última versão) | backend |
| GitHub Gateway | `vibe_studio.github` | Gera repo do template, configura proteção/ambientes, cria branches, commits (Git Data API), PRs, merges, tags | backend |
| Status Syncer | `vibe_studio.sync` | Poll periódico (30 s, e sob demanda via `POST /sync`) de PRs, workflow runs e status dos apps; dispara eventos na state machine | backend |
| Databricks Gateway | `vibe_studio.databricks` | Clientes SDK: SP da plataforma e OBO do usuário; UC browse; warehouses; serving | backend |
| Repo template | `templates/app-template` → publicado como repo template no GitHub | Stack AppKit, skills do agente, estilo, testes, CI/CD, bundle (dev/staging/prod), Terraform | devops |
| Empacotamento | `infra/`, `app.yaml`, `databricks.yml`, `Dockerfile` | Instalar a plataforma em Databricks Apps (bundle) ou AWS (Docker) | devops |
| E2E / segurança | `tests/e2e` | Playwright + checklist de segurança | qa |
| Docs públicas | `docs/` (guia) | Instalação, configuração, guia do usuário | writer |

**Webhooks:** endpoints de um Databricks App exigem login OAuth, então webhooks do GitHub não chegam
diretamente. v1 usa **polling** (Status Syncer). Webhook fica como evolução para a instalação Docker/AWS.

## 4. Autenticação, identidade e permissões

### 4.1 Usuários da plataforma

| Modo (`VS_AUTH_MODE`) | Onde | Identidade |
|---|---|---|
| `databricks_apps` (padrão) | Databricks Apps | Headers injetados pelo proxy: `X-Forwarded-Email`, `X-Forwarded-User`, `X-Forwarded-Access-Token` (token OBO) |
| `alb_oidc` | AWS (ALB com OIDC) | JWT `X-Amzn-Oidc-Data` **com assinatura validada** (ES256, chave pública regional do ALB, `signer` = ARN do ALB configurado em `VS_ALB_ARN`, `exp`); nunca confiar só no header. O ALB é o único ingress (security group). Operações Databricks com o SP da plataforma |
| `dev` | local / testes | Usuário fixo `VS_DEV_USER` (nunca habilitar em produção; API recusa subir com `dev` se `DATABRICKS_APP_NAME` existir) |

Papéis por **área** (tabela `area_members`):

| Papel | Pode |
|---|---|
| `maker` | Criar projetos na área, conversar, escolher dados, publicar |
| `tech_reviewer` | Tudo de maker + ver detalhes técnicos; a revisão de código em si é feita no GitHub (branch protection) |
| `business_approver` | Aprovar/reprovar a versão em staging (etapa 4) |
| `admin` | Gerenciar área e membros; configurar workspace/catálogo da área |

O criador da área vira `admin`. Um mesmo usuário pode ter vários papéis, **mas há segregação de
funções na aprovação** (§4.4, C4). `VS_PLATFORM_ADMINS` (e-mails separados por vírgula) pode criar áreas.

### 4.2 Credenciais técnicas

| Credencial | Uso | Onde fica |
|---|---|---|
| SP da plataforma (auto-injetado no Databricks Apps: `DATABRICKS_CLIENT_ID/SECRET`) | Workspace import, deploy/gestão dos apps `dev`, chamada ao Model Serving, Lakebase | Injetado pela plataforma Databricks Apps |
| Token OBO do usuário (`X-Forwarded-Access-Token`, escopos `sql`, `catalog...`) | Navegar no UC e ler amostras **com a permissão do próprio usuário** | Somente em memória, por requisição; **nunca persistido nem enviado ao LLM** |
| GitHub App (app id + private key + installation id) ou PAT fine-grained | Gerar repos, commits, PRs, merges, proteção de branch | Databricks secret scope → recurso `secret` do app → env (`VS_GITHUB_*`) |
| SPs de deploy (pool por ambiente, compartilhados entre projetos — C5b) | GitHub Actions → `databricks bundle deploy` | Federation policy OIDC **por repo**, criada pela TI (script/job com account admin, fora da plataforma); fallback em GitHub Environment secrets |
| Identidade da TI para credenciais (account admin) | Criar/reconciliar federation policies dos SPs do pool (C5b) | **Fora da plataforma**: perfil local da TI ou job agendado isolado; nunca no app da plataforma |

Permissões mínimas do GitHub App: `Administration: write` (rulesets, environments e *event policy* de Actions do repo — esta última validada só com PAT; **a validar com GitHub App no T11/T12**),
`Contents: write`, `Pull requests: write`, `Actions: write` (re-executar `deploy-staging`/`deploy-prod`; com PAT: escopo `workflow`), `Workflows: write`, `Metadata: read`,
`Environments: write`, `Secrets: write` (só se usar fallback de segredo). Instalado na org/conta
definida por área (`Area.github_owner`).

Permissões dos SPs do pool de deploy (provisionadas pelo Terraform da instalação — T11; **confirmadas no T3 com SP real não-admin**):
atribuição `USER` aos workspaces de staging/prod com entitlements **`workspace_access` + `databricks_sql_access`** (sem eles a API
responde "This API is disabled for users without … entitlements"); criar Databricks Apps não exige permissão extra (o SP vira
*owner*/criador); **`CAN_USE`** no SQL warehouse basta para declarar o recurso `sql_warehouse` no app (`CAN_MANAGE` não é necessário);
nenhum grant de UC (apps leem com OBO — §4.3); sem papel de admin.
**SP da plataforma em workspaces de staging/prod diferentes do seu** (para validar warehouses e ler a URL dos apps — BUG-L): atribuição `USER` com `workspace_access` + `databricks_sql_access` e permissão **≥ `CAN_MONITOR`** nos warehouses da área (**mínimo não medido**: a mesma mensagem "not authorized to use or monitor" aparece também para ID inexistente, então ela não prova o nível; `CAN_MONITOR` é a escolha conservadora — no ambiente de teste o SP herdou `CAN_USE` do grupo `users`, padrão do warehouse serverless); sem admin.
Pré-requisitos **do workspace** (não do SP): autorização de usuário em apps habilitada (`enable_obo_user_apps = true`) e metastore UC atribuído.

### 4.3 Dados no app gerado

- Preview, staging e prod consultam o UC com **autorização do usuário (OBO, escopo `sql`)** por padrão
  no template: quem abre o app só vê o que já pode ver no UC. Isso evita conceder `SELECT` ao SP de
  cada app (citizens normalmente não podem conceder).
- Para apps que precisam ler com o SP (ex.: público amplo), o Terraform do template declara os grants
  e eles passam pela revisão técnica (etapa 3).

### 4.4 Controles de segurança obrigatórios

| # | Controle | Onde | Dono / teste |
|---|---|---|---|
| C1 | **O agente só grava em allowlist.** Um caminho é gravável apenas se casar com `vibe.project.json.agent.writable` **e** não casar com `protected`. `protected` sempre inclui `.github/**`, `CODEOWNERS`, `terraform/**`, `databricks.yml`, `app.yaml`, as **instruções do agente** (`AGENTS.md`, `CLAUDE.md`, `skills/**` — formam o prompt de sistema; alterá-las seria prompt injection persistente) e os arquivos **gerenciados pela plataforma** — `vibe.project.json` (governança/identidade, escrito só na criação do repo) e `config/data-sources.json` (escrito por `PUT /data-sources`) —, que o agente nunca escreve. A allowlist efetiva vem da **versão base do turn** (nunca do rascunho em edição) e da lista base fixa no backend; o arquivo do repo só pode **restringir**. Aplica-se também a `restore` e a imports `github_sync` (mudanças em `protected` vindas do GitHub são aceitas, pois já passaram por PR) | backend (T6), teste QA |
| C2 | **CODEOWNERS** no template: `.github/**`, `terraform/**`, `databricks.yml`, `app.yaml`, `vibe.project.json`, `CODEOWNERS`, `AGENTS.md`, `CLAUDE.md`, `skills/**` → time de TI; *require code owner review* nos rulesets de `release/**` e `main`. **Atenção:** o GitHub só aplica code owner review quando o ruleset exige ≥ 1 aprovação — em `main` (0 aprovações, C3) e em `release/**` com `VS_RELEASE_REQUIRED_REVIEWS=0` ele não tem efeito; nesses casos a defesa é o C3b (`protected-paths`). Validado no E2E: reviews=1 → `BLOCKED`, reviews=0 → `CLEAN` | devops (T2/T3) |
| C3 | **Rulesets — sem bypass nas regras de merge** (revisão após achado ALTO do QA: bypass do papel admin anulava C3c). Dois tipos de ruleset por repo: (a) **regras de PR/checks, SEM nenhum bypass actor** — `release/**`: PR obrigatório, `VS_RELEASE_REQUIRED_REVIEWS` reviews (padrão 1; 0 só em teste) + code owner review, checks `ci` (+ `protected-paths` quando reviews=0); `main`: PR obrigatório **com 0 aprovações exigidas** (a revisão de código ocorre no PR de feature e a aprovação do negócio na plataforma), checks `ci` + `promotion-source` (+ `protected-paths` quando reviews=0); ambos sem force-push/delete. Como os checks passam legitimamente num PR `release/vN → main` aprovado, **a plataforma mescla sem bypass**. (b) **regra de criação de `release/**`** em ruleset **separado**, cujo único bypass é a plataforma (GitHub App em produção; papel admin no E2E com PAT — desvio registrado); como o bypass é por ruleset, ele não afeta (a). **GitHub Environments `staging`/`prod`: `can_admins_bypass = false`** (senão um admin implantaria prod a partir de `feature/*`). Produção com App: opcional *restrict updates* em `main` num ruleset próprio com o App como único bypass | devops (T3), backend (T5), QA valida (R3) |
| C3b | **Check compensatório `protected-paths`** (obrigatório no ruleset de `release/**` quando `VS_RELEASE_REQUIRED_REVIEWS=0`, pois o GitHub **não aplica** *code owner review* com 0 aprovações — verificado por devops/QA): workflow `pull_request_target` que **não faz checkout do código do PR** (só lista os arquivos via API) e falha se o PR tocar caminhos do CODEOWNERS. Usar `pull_request` seria inútil: o PR poderia editar o próprio workflow. Requisitos do check: `permissions: {contents: read, pull-requests: read}`, sem secrets, sem interpolar `head.ref`/`title`/`body` em `run:` (injeção de expressão); paginação completa e **fail-closed** (erro de API ou > 3000 arquivos = falha); verifica `filename` **e** `previous_filename` (renomeações). **Todos os checks obrigatórios (`ci`, `protected-paths`) no ruleset com `integration_id = 15368` (GitHub Actions)** — sem isso, qualquer token com `statuses:write` (inclusive o da plataforma) forjaria um status `success`. **Repos públicos (desde 02/12/2026 — [GitHub Changelog](https://blog.github.com/changelog/2026-12-02-github-actions-will-block-pull-request-target-by-default-in-affected-public-repo/); privados/internos não afetados):** o GitHub bloqueia `pull_request_target` por padrão; na criação do repo o backend cria uma *event policy* de Actions do repo (`POST /repos/{owner}/{repo}/actions/policies`, regra `restrict_action_events`, `conditions.workflow_path.include`; validado no T12: sem policy → `startup_failure`; com policy → pass/fail corretos) liberando `pull_request_target` **somente** para `.github/workflows/protected-paths.yml` e `.github/workflows/promotion-source.yml` (C3c). Se a policy não for aplicada, o check nunca roda e o PR fica bloqueado (fail-closed); o backend trata a falha como `setup_failed`. Além disso, a plataforma recusa publicar (`409 code=protected_path_changed`) se o diff do rascunho contra `release/vN` tocar caminhos `protected` | devops (T3), backend (T5), QA |
| C3c | **Só `release/vN` entra em `main`** (achado do QA: sem isso um PR `feature/* → main` pularia staging e a aprovação do negócio). Camadas: (1) check obrigatório **`promotion-source`** no ruleset de `main` (`pull_request_target`, sem checkout, `integration_id = 15368`, fail-closed): passa só se `head.ref` casar `^release/v\d+$`, o head for do mesmo repo **e** o **run mais recente** (por `created_at`; a `conclusion` de um run já reflete o último *re-run*) do workflow `.github/workflows/deploy-staging.yml` com `event = push` (ignora `workflow_dispatch`), `head_branch` = `head.ref` e `head_sha` = `head.sha` do PR tiver **`conclusion = success`** (`GET /repos/{r}/actions/workflows/deploy-staging.yml/runs?head_sha=…&event=push`, com paginação completa; nenhum run ou erro de API = falha). O sinal é o **run**, não o deployment: runs só são criados pelo GitHub Actions, já *deployment statuses* (`performed_via_github_app = null`) podem ser postados por qualquer token com `repo` (achado do QA). O deployment `staging` (`performed_via_github_app.id = 15368`, criado automaticamente pelo `environment: staging`; o `creator` é o ator humano) é só conferência adicional; os workflows não precisam de `deployments:write` — garante que o que vai para prod é exatamente o que o negócio validou em staging; (1b) ruleset em `refs/heads/release/**` com regra **`creation`** restrita: só a plataforma cria `release/*` (bypass = GitHub App em produção; no E2E com PAT, papel *admin* do repo — **desvio registrado**), senão quem tem write criaria `release/v99` a partir de uma feature; (2) `protected-paths` também obrigatório em `main` quando `VS_RELEASE_REQUIRED_REVIEWS=0`; (3) `deploy-prod` só implanta commit vindo de PR `release/vN → main` (já no template); (4) o Status Syncer compara os commits de `main` com as releases aprovadas: commit sem `Approval` aprovada → `Activity` `governance_alert` e `Journey.lastError` ("Alteração em produção sem aprovação do negócio"), sem promover estado; (5) com GitHub App em produção, recomenda-se também a regra *restrict updates* em `main` com o App como único bypass (só ele mescla) e um status `vibe-studio/business-approval` publicado pela plataforma no `head.sha` ao aprovar, exigido no ruleset de `main` com `integration_id` = ID do GitHub App da plataforma (inviável no E2E com PAT) | devops (T3), backend (T5), QA |
| C4 | **Segregação de funções:** quem aprova (etapa 4) não pode ser quem publicou nenhum commit da release (`publish` da `Release` vN). A API recusa com `403 code=segregation_of_duties`. Exceção: `admin` da área com `adminOverride=true` + comentário obrigatório; registrado em `Activity`/`Approval` e no PR | backend (T5), frontend mostra motivo (`disabledReason`) |
| C5 | **OIDC de deploy restrito:** federation policy do SP de deploy de prod com `subject = repo:<owner>/<repo>:environment:prod`; staging com `:environment:staging`. **Repos criados após 15/07/2026 usam subject com IDs numéricos:** `repo:<owner>@<owner_id>/<repo>@<repo_id>:environment:prod` — o backend grava `owner.id`/`id` em `github_oidc_ids` do Terraform do template e em `Project.repo` (`id`/`ownerId`); o script da TI (C5b) usa esses IDs. GitHub Environment `prod` com *deployment branch policy* = `main` apenas; `staging` = `release/*` | devops (T2/T3) |
| C5b | **Federation policy por repo, criada pela TI — a plataforma não tem permissão de conta** (revisão após fato empírico: list/create de federation policies exige **account admin**; `servicePrincipal.manager` não basta — ReqId `1ef1670b-…`). Dar account admin à plataforma foi **rejeitado** (comprometer a plataforma = comprometer a conta). Desenho: (1) **Plataforma (setup):** escolhe um SP do pool por ambiente (`VS_STAGING_DEPLOY_CLIENT_IDS`, `VS_PROD_DEPLOY_CLIENT_IDS`) pela contagem de projetos no próprio banco (teto `VS_DEPLOY_PROJECTS_PER_SP`, padrão 18 < limite de 20 policies/SP); grava `DATABRICKS_CLIENT_ID` e `VS_APP_NAME` nos GitHub Environments, `VS_PROJECT_ID` como variável do repo e os topics `vibe-studio`/`vibe-studio-<VS_INSTALLATION_ID>`; `Project.deploy_identities` fica `pending=true` (`Activity deploy_credentials_pending` + aviso em `Journey.notices`: "Aguardando a equipe de tecnologia liberar a publicação deste projeto"); **o setup conclui** (a credencial só é necessária no deploy de staging, etapa 4). Pool cheio → `setup_failed` `deploy_capacity`. **Nenhuma chamada à API de conta.** (2) **TI — `infra/scripts/publicar-credencial.sh <owner/repo>`** (perfil de account admin, idempotente): lê IDs numéricos e `DATABRICKS_CLIENT_ID` de cada Environment e cria as policies (`policy_id` = `vs-<installId>-<slug>-<stg|prod>`; `oidc_policy` = issuer `https://token.actions.githubusercontent.com`, audience = account id, subject do C5; description `vibe-studio:<installId>:<VS_PROJECT_ID>`) e então grava em cada Environment `DATABRICKS_TOKEN_AUDIENCE` (= account id, usado pelo login OIDC do bundle) e a marca **`VS_DEPLOY_CREDENTIALS=ready`**; o Syncer lê essa variável pelo GitHub, limpa o pendente e registra `Activity deploy_credentials_ready` (a marca é só UX — o controle continua sendo o deploy fail-closed). O mesmo código como **job agendado opcional da TI** (criação/remoção automática: documentada, **não implementada na v1**; existe o **reconciliador de detecção** `infra/monitoring/reconciliar_federation.py`, que exige identidade de account admin) (identidade de account admin isolada, fora da plataforma) processa todos os repos com o topic da instalação — automatiza o self-service — e faz a **reconciliação** (remove marcadas de repos arquivados/inexistentes, ≤ 5/ciclo, no-op se a leitura falhar; subject divergente → alerta, sem apagar). (3) **Sem credencial:** `deploy-staging` falha com o marcador `VS_ERR_DEPLOY_CREDENTIAL`; o Syncer leva a `staging_failed` com "A TI ainda não liberou a credencial de publicação deste app"; **depois de rodar o script, ninguém precisa ir ao GitHub:** se o deploy de staging ainda não aconteceu, nada a fazer; se já falhou por falta de credencial, o Syncer vê `VS_DEPLOY_CREDENTIALS=ready` e **re-executa o run automaticamente uma vez**; também há a ação **"Tentar instalar no teste de novo"** (`POST /projects/{id}/staging/retry`, estado `staging_failed`). Run bem-sucedido do mesmo sha → `in_business_review`. **Regras do script (revisão do QA):** pools **separados** `--pool-staging` e `--pool-prod` (`<applicationId>:<id numérico do SP na conta>`, o id numérico é o que a API de federation policies usa), validados por ambiente; recusa SP presente nos dois pools ou Environment `staging` apontando para SP de prod (senão um workflow de `release/*` autenticaria como prod antes da aprovação); `--allowed-owners` (os `Area.githubOwner` da instalação) e o `repoId` precisam conferir com a plataforma (`GET /api/projects?repo=<owner>/<name>` → `repo.id`) — topic e variáveis sozinhos **não** provam pertencimento (qualquer admin de repo pode pô-los); o job agendado busca o topic só dentro dos owners permitidos (`topic:… user:/org:`); a escolha do formato de subject (numérico para repos criados após 15/07/2026, via `created_at`) falha fechada se errar. **Anti-sobrescrita (R10):** workflows de deploy recusam se o app do bundle ≠ `vars.VS_APP_NAME`; slugs únicos na instalação. **Evolução:** modo `per_owner` (sub OIDC customizado por `repository_owner_id` + 1 policy fixa por SP, sem limite de 20 e sem admin em runtime) **só com org GitHub dedicada** ao Vibe Studio — não implementado na v1 | backend (T5), devops (T11), QA |
| C6 | **Sigilo do token OBO e segredos:** só em memória por requisição; filtro de redação em logs, mensagens de erro, `Activity`, `TurnEvent` e prompts (headers `Authorization`, `X-Forwarded-Access-Token`, padrões `dapi…`, `ghp_…`, `ghs_…`, `-----BEGIN`) | backend (T4), QA testa |
| C7 | **Caminhos de arquivo:** `path` normalizado (POSIX, relativo); recusar `..`, absolutos, `\`, bytes nulos, symlinks e caminhos fora da versão → `422 code=invalid_path`. Vale para a API de arquivos e para as ferramentas do agente | backend (T4/T6) |
| C8 | **Repos gerados:** secret scanning + push protection habilitados (quando disponível no plano da conta); **Dependabot alerts sim, PRs automáticos não** (*version updates* desligados no template — PR #14 — porque PRs para `main` nunca passam no `promotion-source`; *security updates* também abririam PR para `main`). Correções de dependência entram pelo fluxo normal (pedido no chat ou PR da TI em `feature/*` → `release/*`); atualizações de base ficam no template | backend (T5) na criação do repo |
| C9 | **Prompt injection:** conteúdo de tabelas/amostras e comentários de PR entram no prompt como dado delimitado (`<data>`), nunca como instrução; o agente não tem ferramenta de rede, shell nem acesso a segredos; C1 limita o impacto | backend (T6) |

## 5. Modelo de domínio

```mermaid
erDiagram
  AREA ||--o{ AREA_MEMBER : tem
  AREA ||--o{ PROJECT : contem
  PROJECT ||--o{ DATA_SOURCE : usa
  PROJECT ||--|| CONVERSATION : tem
  CONVERSATION ||--o{ MESSAGE : contem
  PROJECT ||--o{ TURN : executa
  TURN ||--o{ TURN_EVENT : emite
  TURN |o--o| APP_VERSION : produz
  PROJECT ||--o{ APP_VERSION : versiona
  APP_VERSION ||--o{ VERSION_FILE : contem
  VERSION_FILE }o--|| FILE_BLOB : aponta
  PROJECT ||--o{ RELEASE : ciclo
  RELEASE ||--o{ PULL_REQUEST : tem
  RELEASE ||--o{ APPROVAL : recebe
  PROJECT ||--o{ DEPLOYMENT : implanta
  PROJECT ||--o{ OPERATION : dispara
  PROJECT ||--o{ ACTIVITY : registra
```

| Entidade | Campos principais | Observações |
|---|---|---|
| **Area** | `id, name, slug, description, github_owner, tech_review_team?, staging_workspace_host?, prod_workspace_host?, staging_warehouse_id?, prod_warehouse_id?, default_catalog, default_schema, default_warehouse_id, created_by, created_at` | Unidade organizacional (ex.: "Financeiro"). Define org GitHub e defaults do Databricks |
| **AreaMember** | `area_id, user_email, roles[]` | |
| **Project** | `id, area_id, name, slug, description, template_id, options{style, database, ...}, repo{id,owner_id,owner,name,url,default_branch}, app_names{dev,staging,prod}, deploy_identities{staging,prod,pending}, state, state_before_publish?, protection_version, current_release_number, draft_version_id, published_version_id?, created_by, created_at, updated_at` | `slug` ≤ 20 chars, `[a-z0-9-]`, **único na instalação** (nomes de app: `slug-dev`, `slug-stg`, `slug` ≤ 26). `state` ∈ estados da §6 |
| **DataSource** | `id, project_id, table_full_name, warehouse_id, columns_snapshot, added_by` | Tabelas UC escolhidas; espelhadas em `config/data-sources.json` (nova `AppVersion` com `source=platform`) e usadas pelo agente em `config/queries` |
| **Conversation / Message** | `message{id, project_id, role(user/assistant/system), content(markdown), turn_id?, created_at, author}` | 1 conversa por projeto (v1) |
| **Turn** | `id, project_id, user_message_id, status(queued/running/succeeded/failed/cancelled), base_version_id, result_version_id?, error?, started_at, finished_at` | Uma execução do agente. **No máximo 1 turn ativo por projeto** (409 se houver) |
| **TurnEvent** | `turn_id, seq, type, data, at` | Tipos: `status`, `assistant_delta`, `assistant_message`, `tool_call`, `file_changed`, `version_created`, `preview_status`, `error`, `done`. Consumido por polling com cursor `after=seq` |
| **AppVersion** | `id, project_id, number, parent_id?, source(template/agent/restore/github_sync/platform), summary (negócio), created_by, created_at, commit_sha?` | Snapshot **completo** do repositório. v1 = import do repo recém-gerado |
| **VersionFile / FileBlob** | `version_id, path, blob_sha, size` / `sha256, content(bytes)` | Armazenamento endereçado por conteúdo (dedupe). Limite 1 MB por arquivo, 10 MB por versão; binários > limite recusados |
| **Release** | `id, project_id, number N, feature_branch "feature/vN", release_branch "release/vN", state(open/in_staging/approved/live/abandoned), version_id` | Um ciclo de publicação |
| **PullRequest** | `id, release_id, kind(feature_to_release / release_to_main), number, url, head, base, state(open/merged/closed), review_state(pending/approved/changes_requested), checks_state(pending/success/failure), head_sha` | Espelho do GitHub atualizado pelo Syncer |
| **Approval** | `id, release_id, decision(approved/rejected), comment, approver_email, admin_override, at` | Aprovação do negócio (etapa 4) |
| **Deployment** | `id, project_id, environment(dev/staging/prod), version_id?, commit_sha?, status(not_deployed/pending/deploying/ready/failed/stopped), url?, workflow_run_url?, message?, started_at, finished_at` | `dev` = feito pela plataforma; `staging/prod` = observado do GitHub Actions/Apps |
| **Operation** | `id, project_id?, kind(create_project/retry_setup/publish/promote/retry_promotion/retry_staging/sync), status(pending/running/succeeded/failed), progress(0-100), step(texto negócio), result?, error?` | Para ações longas (202) |
| **Activity** | `id, project_id, at, actor, kind, title (negócio), details?` | Linha do tempo para a UI e auditoria |

## 6. Máquina de estados da jornada (5 etapas)

Fonte executável: [`contracts/state-machine.json`](../contracts/state-machine.json) (estados, etapa de
cada estado, textos pt-BR de "o que fazer agora" e "próximos passos", ações permitidas por papel,
transições). Backend aplica; frontend renderiza o `GET /api/projects/{id}/journey` (não recalcula regras).

```mermaid
stateDiagram-v2
  [*] --> creating_repo: criar projeto
  creating_repo --> setup_failed: erro GitHub
  setup_failed --> creating_repo: tentar novamente
  creating_repo --> building: repo pronto (v1 importada)

  building --> publishing: publicar
  publishing --> building: erro ao publicar (volta ao estado de origem*)
  publishing --> in_tech_review: PR feature/vN→release/vN aberto

  in_tech_review --> changes_requested: TI pede ajustes
  changes_requested --> publishing: publicar ajustes (mesmo PR)
  in_tech_review --> publishing: republicar (atualiza o PR)
  in_tech_review --> deploying_staging: PR mergeado em release/vN
  changes_requested --> deploying_staging: PR mergeado
  in_tech_review --> building: PR fechado sem merge

  deploying_staging --> staging_failed: CI falhou
  staging_failed --> publishing: publicar correção
  staging_failed --> deploying_staging: tentar instalar no teste de novo
  staging_failed --> in_business_review: re-run verde do mesmo sha
  deploying_staging --> in_business_review: staging no ar

  in_business_review --> building: negócio pede ajustes (novo ciclo vN+1 em cima de release)
  in_business_review --> promoting: negócio aprova

  promoting --> deploying_prod: PR release/vN→main mergeado
  promoting --> in_business_review: erro ao promover
  deploying_prod --> prod_failed: CI falhou
  prod_failed --> deploying_prod: tentar novamente (re-run do workflow)
  deploying_prod --> live: prod no ar (tag vN)

  live --> building: nova alteração (ciclo vN+1)
```

Mapeamento estado → etapa do stepper:

| Etapa | Estados | Status da etapa |
|---|---|---|
| 1 Começar | `creating_repo`, `setup_failed` | `current` / `error` |
| 2 Construir | `building`, `publishing`, `changes_requested` | `current` (`changes_requested` mostra o pedido da TI) |
| 3 Revisão técnica | `in_tech_review` | `current` (aguardando outra pessoa) |
| 4 Validação do negócio | `deploying_staging`, `staging_failed`, `in_business_review`, `promoting` | `current` / `error` |
| 5 No ar | `deploying_prod`, `prod_failed`, `live` | `current` / `error` / `done` |

Regras:

- Etapas anteriores à atual = `done`; posteriores = `upcoming`. Em `live`, todas `done`.
- Em `live`, o app de prod segue no ar enquanto um novo ciclo é construído (o estado volta a `building`
  com `current_release_number = N+1`; o stepper mostra "Versão N no ar" como selo).
- **Ajustes pedidos pelo negócio (rejeição em staging):** `release/vN` é abandonada
  (`Release.state=abandoned`, PR de promoção não é criado); o próximo ciclo `vN+1` parte de `main` e
  o rascunho atual (que já contém as mudanças de vN) — nada se perde.
- `changes_requested` é detectado quando a revisão mais recente do PR é `CHANGES_REQUESTED`; o comentário
  do revisor é mostrado no chat como mensagem de sistema para o agente/usuário agir.
- **\*Erro ao publicar volta ao estado de origem** (`to: "@origin"`): `publishing` pode nascer de `building`,
  `changes_requested`, `in_tech_review` ou `staging_failed`; o backend guarda `state_before_publish` e, em
  `publish_failed`, restaura esse estado (assim um PR já aberto continua sendo acompanhado pelo Syncer).
- O Syncer é idempotente: aplica um evento só se o estado atual aceitar a transição.

## 7. Fluxos principais

### 7.1 Criar projeto (etapa 1)

1. `POST /api/projects` → valida slug/área/papel → cria `Project(state=creating_repo)` + `Operation` → `202`.
   **Pré-checagem (R9):** se a visibilidade for `private`, a API consulta o plano do owner (`GET /orgs/{owner}` ou
   `GET /users/{owner}`/`GET /user` → `plan.name`). Plano `free` → `422` `field=repoVisibility` ("Sua conta GitHub não
   permite proteger repositórios privados…"), **sem criar nada**. Plano desconhecido (sem permissão de leitura) → segue.
2. Background: `POST /repos/{tpl_owner}/{tpl_repo}/generate` (owner = `Area.github_owner`, visibilidade = `repoVisibility` ou `VS_DEFAULT_REPO_VISIBILITY`).
3. Aguarda o repo ficar disponível e personaliza (commit inicial direto em `main`, **antes** dos rulesets — depois
   deles ninguém faz push direto em `main`): defaults das variáveis do bundle (`app_slug`, `warehouse_id`,
   `app_users_group`), `README`, valores de `vibe.project.json` (§9; escrito **só aqui**), `config/data-sources.json` inicial, `github_oidc_ids` do Terraform (C5).
   O host de cada ambiente vai como variável `DATABRICKS_HOST` dos GitHub Environments `staging`/`prod`
   (a partir de `Area.stagingWorkspaceHost`/`prodWorkspaceHost`; padrão = workspace da plataforma), e `DATABRICKS_WAREHOUSE_ID` a partir de
   `Area.stagingWarehouseId`/`prodWarehouseId`. Se o host do ambiente ≠ workspace da plataforma e não houver warehouse da área para ele, a variável **não** é
   gravada e o deploy daquele ambiente **falha** com erro claro. No workspace da plataforma o backend sempre grava a variável (warehouse da área →
   `VS_DEFAULT_WAREHOUSE_ID`). Os workflows **nunca** usam `config/data-sources.json` como fallback (template PR #11). Premissa: os workspaces de staging/prod compartilham o metastore UC (mesmos nomes de tabela); metastores diferentes estão fora do escopo da v1.
   No `CODEOWNERS`, substitui todas as ocorrências do placeholder `@OWNER/TECH-TEAM` pelo dono da revisão técnica:
   `Area.techReviewTeam` → `VS_TECH_REVIEW_TEAM` → `@<github_owner>` (este último só se o owner for usuário; se for
   organização, um dos dois primeiros é obrigatório e a criação/edição da área retorna `422` sem ele). O time precisa
   ter acesso de escrita ao repo (o backend concede ao criar).
4. Só então aplica a governança (`protection_version` atual; o Syncer reaplica de forma idempotente em repos antigos e
   registra `Activity protection_updated` com antes/depois): os 3 rulesets do C3 (`vibe-studio-main`, `vibe-studio-release`,
   `vibe-studio-release-creation`), environments `staging`/`prod` com branch policy (C5) e `can_admins_bypass=false`, *event policy*
   de Actions (C3b), secret scanning/push protection, Dependabot alerts ligados e *automated security fixes* desligados (C8), topics
   e variáveis (`DATABRICKS_HOST`, `DATABRICKS_WAREHOUSE_ID`, `DATABRICKS_CLIENT_ID`, `VS_APP_NAME`; `VS_PROJECT_ID` no repo); as
   identidades de deploy ficam pendentes até a TI rodar o script (C5b). Se a API recusar qualquer item (ex.: plano Free com repo
   privado — R9), a operação falha e o projeto vai para `setup_failed`: o repo é mantido (a plataforma não pede permissão de apagar
   repos), **nunca é usado sem proteção**, e `retry_setup` o reaproveita (idempotente por `owner/slug`; a personalização não
   recommita).
5. Importa a árvore de `main` como `AppVersion v1 (source=template)`; `state=building`.
6. Dispara o primeiro preview (§7.3).

### 7.2 Turn do agente (etapa 2)

```mermaid
sequenceDiagram
  participant U as Usuário (UI)
  participant A as API
  participant R as Agent Runner
  participant L as Claude (Model Serving)
  participant P as Preview
  U->>A: POST /projects/{id}/messages {text}
  A-->>U: 202 {message, turn(status=queued)}
  A->>R: enfileira turn
  loop até concluir (máx. 25 rodadas modelo→ferramentas, teto de 100 chamadas)
    R->>L: mensagens + ferramentas
    L-->>R: texto e/ou tool_use
    R->>R: executa ferramenta no rascunho (workspace de arquivos em memória)
    R-->>A: TurnEvent (assistant_delta, tool_call, file_changed)
  end
  R->>A: cria AppVersion N+1 (se houve mudança) + resumo em linguagem de negócio
  R->>P: solicitar preview(versão N+1)
  U->>A: GET /turns/{turnId}/events?after=seq (polling 1 s)
```

Ferramentas do agente (contrato interno backend; não expostas na API pública):

| Ferramenta | Efeito |
|---|---|
| `list_files(glob?)`, `read_file(path)` | Lê o rascunho (versão base do turn) |
| `write_file(path, content)`, `delete_file(path)` | Altera o rascunho **somente em caminhos da allowlist** (§4.4 C1, C7); tentativa fora dela retorna erro à ferramenta e gera `TurnEvent` `tool_call` com `status=failed` |
| `list_data_sources()`, `describe_table(full_name)` | Esquemas das tabelas escolhidas (cache `columns_snapshot`) |
| `sample_table(full_name, limit≤20)` | Amostra via warehouse com **token OBO** do usuário que iniciou o turn (somente se ainda válido; senão usa só o schema) |
| `add_query(name, sql)` | Cria `config/queries/<name>.obo.sql` (só `SELECT`, valida com `EXPLAIN`) e atualiza os tipos em `shared/appkit-types/analytics.d.ts` a partir do schema do resultado (o CI depende desses tipos) |
| `run_checks()` | Validações rápidas: JSON/YAML parse, lint básico de TS, nomes de queries |
| `finish(summary)` | Encerra o turn com resumo para o usuário |

Prompt de sistema = `AGENTS.md` + `skills/**/SKILL.md` do repositório do projeto (definidos no template)
+ dados escolhidos + regras de segurança (nunca incluir segredos, nunca acessar rede externa).
O token OBO e segredos **nunca** entram no contexto do modelo.

### 7.3 Preview (dev)

1. Ao surgir uma nova versão, `Deployment(env=dev, status=pending)` é criado; se já houver um em andamento,
   o pendente é substituído (debounce — só a última versão).
2. Export da versão para `<VS_WORKSPACE_ROOT>/<area-slug>/<project-slug>/dev/src` (Workspace import; raiz no home do SP da plataforma — D3).
3. `apps create` (se não existir; nome `<slug>-dev`, recursos: warehouse da área, `user_api_scopes: [sql]`) e
   `apps deploy --source-code-path`.
4. Syncer acompanha até `RUNNING` → `status=ready`, `url` preenchida.
5. UI mostra o app em `iframe`; se o navegador bloquear o embed (cookies de terceiros/CSP do Databricks
   Apps), mostra o botão **"Abrir o app em nova aba"** (requisito: nunca depender só do iframe).

Tempo esperado: 1–3 min por deploy. A UI mostra a etapa atual do preview em linguagem de negócio
("Preparando seu app…", "Quase lá…").

### 7.4 Publicar (etapa 2 → 3)

1. `POST /api/projects/{id}/publish {summary?}` → `202 Operation(kind=publish)`; `state=publishing`.
2. Recusa com `409 protected_path_changed` se o diff do rascunho contra `release/vN` tocar caminhos `protected` (C3b). Se não
   houver `Release` aberta: `N = current_release_number`; cria `release/vN` a partir de `main` (só a plataforma pode — C3c).
3. Cria/atualiza `feature/vN`: commit via Git Data API com a **árvore completa** do rascunho
   (blobs → tree → commit com parent = head atual de `feature/vN` ou `release/vN`) → update ref.
   Mensagem: resumo de negócio + `Vibe-Studio-Version: <n>` + `Co-authored-by` do usuário.
4. **Proteção contra sobrescrita:** se `feature/vN` tiver commits que não vieram da plataforma
   (ex.: TI corrigiu algo direto), a plataforma primeiro importa a árvore da branch como nova versão
   (`source=github_sync`), aplica as mudanças do rascunho por arquivo e só então faz o push; se o mesmo
   arquivo mudou dos dois lados, a operação falha com `409 git_conflict` (com `paths[]`) e explica na UI.
5. Abre (ou reutiliza) PR `feature/vN → release/vN` com descrição gerada (o que mudou em linguagem de negócio,
   tabelas usadas, checklist de revisão técnica). `state=in_tech_review`.

### 7.5 Revisão técnica → staging (etapa 3 → 4)

- Revisor da TI revisa no GitHub (ruleset exige `VS_RELEASE_REQUIRED_REVIEWS` aprovações + code owner review + checks
  `ci`/`protected-paths`).
- Syncer detecta merge → `state=deploying_staging`; workflow `deploy-staging` (push em `release/**`)
  roda `databricks bundle deploy -t staging` + `bundle run` do app.
- `deploy-staging` ignora o evento de **criação** da branch `release/vN` (a plataforma a cria a partir de `main`
  na primeira publicação); só implanta em pushes com mudança (merge do PR de feature).
- Syncer lê o workflow run (`head_sha` do merge): sucesso → `in_business_review` com URL de staging;
  falha → `staging_failed` (falta de credencial de deploy é reconhecida pelo marcador `VS_ERR_DEPLOY_CREDENTIAL` — C5b).

### 7.6 Aprovação do negócio → prod (etapa 4 → 5)

1. `POST /api/projects/{id}/approvals {decision, comment, adminOverride?}` (papel `business_approver`,
   respeitando a segregação de funções — §4.4 C4).
2. `approved` → `promoting`: a plataforma abre PR `release/vN → main` ("Release vN") e o mescla **sem bypass**: o ruleset de
   `main` exige 0 aprovações e os checks `ci` + `promotion-source` (+ `protected-paths` quando reviews=0), que passam
   legitimamente porque o head é `release/vN` com staging verde no mesmo sha (§4.4 C3/C3c); a revisão humana do código já ocorreu
   no PR de feature; não há push direto em `main`. A aprovação fica registrada em `Approval` + comentário no PR
   (auditoria).
3. Merge → `deploying_prod`; workflow `deploy-prod` (push em `main`, GitHub Environment `prod`) →
   `bundle deploy -t prod`. O workflow **só implanta se o commit em `main` veio de um PR `release/vN → main`**
   e ele mesmo cria a tag `vN` (a plataforma não cria a tag; o efeito `tag_release` = confirmar que a tag existe).
   Sucesso → `Release.state=live`, `state=live`.
4. `rejected` → comentário vira mensagem no chat; `state=building`, ciclo N+1 (§6).

## 8. Contratos da API (resumo)

Base: `/api`. JSON, `camelCase`. IDs = string (UUID v7). Datas ISO-8601 UTC. Erros RFC 7807
(`application/problem+json` com `type, title, status, detail, code`). Paginação por cursor
(`?cursor=&limit=`, resposta `{items, nextCursor}`). Detalhe completo em `contracts/openapi.yaml`.

| Grupo | Endpoints |
|---|---|
| Sistema | `GET /health`, `GET /me`, `GET /config` (features e limites para a UI) |
| Áreas | `GET/POST /areas`, `GET/PATCH/DELETE /areas/{areaId}` (DELETE só admin da plataforma e sem projetos ativos — `409 area_not_empty`; *soft delete*: a área some das listas e não aceita projetos, mas fica para a auditoria dos projetos arquivados e o slug não é reutilizado), `GET/PUT /areas/{areaId}/members` |
| Templates | `GET /templates` (opções do template: estilo, banco, etc.) |
| Projetos | `GET/POST /projects`, `GET/PATCH/DELETE /projects/{projectId}`, `POST /projects/{projectId}/retry-setup`, `GET /projects/{projectId}/journey`, `GET /projects/{projectId}/activity` |
| Conversa | `GET/POST /projects/{projectId}/messages`, `GET /projects/{projectId}/turns/{turnId}`, `GET /projects/{projectId}/turns/{turnId}/events?after=`, `POST /projects/{projectId}/turns/{turnId}/cancel` |
| Arquivos/versões | `GET /projects/{projectId}/versions`, `GET /projects/{projectId}/versions/{versionId}/files`, `GET /projects/{projectId}/versions/{versionId}/files/content?path=`, `GET /projects/{projectId}/versions/{versionId}/diff?against=`, `POST /projects/{projectId}/versions/{versionId}/restore` (`versionId` aceita `draft`) |
| Preview/ambientes | `GET /projects/{projectId}/environments`, `GET/POST /projects/{projectId}/preview` |
| Dados | `GET /data/warehouses`, `GET /data/catalogs`, `GET /data/catalogs/{catalog}/schemas`, `GET /data/catalogs/{catalog}/schemas/{schema}/tables`, `GET /data/tables/{fullName}`, `GET/PUT /projects/{projectId}/data-sources` |
| Publicação | `POST /projects/{projectId}/publish`, `POST /projects/{projectId}/staging/retry`, `GET /projects/{projectId}/releases`, `GET /projects/{projectId}/pull-requests`, `GET/POST /projects/{projectId}/approvals`, `POST /projects/{projectId}/promote/retry`, `POST /projects/{projectId}/sync` |
| Operações | `GET /operations/{operationId}` |

Convenções de comportamento:

- Ações longas → `202 Accepted` + corpo `Operation` (ou `Turn`) + header `Location`. UI faz polling
  (`GET /operations/{id}` a cada 2 s; eventos de turn a cada 1 s).
- Ação não permitida no estado atual → `409` com `code=invalid_transition` e `detail` em linguagem de negócio.
- Sem papel → `403` `code=forbidden_role`; aprovador = autor da release → `403` `code=segregation_of_duties`.
- `path` inválido (`..`, absoluto etc.) → `422` `code=invalid_path` (§4.4 C7).
- Outros codes estáveis: `slug_taken` (409, com `errors[].field = slug`), `concurrent_update` (409, edição concorrente), `interrupted`
  (operação/turn interrompido por reinício), `github_plan` (`Operation.error` do setup: plano do GitHub não permite proteger o repo — R9), `protected_path_changed`/`git_conflict` (409, com `paths[]` dos arquivos envolvidos), `llm_unavailable` (503 em `sendMessage`: sem modelo configurado ou
  endpoint indisponível; a UI mostra "Assistente indisponível" e mantém o restante da jornada), `internal_error`
  (500, sem detalhes internos).
- Erros de validação (`422`) trazem `errors[]` com `field` = nome **camelCase** do campo do corpo da requisição
  (ex.: `techReviewTeam`, `prodWorkspaceHost`; em listas, caminho com índice: `items.2.email`) e `message` em linguagem de
  negócio **em português** (inclusive as validações automáticas do Pydantic, traduzidas pelo handler de erros); a UI destaca o campo.
- Listas e variáveis de ambiente com vários valores usam **vírgula** como separador (`a@x.com,b@x.com`).
- Todo `Project` retornado inclui `state`, `stage` (1–5) e `allowedActions[]` para a UI habilitar botões.

## 9. Contrato com o repositório template (T2)

O template **precisa** conter (o backend depende destes caminhos):

```
vibe.project.json          # manifesto lido/escrito pela plataforma (ver abaixo)
AGENTS.md                  # instruções do agente (stack, estilo, regras)
skills/**/SKILL.md         # skills do agente (ex.: criar página, criar query, gráfico)
app.yaml                   # Databricks App (command, env valueFrom)
databricks.yml             # bundle: targets dev | staging | prod; vars app_slug, warehouse_id, app_users_group
                           # (host NÃO é variável do bundle: vem de DATABRICKS_HOST do GitHub Environment ou do perfil local)
config/queries/*.obo.sql   # queries AppKit executadas com OBO; queryKey = nome sem .obo.sql (gerenciadas pelo agente)
shared/appkit-types/*.d.ts # tipos das queries commitados (fallback do typegen quando não há warehouse no CI)
client/ server/ tests/     # AppKit (React + server), testes unit + smoke (Playwright)
.github/workflows/ci.yml             # PR/push: lint, typecheck, testes, bundle validate  → check "ci"
.github/workflows/deploy-staging.yml # push em release/**  → bundle deploy -t staging
.github/workflows/deploy-prod.yml    # push em main (environment prod) → bundle deploy -t prod (só commit vindo de release/vN; cria a tag vN)
.github/workflows/protected-paths.yml  # pull_request_target sem checkout (C3b)
.github/workflows/promotion-source.yml # pull_request_target sem checkout, PRs para main (C3c)
.github/dependabot.yml    # só alerts; open-pull-requests-limit: 0 (C8)
CODEOWNERS                # placeholder @OWNER/TECH-TEAM, substituído no setup (C2)
config/data-sources.json  # escolha de dados (gerenciado pela plataforma)
terraform/                # permissões dos apps, grants UC opcionais, github_oidc_ids (policies vêm do script da TI — C5b)
```

`vibe.project.json` (schema v1):

```json
{
  "schemaVersion": 1,
  "project": { "name": "Painel de Vendas", "slug": "painel-vendas", "area": "comercial" },
  "apps": { "dev": "painel-vendas-dev", "staging": "painel-vendas-stg", "prod": "painel-vendas" },
  "style": { "theme": "databricks", "primaryColor": "#FF3621" },
  "agent": {
    "writable": ["client/src/**", "server/**", "config/queries/**", "shared/appkit-types/**", "tests/**", "README.md"],
    "protected": [".github/**", "CODEOWNERS", "terraform/**", "databricks.yml", "app.yaml", "vibe.project.json",
                  "AGENTS.md", "CLAUDE.md", "skills/**", "config/data-sources.json"]
  }
}
```

`config/data-sources.json` (schema v1) — escolha de dados, **gerenciado pela plataforma** (agente não escreve) e
**fora do CODEOWNERS**: escolher dados não exige code owner review, mas aparece no diff revisado pela TI no PR
`feature/vN → release/vN`. O `warehouseId` daqui é usado pelo preview (dev) e pelo agente; **os deploys de staging/prod usam só `vars.DATABRICKS_WAREHOUSE_ID` do Environment** (sem fallback).

```json
{ "schemaVersion": 1, "warehouseId": "abc123", "tables": ["main.vendas.pedidos"] }
```

Mudanças em `protected` só por PR da TI (fora do agente). O backend aplica a allowlist com uma lista base
fixa no código; o arquivo só pode restringir, nunca ampliar (§4.4 C1).

## 10. Configuração da plataforma (env)

| Variável | Exemplo | Obrigatória |
|---|---|---|
| `VS_AUTH_MODE` | `databricks_apps` \| `alb_oidc` \| `dev` | sim |
| `VS_DATABASE_URL` | `postgresql+psycopg://...` / `sqlite:///./vibe.db` | sim |
| `VS_LLM_PROVIDER` / `VS_LLM_ENDPOINT` | `databricks` / `databricks-claude-sonnet-...` | sim |
| `VS_GITHUB_AUTH` | `app` \| `token` | sim |
| `VS_GITHUB_APP_ID`, `VS_GITHUB_APP_PRIVATE_KEY`, `VS_GITHUB_INSTALLATION_ID` ou `VS_GITHUB_TOKEN` | via secret | sim |
| `VS_TEMPLATE_REPO` | `org/vibe-studio-app-template` | sim |
| `VS_WORKSPACE_ROOT` | `/Workspace/Users/<DATABRICKS_CLIENT_ID>/vibe-studio` (**não** use `/Workspace/Shared`: herda `users: CAN_MANAGE` — D3) | não |
| `VS_PLATFORM_ADMINS` | `a@x.com,b@x.com` (separado por vírgula) | não |
| `VS_SYNC_INTERVAL_SECONDS` | `30` | não |
| `VS_DEV_USER` | `dev@example.com` (só `dev`) | não |
| `VS_TECH_REVIEW_TEAM` | `@minha-org/time-ti` — dono padrão no CODEOWNERS dos repos gerados (substitui `@OWNER/TECH-TEAM`) | recomendada |
| `VS_RELEASE_REQUIRED_REVIEWS` | `1` (padrão; produção e documentação). `0` apenas em ambiente de teste — o backend registra aviso no log e no corpo do PR ("revisão obrigatória desativada nesta instalação") | não |
| `VS_STAGING_DEPLOY_CLIENT_IDS`, `VS_PROD_DEPLOY_CLIENT_IDS` | Pool de SPs de deploy por ambiente (application IDs, separados por vírgula; até `VS_DEPLOY_PROJECTS_PER_SP` projetos por SP; o mesmo SP nos dois pools é recusado no startup — C5b) | sim |
| `VS_INSTALLATION_ID` | Identificador curto e estável da instalação (gerado pelo instalador; formato `^[a-z0-9]{4,12}$`, pois compõe `policy_id` e topics), usado nos marcadores de recursos criados pela plataforma (C5b). **Nunca mudar após a instalação**: a reconciliação passaria a ignorar as policies antigas (falha segura, mas elas ficam órfãs e consomem vagas do pool) | sim |
| `VS_DEPLOY_PROJECTS_PER_SP` | Teto de projetos por SP de deploy do pool (padrão 18; limite da Databricks = 20 policies/SP — C5b) | não |
| `VS_DEFAULT_REPO_VISIBILITY` | `private` (padrão; exige GitHub Team/Pro/Enterprise — R9) \| `public` \| `internal` | não |
| `VS_DEFAULT_WAREHOUSE_ID` | Warehouse padrão da instalação (fallback após o da área; depois, o primeiro serverless visível ao usuário) | não |
| `VS_SIMULATE_INTEGRATIONS` | `true` só em dev: simula GitHub/Databricks para a UI funcionar sem integrações | não |
| *(validação)* | Hosts de workspace da área (`stagingWorkspaceHost`/`prodWorkspaceHost`) precisam ser `https://<nome>.cloud.databricks.com` (ou `.cloud.databricks.us`); pré-checagens externas com prazo de 10 s por chamada e 20 s no total (BUG-I) | — |
| `VS_ALB_ARN` | ARN do ALB (só `alb_oidc`; valida o `signer` do JWT) | só AWS |
| `DATABRICKS_HOST`, `DATABRICKS_CLIENT_ID/SECRET` | injetadas no Databricks Apps | auto |

Exemplo em [`.env.example`](../.env.example). Nenhum valor real em repositório.

## 11. Estrutura do monorepo

```
.
├── apps/
│   ├── api/                 # FastAPI (backend)          → dono: backend
│   │   ├── pyproject.toml
│   │   ├── src/vibe_studio/ # api/ journey/ agent/ preview/ github/ sync/ databricks/ db/
│   │   └── tests/
│   └── web/                 # React + Vite (frontend)    → dono: frontend
│       ├── package.json
│       └── src/ (api/ gerado de contracts/openapi.yaml)
├── contracts/               # openapi.yaml, state-machine.json → dono: tech-lead
├── templates/app-template/  # fonte do repo template GitHub → dono: devops
├── infra/                   # terraform/ docker/ scripts/ (credenciais) monitoring/ (alerta SQL, reconciliador) → dono: devops
├── tests/e2e/               # Playwright E2E + relatório → dono: qa
├── docs/                    # ARCHITECTURE.md, guias → tech-lead / writer
├── app.yaml, databricks.yml # deploy da plataforma como Databricks App → devops
├── .github/workflows/ci.yml # CI do monorepo: clone limpo, checagem de arquivos ignorados versionados, make test, template, terraform
├── Makefile                 # comandos comuns (dev, test, build, contracts)
└── .env.example
```

Build da plataforma: `make build` gera `apps/web/dist` e o FastAPI o serve em `/` (fallback SPA para rotas
não-`/api`). Um único processo/porta (`DATABRICKS_APP_PORT`).

## 12. Requisitos não funcionais e limites

- Timeout do proxy: 120 s → nenhuma rota síncrona > 30 s.
- Turn do agente: máx. 25 rodadas modelo→ferramentas (uma rodada pode ter chamadas em paralelo) e teto de
  100 chamadas de ferramenta, 10 min; cancelável.
- Concorrência: 1 turn ativo e 1 operação de publicação por projeto (lock no banco).
- Reinício do container: turns/operações `running` viram `failed` com mensagem "interrompido, tente de novo".
- Logs só em stdout (JSON estruturado, sem tokens/PII de dados; filtro de redação §4.4 C6).
- Custos: apps `dev` param (`apps stop`) após 2 h sem uso (Syncer); um warehouse serverless compartilhado por área.
- **Limpeza de identidades:** o SP de um Databricks App some junto com `apps delete`. Já um SP criado pela API do workspace (ex.: em testes)
  **continua existindo na conta**, com seus segredos OAuth ativos, mesmo depois de removido do workspace. Desinstalar ou limpar exige apagá-lo
  **na conta** (`account service-principals delete`). A plataforma em si não cria SPs; os do pool de deploy são do Terraform da instalação. Atenção: com provider de conta, `databricks_service_principal` só **desativa** no `destroy` (padrão `disable_as_user_deletion = true`);
  os módulos usam `false`, e uma instalação antiga precisa de `terraform apply` antes do `destroy` (não validado com destroy real — §13.1).

## 13. Riscos e decisões em aberto

| # | Risco / decisão | Mitigação / dono |
|---|---|---|
| R1 | Embed do Databricks App em `iframe` pode ser bloqueado (cookies/CSP) | Fallback "Abrir em nova aba" obrigatório; spike no T7 (backend) e T9 (frontend) |
| R2 | Deploy de preview leva 1–3 min — "a cada alteração" fica lento | Debounce + status visual; evolução: hot-reload em app dev de longa duração |
| R3 | Uma exceção (bypass) mal configurada em `main` ou nos Environments transformaria a credencial da plataforma ou de um admin em deploy direto em prod | **Resolvido:** rulesets de PR sem bypass e `can_admins_bypass=false` (§4.4 C3), reaplicados pelo Syncer; validado no T12 (PR `feature/v1→main` bloqueado; deploy de prod a partir de `feature/*` recusado) |
| R4 | Token OBO expira durante turn longo | Ferramenta de amostra degrada para só-schema |
| R5 | Lakebase exige token OAuth rotativo | Pool com `do_connect` renovando token via SDK (backend T4) |
| R6 | Workload identity federation pode não estar habilitada no workspace de teste | Fallback secret no GitHub Environment (sem commit de segredo) |
| R7 | Nome do endpoint Claude no workspace varia | `VS_LLM_ENDPOINT` configurável; `GET /config` expõe disponibilidade |
| R8 | Prod num workspace diferente de dev/staging | Hosts e warehouses por área (`Area.*WorkspaceHost`, `Area.*WarehouseId`) → variáveis dos GitHub Environments; **validado no T12**. Aberto: BUG-L (URL de prod nula no stepper nesse caso) |
| R9 | **Plano do GitHub:** em conta/org **Free**, repos **privados** não têm rulesets, CODEOWNERS obrigatório nem Environments com branch policy (API retorna 403). **Pré-requisito para repos privados: GitHub Team, Pro ou Enterprise.** No E2E (conta Free) template e repos são **públicos** (`VS_DEFAULT_REPO_VISIBILITY=public`) — o código do app e os nomes de tabelas em `config/data-sources.json` ficam visíveis (sem dados nem segredos) | Pré-checagem do plano (`422 repoVisibility`) e, se a proteção for recusada depois, `setup_failed` — **a plataforma nunca usa repo sem proteção**; writer documenta o pré-requisito |
| R10 | SPs de deploy compartilhados: o SP de prod tem permissão sobre os apps de prod de **todos** os projetos do pool (raio de impacto entre projetos); a policy por repo limita *quem* usa o SP, não *o que* ele pode fazer | Pools menores (ex.: por área) reduzem o raio; evolução: SP por projeto quando houver automação de conta. QA registra no relatório |
| R11 | A identidade de **account admin** usada pelo script/job de credenciais (C5b) pode criar OAuth secrets e policies de qualquer SP | Fica **fora da plataforma** (a plataforma não tem nenhum papel de conta); job isolado com dono da TI; alerta em `system.access.audit` (`servicePrincipalCredentials.create` e `accounts.*FederationPolicy` nos SPs do pool, ator ≠ identidade do job ou `policy_id` fora de `vs-<installId>-…`, taxa anormal) — `infra/monitoring/alerta-sp-deploy.sql` |

### 13.1 Pendências de validação e lacunas (após o T12)

| Item | Situação |
|---|---|
| C2 com 2ª conta (PR aprovado por outro code owner com reviews=1) | Não validado: a 2ª conta disponível é EMU e o GitHub recusa o convite. Precisa de conta pessoal não-EMU ou do GitHub App |
| GitHub App (permissões do §4.2, incl. *event policy* de Actions e bypass de criação de `release/*`) | Não testado; o E2E usou PAT |
| "Não-admin não cria `release/*`" | Não validado (mesma causa do C2) |
| `terraform destroy` apagando os SPs do pool **na conta** (`disable_as_user_deletion = false`) | Não validado com destroy real; evidência pela documentação do provider e pelo atributo no binário 1.146.0 |
| Job agendado de credenciais (criação/remoção automática — C5b) | Não implementado na v1; a TI roda o script manualmente |
| Tela de edição da área (`PATCH /areas/{id}`: workspaces, warehouses, time de revisão) | **Resolvido**: "Configurações da área" e "Excluir área" (zona de perigo, confirmação pelo slug), validadas contra a API real. Mudança de host/warehouse da área é reaplicada pelo Syncer nos GitHub Environments dos projetos ativos (`protection_updated` com `envVars`) — **validado** (a v1.0.1). Warehouse verificado no POST/PATCH (`warehouses.get`; reteste do QA, reteste do QA: ID real de prod → 200 sem aviso após o pré-requisito). **Limitação da API:** para um ID inexistente, a Databricks responde "not authorized" (não distingue inexistente de sem permissão), então o resultado é `Area.warnings[warehouse_unverified]` ("não existe ou a plataforma não tem permissão para vê-lo"), não `422`. Para verificar IDs válidos em staging/prod, o SP da plataforma precisa, nesses workspaces, de `workspace_access` + `databricks_sql_access` e permissão ≥ `CAN_MONITOR` nos warehouses da área (pré-requisito de instalação, §4.2). Residual baixo: um valor não verificado é propagado aos Environments; um ID errado faz o próximo deploy falhar (fail-closed) |
| Tela de membros da área (papéis maker/tech_reviewer/business_approver) | **Resolvido** no T13: tela "Pessoas da área" (`/areas/:id/pessoas`, só admin), validada contra a API real |
| **Modo token (PAT): aprovação do negócio só detectiva** — sem GitHub App, quem tem write pode mesclar `release/vN → main` com staging verde sem aprovação; só o `governance_alert` (C3c-4) pega. Impeditivo só no modo App (status `vibe-studio/business-approval`, C3c-5) | **Aberto** — documentar como requisito de produção: **GitHub App obrigatório**; validar App (inclusive `generate` em conta pessoal) |
| `terraform/` do template diverge do C5b (SP por repo, `policy_id` próprio, Environments) | **Resolvido**: reduzido a "uso sem a plataforma", com aviso para não rodá-lo em repos criados pela plataforma |
| Repos de projeto criados antes de uma mudança nos workflows de governança do template (ex.: #17–#19) não recebem a correção | **v1:** procedimento governado documentado: a TI commita `.github/workflows` em `feature/vN` e segue o fluxo normal (code owner review → staging → aprovação → `main`), sem atalho. O Syncer alerta (`governance_alert` "Regras de proteção desatualizadas", com `details.files`) quando os 5 workflows de governança ou a action de deploy diferem do template — **validado** (reteste do QA). **v1.1:** a plataforma abre esse PR automaticamente |
| D1 — allowlist de tabelas do `add_query` contornável (nomes de 1–2 partes, `read_files`, `IDENTIFIER`, `http_request`, `ai_query`) | **Resolvido** (reteste do QA: 24 casos + turn real): sqlglot, allowlist de funções; nomes de 1–2 partes **recusados**. Residual: código em `server/**` pode consultar com a identidade do SP do app, que não tem grants de UC por padrão (§4.3); depende da revisão técnica e de um check de CI no template (devops) |
| D2 — `is_template=true` ou variável de repo faz `protected-paths`/`promotion-source` virarem `SKIPPED` (atalho para `main` por quem é admin do repo) | **Resolvido** (reteste do QA, repo de projeto novo): check FAIL em vez de SKIPPED, PR BLOCKED, `governance_alert` para `is_template` e para a variável. Repos antigos: ver o item de workflows desatualizados |
| D3 — `VS_WORKSPACE_ROOT` padrão em `/Workspace/Shared` herda `users: CAN_MANAGE` (código das prévias legível e gravável por todos) | **Resolvido** (reteste do QA): padrão no home do SP, `checks.workspaceRoot` no `/health`, instalador recusa `/Shared`. A pasta antiga `/Workspace/Shared/vibe-studio` foi apagada (aprovado pelo humano) |
| P1 — `deploy-prod` aceita `workflow_dispatch` em `main` sem checar a origem | **Resolvido** (template #17; reteste do QA: dispatch sem release → `deploy-prod` skipped) |
| BUG-I (timeout em `POST /areas` com host inalcançável), BUG-L (URL de prod nula em outro workspace), BUG-K (`columns=[]` em data sources) | **Resolvidos** (validado no reteste do QA). Residual do BUG-I: **regra refinada implantada**: sonda pública `GET <host>/oidc/.well-known/oauth-authorization-server` (5 s, sem credencial) — 200/401/403 = aceita; DNS, 404 ou **400** (resposta do gateway da Databricks para workspace inexistente, observada na rede do Databricks Apps) = `422` no campo do host; timeout/conexão bloqueada/outro status = aceita com aviso `Area.warnings[host_unverified]` na resposta. **Fechado** (reteste do QA): workspace inexistente recebe 400 do gateway e é recusado (`422`); `host_unverified` fica só para timeout ou conexão recusada |
