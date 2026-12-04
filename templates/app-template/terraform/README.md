# Terraform: infraestrutura de implantação do app

Este diretório é protegido. Só a equipe de tecnologia altera, por PR com revisão de code owner.

Ele cria, para **staging** e **prod**:

| Recurso | Para quê |
|---|---|
| Service principal `vibe-<slug>-deploy-<ambiente>` (conta) | Identidade usada pelo GitHub Actions para implantar |
| `databricks_mws_permission_assignment` (USER) | Acesso do SP ao workspace do ambiente |
| `databricks_service_principal_federation_policy` | Workload identity federation: o SP só aceita tokens OIDC do GitHub **deste repositório** no **Environment** correspondente (`...:environment:staging` / `...:environment:prod`). Sem segredo de longa duração |
| GitHub Environment `staging` / `prod` | Deployment branch policy: `release/*` → staging, `main` → prod |
| Variáveis do Environment | `DATABRICKS_HOST`, `DATABRICKS_CLIENT_ID`, `DATABRICKS_WAREHOUSE_ID`, `DATABRICKS_TOKEN_AUDIENCE` |

Os **rulesets** de branch, o CODEOWNERS e o secret scanning são configurados pelo Vibe Studio ao criar
o repositório (`vibe-studio-main` e `vibe-studio-release`). Referência:

| Ruleset | Regras | Bypass |
|---|---|---|
| `vibe-studio-main` (`main`) | PR obrigatório com **0 aprovações** (a revisão técnica acontece no PR para `release/**`); checks `ci` e `promotion-source` (e `protected-paths` quando reviews = 0), todos com integration_id 15368 (GitHub Actions); sem force-push/delete | **nenhum** |
| `vibe-studio-release` (`release/**`) | PR obrigatório com `VS_RELEASE_REQUIRED_REVIEWS` aprovações (padrão 1) + code owner; checks `ci` e, quando reviews = 0, `protected-paths` (integration_id 15368, `do_not_enforce_on_create`); sem force-push/delete | **nenhum** |
| `vibe-studio-release-creation` (`release/**`) | Só a regra `creation`: ninguém cria `release/*` além da plataforma. Separado porque o bypass vale para o ruleset inteiro | **só a plataforma** (GitHub App em produção; o ator da plataforma no E2E) |

GitHub Environments `staging` e `prod`: `can_admins_bypass = false` (admins não furam a branch policy).
Ninguém, nem admin, faz push direto ou merge sem os checks em `main`/`release/**`.

Event policy do repositório (obrigatória em repos públicos desde 02/12/2026): `POST /repos/{owner}/{repo}/actions/policies`
com `restrict_action_events` = `[pull_request_target]` só para `.github/workflows/protected-paths.yml` e
`.github/workflows/promotion-source.yml`. Sem ela esses checks não rodam e o merge fica bloqueado (fail-closed).

`promotion-source` só aprova PR para `main` vindo de `release/vN` deste repositório cujo commit tenha um
deployment `staging` com sucesso criado pelo GitHub Actions (app 15368) no run de `deploy-staging.yml`.

Com `VS_RELEASE_REQUIRED_REVIEWS=0` o GitHub não aplica a revisão de code owner. Por isso o workflow
`protected-paths` (variável de repositório `PROTECTED_PATHS_ENFORCE=true`) bloqueia PRs para
`release/**` que alterem caminhos do CODEOWNERS.

## Pré-requisitos

Em cada workspace (staging e prod), uma única vez, por um admin do workspace:

- Unity Catalog: workspace atribuído a um metastore.
- Databricks Apps com autorização em nome do usuário (OBO) habilitada. Sem isso o deploy falha com
  `user token passthrough feature is not enabled`:
  ```bash
  databricks workspace-settings-v2 patch-public-workspace-setting enable_obo_user_apps -p <perfil> \
    --json '{"name":"enable_obo_user_apps","boolean_val":{"value":true}}'
  ```
  Não gerencie esta configuração no Terraform de cada app: ela vale para o workspace inteiro.

Para aplicar este diretório:

- Terraform ≥ 1.6, Databricks CLI ≥ 0.250, `gh` autenticado.
- Admin da conta Databricks (perfil de conta) e acesso aos workspaces de staging e prod.
- Token GitHub com `repo` e `admin` no repositório: `export GITHUB_TOKEN=$(gh auth token)`.

## Uso

```bash
cd terraform
cp terraform.tfvars.example terraform.tfvars   # preencha (nada aqui é segredo)
terraform init
terraform plan
terraform apply
terraform output conceder_warehouse            # rode os comandos exibidos (CAN_USE no warehouse; não destrutivo)
```

### Formato do subject OIDC

Repositórios criados a partir de **15/07/2026** recebem tokens com subject
`repo:<owner>@<owner_id>/<repo>@<repo_id>:environment:<env>`. Informe `github_oidc_ids` com os IDs de
`gh api repos/<owner>/<repo> --jq '{owner_id: .owner.id, repo_id: .id}'`. Para repositórios mais
antigos, deixe `github_oidc_ids = null`.

### SP por área (opcional)

Para reutilizar um SP de deploy já existente (por exemplo, um por área), preencha
`existing_service_principal = { id = "<id numérico na conta>", application_id = "<uuid>" }` em
`staging`/`prod`. O Terraform cria apenas a federation policy deste repositório.

### Fallback sem OIDC

Se a federation não estiver habilitada na conta, crie um secret OAuth do SP
(`databricks account service-principal-secrets create <id>`) e grave-o como **secret do Environment**
`DATABRICKS_CLIENT_SECRET` (nunca no repositório). Os workflows detectam e usam o segredo.

## Dados

O app lê o Unity Catalog **com a permissão de quem o usa** (OBO, escopo `sql`), por isso não há
`GRANT` aqui. Se um app precisar ler com o próprio service principal (público amplo), adicione
`databricks_grant` para o SP do app (`databricks apps get <app> -o json | jq .service_principal_client_id`)
e passe pela revisão técnica.

## State

Configure um backend remoto (S3 + DynamoDB, ou Terraform Cloud) para uso em equipe. O state não
contém segredos (não há `databricks_service_principal_secret`), mas não o versione.
