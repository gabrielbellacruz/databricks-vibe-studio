# Configuração

Detalhes de cada peça que a [instalação](INSTALACAO.md) usa: credencial do GitHub, repositório
template, workspaces e Unity Catalog, áreas, variáveis e o pool de deploy.

## 1. Credencial do GitHub

A plataforma usa a API REST do GitHub para gerar repositórios a partir do template, configurar a
proteção, fazer commits, abrir e mesclar PRs e acompanhar o GitHub Actions. Não há `git` local.

| Opção | Quando usar | Variáveis |
|---|---|---|
| **GitHub App** | **Obrigatório em produção.** Identidade própria, sem depender de uma pessoa, tokens de curta duração. Instale-o numa **organização** GitHub (a geração de repositórios por App em conta pessoal ainda não foi validada) | `VS_GITHUB_AUTH=app`, `VS_GITHUB_APP_ID`, `VS_GITHUB_INSTALLATION_ID`; chave privada no secret scope |
| **Token** (PAT) | **Só avaliação e testes**, emitido por uma conta de serviço. Em modo token, a aprovação do negócio é só **detectiva** (veja o aviso abaixo) | `VS_GITHUB_AUTH=token`; token no secret scope |

> **Por que o GitHub App é obrigatório em produção.** Em modo token, a credencial da plataforma é um usuário
> comum do GitHub, e não há como restringir só a ela o merge `release/vN → main`. Quem tem permissão de escrita
> no repositório consegue mesclar uma `release/vN` com o ambiente de teste verde **sem a aprovação do negócio**.
> A plataforma detecta e registra um alerta de governança ("Alteração em produção sem aprovação do negócio"),
> mas não impede. Com o GitHub App, só ele é exceção na regra de `main`.

> **Estado de validação (v1).** O teste ponta a ponta da v1 usou um token com escopos clássicos
> `repo` e `workflow`. O **GitHub App** e o **PAT fine-grained** são suportados pelo código, mas ainda
> não foram exercitados de ponta a ponta. Valide-os na sua organização antes de liberar para os usuários.
> Veja [Problemas conhecidos](TROUBLESHOOTING.md#problemas-conhecidos).

### Permissões do GitHub App (ou do PAT fine-grained)

Derivadas das chamadas que a plataforma faz:

| Permissão de repositório | Nível | Para quê |
|---|---|---|
| Administration | Read & write | Rulesets, environments, topics, secret scanning, alertas do Dependabot, acesso do time, event policy do Actions |
| Contents | Read & write | Gerar o repositório, commits (Git Data API), branches e tags |
| Pull requests | Read & write | Abrir, comentar e mesclar PRs; ler revisões |
| Workflows | Read & write | Commits na árvore que contém `.github/workflows` |
| Actions | Read & write | Ler execuções e reexecutar `deploy-staging`/`deploy-prod` |
| Environments | Read & write | Criar `staging`/`prod`, branch policies e variáveis de ambiente |
| Variables | Read & write | Variáveis do repositório (ex.: `VS_PROJECT_ID`) |
| Commit statuses | Read & write | Status de commit usados na promoção |
| Checks, Deployments, Metadata | Read | Acompanhar checks e implantações |
| Secrets | Read & write | **Só** se usar o [fallback sem OIDC](#fallback-sem-oidc) |

| Permissão de organização | Nível | Para quê |
|---|---|---|
| Members | Read | Dar ao time de revisão técnica acesso de escrita ao repositório gerado |

Instale o App na conta ou organização de cada área (`Organização no GitHub` da área), com acesso a
**todos os repositórios**. A plataforma cria repositórios novos e precisa enxergá-los, assim como o template.

Com PAT clássico (só para testes): escopos `repo` e `workflow`.

### Onde a credencial fica

Nunca no repositório nem em `scripts/instalacao.env`. Ela vai para o secret scope do Databricks:

```bash
databricks secrets put-secret vibe-studio github-token -p <perfil>   # cole a chave .pem inteira, ou o token
```

O app recebe a credencial pelo recurso `secret` do bundle (permissão `READ`), como
`VS_GITHUB_APP_PRIVATE_KEY` ou `VS_GITHUB_TOKEN`. Para trocar a credencial, grave o novo valor e reinicie
o app (`databricks apps stop/start <VS_APP_NAME>` ou `make deploy` de novo).

## 2. Repositório template

O código-fonte do template está em `templates/app-template`. Crie a partir dele um repositório seu,
marcado como template (veja o [passo 3 da instalação](INSTALACAO.md#3-criar-o-repositório-template-no-github)),
e informe-o em `VS_TEMPLATE_REPO=<org>/vibe-studio-app-template`.

Conteúdo do template:

| Caminho | Conteúdo | Quem altera nos apps gerados |
|---|---|---|
| `client/`, `server/`, `config/queries/*.obo.sql`, `shared/appkit-types/`, `tests/` | App Databricks AppKit (React + Node), consultas SQL, testes | Assistente e equipe |
| `config/data-sources.json` | Tabelas e warehouse escolhidos | Só a plataforma |
| `vibe.project.json` | Identidade e governança do projeto (escrito na criação) | Só a plataforma |
| `AGENTS.md`, `CLAUDE.md`, `skills/**` | Instruções e skills do assistente | **TI (protegido)** |
| `.github/` (CI `ci`, `deploy-staging`, `deploy-prod`, `protected-paths`, `promotion-source`), `CODEOWNERS`, `databricks.yml`, `app.yaml`, `terraform/` | Governança e implantação | **TI (protegido)** |

> **O `terraform/` do template é só para apps usados sem a plataforma** (repositório criado direto do template).
> Nos projetos criados pelo Vibe Studio, os SPs de deploy vêm do pool da instalação (`infra/terraform`) e a
> liberação é feita por `publicar-credencial.sh`. Rodá-lo num repositório da plataforma duplicaria federation
> policies e apontaria para um SP fora do pool. Ele não altera o GitHub: só gera os valores para os
> Environments (`terraform output variaveis_environment`).

Personalizar o padrão da empresa (estilo, skills, consultas de exemplo) é mudar o template. Os apps já
criados não mudam sozinhos: as atualizações chegam a eles por PR da TI.

- `CODEOWNERS` usa o marcador `@OWNER/TECH-TEAM`. **Não troque**: a plataforma o substitui em cada
  repositório gerado (veja [Áreas](#4-áreas)). O CI falha de propósito se o marcador sobrar.
- `dependabot.yml` gera só **alertas**, sem PRs automáticos (veja [GUIA-DA-TI.md](GUIA-DA-TI.md#dependências-e-dependabot)).

### O que a plataforma configura em cada repositório gerado

Sem ação manual, ao criar o projeto:

| Item | Configuração |
|---|---|
| Visibilidade | `VS_DEFAULT_REPO_VISIBILITY` (padrão `private`), ou a escolhida no projeto |
| Ruleset `vibe-studio-main` (`main`) | PR obrigatório; checks `ci`, `promotion-source` (e `protected-paths` com 0 revisões); sem force-push nem exclusão; **sem bypass** |
| Ruleset `vibe-studio-release` (`release/**`) | PR com `VS_RELEASE_REQUIRED_REVIEWS` aprovações (padrão 1) + revisão de code owner; check `ci` (e `protected-paths` com 0 revisões); **sem bypass** |
| Ruleset `vibe-studio-release-creation` | Só a plataforma cria branches `release/*` |
| Environments `staging` e `prod` | Branch policy (`release/*` → staging, `main` → prod), `can_admins_bypass=false`, variáveis `DATABRICKS_HOST`, `DATABRICKS_CLIENT_ID`, `DATABRICKS_WAREHOUSE_ID`, `VS_APP_NAME` |
| `CODEOWNERS` | Dono da revisão técnica (time da área ou `VS_TECH_REVIEW_TEAM`), com acesso de escrita |
| Segurança | Secret scanning e push protection (quando o plano permite), alertas do Dependabot, PRs automáticos de segurança do Dependabot **desligados**, aprovação de PRs de fork |
| Actions | Event policy que libera `pull_request_target` só para `protected-paths.yml` e `promotion-source.yml` (obrigatória em repositórios públicos) |
| Topics | `vibe-studio` e `vibe-studio-<VS_INSTALLATION_ID>`, usados pelo script de liberação |

Se o GitHub recusar qualquer item de proteção, a criação falha (`setup_failed`). **A plataforma nunca usa
um repositório sem proteção.**

## 3. Workspaces e Unity Catalog

| Workspace | O que roda nele | Requisitos |
|---|---|---|
| **Plataforma** | App do Vibe Studio, Lakebase, prévias (`<slug>-dev`), endpoint do Claude | Metastore, `enable_obo_user_apps`, warehouse, endpoint `READY` |
| **Teste (staging)** | Apps `<slug>-stg` | Metastore, `enable_obo_user_apps`, warehouse com `CAN_USE` para o pool de staging (direto ou pelo grupo `users`) |
| **Oficial (prod)** | Apps `<slug>` | Metastore, `enable_obo_user_apps`, warehouse com `CAN_USE` para o pool de prod (direto ou pelo grupo `users`) |

Podem ser o mesmo workspace. O host de staging e de prod é definido **por área** (padrão: o workspace da
plataforma). Se forem outros workspaces, o SP do app da plataforma precisa estar neles com `USER` +
`workspace_access` + `databricks_sql_access` e ter `CAN_MONITOR` ou mais nos warehouses das áreas (o `CAN_USE` do grupo `users` já basta)
([passo 9 da instalação](INSTALACAO.md#9-instalar)).

### Como os apps acessam os dados

- A plataforma navega no Unity Catalog e lê amostras **com o token do próprio usuário** (OBO, escopos `sql`
  e `catalog.*:read`). Cada pessoa só vê catálogos, schemas e tabelas que já pode ver.
- Os apps gerados (prévia, teste e oficial) consultam o UC **com a permissão de quem abre o app** (OBO,
  escopo `sql`). Por isso **não há `GRANT` de tabelas** para o app nem para os SPs de deploy.
- Para dar acesso a um app a um público, conceda `USE CATALOG`, `USE SCHEMA` e `SELECT` às **pessoas ou
  grupos** no Unity Catalog, e `CAN_USE` no app.
- Se um app precisar ler com o próprio service principal (ex.: público amplo sem acesso às tabelas), a TI
  concede `SELECT` ao SP do app no Unity Catalog (`databricks apps get <app> -o json | jq .service_principal_client_id`)
  e registra a decisão na revisão técnica. Não use o `terraform/` do repositório do app para isso (veja o aviso
  em [Repositório template](#2-repositório-template)).

### Warehouse usado

Na ordem: o warehouse da **área** (por ambiente), depois `VS_DEFAULT_WAREHOUSE_ID` da instalação, depois
o primeiro warehouse serverless visível ao usuário.

## 4. Áreas

Uma **área** (ex.: "Comercial", "Financeiro") agrupa projetos e pessoas. Só os e-mails em
`VS_PLATFORM_ADMINS` criam áreas, e quem cria vira admin da área.

| Campo na tela | Para quê |
|---|---|
| Nome da área, Identificador, Descrição | Identificação. O identificador é usado nos endereços |
| Organização no GitHub | Conta ou organização onde os repositórios dos apps são criados. O GitHub App precisa estar instalado nela |
| Catálogo e Schema padrão | Ponto de partida do seletor de dados |
| Workspace de teste / Warehouse do ambiente de teste | Onde roda o app `<slug>-stg` (padrão: workspace da plataforma) |
| Workspace oficial / Warehouse do ambiente oficial | Onde roda o app de produção |
| Time de revisão técnica (GitHub) | Dono do `CODEOWNERS` dos repositórios da área |

**Formato do host do workspace:** `https://<nome>.cloud.databricks.com` (ou `https://<nome>.cloud.databricks.us`),
sem caminho (a barra final é opcional). A URL de um app (`…databricksapps.com`) não é aceita.

**Quem revisa (CODEOWNERS):** o time da área; se vazio, `VS_TECH_REVIEW_TEAM`; se ambos vazios, `@<dono>`,
mas só quando o dono é um **usuário**. Para **organização**, um dos dois primeiros é obrigatório (a tela
recusa com erro no campo).

Para editar depois, quem administra a área usa **"Configurações da área"** na página da área (o
identificador não muda). Mudanças de host ou warehouse valem também para os projetos ativos, em cerca de
30 s. Quem está em `VS_PLATFORM_ADMINS` remove uma área sem projetos ativos em "Zona de perigo", na
mesma tela.

Papéis por área (`maker`, `tech_reviewer`, `business_approver`, `admin`): veja
[GUIA-DA-TI.md](GUIA-DA-TI.md#pessoas-e-papéis-da-área).

## 5. Variáveis da instalação

Preenchidas em `scripts/instalacao.env` (nada é segredo). O instalador gera o `app.yaml` só com as
variáveis preenchidas.

| Variável | Padrão | Descrição |
|---|---|---|
| `VS_APP_NAME` | `vibe-studio` | Nome do app da plataforma. **Não mude depois de instalar** |
| `VS_PLATFORM_ADMINS` | — | E-mails, separados por vírgula, que podem criar áreas |
| `VS_APP_USERS_GROUP` | — | Grupo do workspace que pode abrir a plataforma |
| `VS_INSTALLATION_ID` | gerado | 4 a 12 caracteres `[a-z0-9]`. Marca topics e federation policies. **Nunca mude**: se mudar, nada é apagado por engano, mas as policies antigas ficam órfãs e ocupam vagas do pool, o que pode causar `deploy_capacity` |
| `VS_LLM_ENDPOINT` | `databricks-claude-opus-5-5` | Endpoint do Claude no Model Serving |
| `VS_WAREHOUSE_ID` | primeiro serverless | Warehouse da plataforma; vira o `VS_DEFAULT_WAREHOUSE_ID` |
| `VS_LAKEBASE_PROJECT` | `vibe-studio` | Projeto Lakebase (criado se não existir) |
| `VS_SECRET_SCOPE`, `VS_GITHUB_SECRET_KEY` | `vibe-studio`, `github-token` | Onde está a credencial do GitHub |
| `VS_WORKSPACE_ROOT` | vazio = pasta do SP do app (`/Workspace/Users/<SP do app>/vibe-studio`) | Pasta onde fica o código das prévias. **Deixe vazio** (recomendado): só o SP do app e os admins acessam. O instalador **recusa** pastas em `/Workspace/Shared`, que herdam `users: CAN_MANAGE` (qualquer usuário leria e alteraria o código das prévias). Se usar outra pasta, garanta uma ACL restrita: o `/api/health` acusa `workspaceRoot: error` quando a pasta está exposta |
| `VS_GITHUB_AUTH` | `app` | `app` ou `token` |
| `VS_GITHUB_APP_ID`, `VS_GITHUB_INSTALLATION_ID` | — | Só com `app` |
| `VS_TEMPLATE_REPO` | — | `<org>/<repo>` do template |
| `VS_TECH_REVIEW_TEAM` | — | Time padrão do CODEOWNERS (`@org/time`) |
| `VS_DEFAULT_REPO_VISIBILITY` | `private` | `private` (exige GitHub Team/Pro/Enterprise), `public` ou `internal` (só Enterprise) |
| `VS_RELEASE_REQUIRED_REVIEWS` | `1` | Aprovações exigidas no PR para `release/**`. Veja o aviso abaixo |
| `VS_STAGING_DEPLOY_CLIENT_IDS`, `VS_PROD_DEPLOY_CLIENT_IDS` | — | Pool de SPs de deploy: `applicationId:idNumérico`, separados por vírgula |
| `VS_DEPLOY_PROJECTS_PER_SP` | `18` | Projetos por SP do pool (limite Databricks: 20 policies por SP) |
| `VS_SYNC_INTERVAL_SECONDS` | `30` | Intervalo de sincronização com GitHub e Databricks |
| `VS_PREVIEW_IDLE_HOURS` | `2` | Horas sem uso até a prévia (`<slug>-dev`) ser parada |
| `VS_LLM_EFFORT` | `high` | Esforço de raciocínio do assistente (`low` a `max`); mais alto é mais lento e mais caro |

> **Aviso: `VS_RELEASE_REQUIRED_REVIEWS=0` é só para ambiente de teste.** Ele desliga a revisão
> obrigatória da TI. Com 0 aprovações, o GitHub também deixa de exigir a revisão de code owner. Nesse
> caso, a única barreira para arquivos de governança é o check `protected-paths`. A plataforma registra o
> aviso no log e no PR ("revisão obrigatória desativada nesta instalação").

Variáveis só de desenvolvimento (`VS_AUTH_MODE=dev`, `VS_DEV_USER`, `VS_SIMULATE_INTEGRATIONS`) nunca
devem ser usadas numa instalação real. A referência completa está em [ARCHITECTURE.md §10](ARCHITECTURE.md#10-configuração-da-plataforma-env).

## 6. Pool de SPs de deploy e liberação por projeto

- O GitHub Actions de cada app autentica no Databricks com **OIDC** (workload identity federation): o SP
  só aceita tokens do GitHub **daquele repositório** e **daquele Environment**
  (`repo:<owner>@<id>/<repo>@<id>:environment:staging|prod`). Não há segredo de longa duração.
- A plataforma escolhe um SP com vaga no pool de cada ambiente e grava `DATABRICKS_CLIENT_ID` no
  Environment do repositório.
- Criar a federation policy exige **admin da conta**, privilégio que a plataforma não tem. Por isso, a
  cada projeto novo, a TI roda `infra/scripts/publicar-credencial.sh` (veja
  [GUIA-DA-TI.md](GUIA-DA-TI.md#liberar-a-publicação-de-um-projeto-novo)). Enquanto isso não acontece, o
  maker constrói normalmente. Só a instalação no ambiente de teste espera.
- Um mesmo SP não pode estar nos pools de staging e de prod.

### Fallback sem OIDC

Se a workload identity federation não estiver disponível na conta, crie um secret OAuth para o SP
(`databricks account service-principal-secrets create <id> -p <perfil-conta>`) e grave-o como **secret do
GitHub Environment** `DATABRICKS_CLIENT_SECRET` do repositório, nunca no código. Os workflows detectam e
usam o segredo. A credencial do GitHub precisa então da permissão `Secrets: write`. Prefira OIDC.
