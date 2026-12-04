# Pré-requisitos

Confira tudo isto **antes** de instalar. O instalador verifica boa parte automaticamente
(`make preflight`), mas alguns itens dependem de decisões e permissões que só você pode providenciar.

## 1. Pessoas e permissões de quem instala

| Quem | Para quê |
|---|---|
| **Admin do workspace** da plataforma | Rodar o instalador (cria app, secret scope, projeto Lakebase, pasta de trabalho) |
| **Admin dos workspaces** de teste (staging) e oficial (prod) | Habilitar `enable_obo_user_apps` e conferir o metastore |
| **Admin da conta Databricks** | Criar o pool de service principals de deploy (`infra/terraform`) e, **a cada projeto novo**, liberar a publicação com `infra/scripts/publicar-credencial.sh` |
| **Owner da organização GitHub** | Criar e instalar o GitHub App (ou emitir o token) e criar o repositório template |

A plataforma em si **não recebe nenhum papel na conta Databricks** nem de admin de workspace. Isso é
intencional (veja [SEGURANCA.md](SEGURANCA.md)).

## 2. Databricks

| Item | Detalhe | Como conferir |
|---|---|---|
| Workspace na **AWS** com **Databricks Apps** | Plataforma, staging e prod podem ser o mesmo workspace ou workspaces diferentes da mesma conta | `databricks apps list -p <perfil>` |
| **Unity Catalog** | Cada workspace usado precisa ter um metastore atribuído | `databricks metastores current -p <perfil>` |
| **Autorização do usuário em apps** (`enable_obo_user_apps`) | Obrigatório em **todos** os workspaces usados (plataforma, staging, prod). Sem ele, o deploy falha com `user token passthrough feature is not enabled` | Veja o comando abaixo |
| **Endpoint do Claude** no Model Serving (Foundation Model API) | Estado `READY` no workspace da plataforma. O nome varia por workspace | `databricks serving-endpoints list -p <perfil> \| grep -i claude` |
| **SQL Warehouse** (serverless recomendado) | Um no workspace da plataforma e um em cada workspace de staging/prod | `databricks warehouses list -p <perfil>` |
| **Lakebase** (Postgres gerenciado) disponível | O instalador cria um projeto que escala a zero | — |
| **Workload identity federation** (OIDC do GitHub) | Usada pelo GitHub Actions para implantar sem segredo. Se não estiver disponível na conta, há um fallback com secret no GitHub Environment ([CONFIGURACAO.md](CONFIGURACAO.md#fallback-sem-oidc)) | — |
| **Acesso a repositórios de pacotes** | O runtime do Databricks Apps instala as dependências ao subir cada app: **PyPI** para a plataforma e **npm** para os apps gerados. Se a sua rede bloqueia esse acesso, configure um mirror/proxy próprio no workspace e libere as versões fixadas nos lockfiles. Proxies com quarentena de versões recentes podem barrar pacotes novos | Primeiro deploy da plataforma e de um app |

Habilitar a autorização do usuário em apps (uma vez por workspace, por um admin do workspace):

```bash
databricks workspace-settings-v2 patch-public-workspace-setting enable_obo_user_apps -p <perfil> \
  --json '{"name":"enable_obo_user_apps","boolean_val":{"value":true}}'
```

> A mudança leva alguns minutos para valer. Numa observação do time, levou entre 1 e 3 minutos; aguarde
> cerca de **5 minutos** antes de instalar ou de rodar de novo um deploy que falhou.

## 3. GitHub

| Item | Detalhe |
|---|---|
| **Plano da conta/organização** | Para repositórios **privados** (padrão e recomendado): **GitHub Team, Pro ou Enterprise**. No plano Free, o GitHub não permite rulesets, CODEOWNERS obrigatório nem Environments com branch policy em repositórios privados. Em conta Free, só é possível usar `VS_DEFAULT_REPO_VISIBILITY=public` (veja o aviso abaixo) |
| **GitHub App** (obrigatório em produção, de preferência numa organização) ou **PAT** (só testes) | Permissões e motivo em [CONFIGURACAO.md](CONFIGURACAO.md#1-credencial-do-github) |
| **Time de revisão técnica** | Um time do GitHub (ex.: `@minha-org/time-ti`) que vira dono do `CODEOWNERS` dos repositórios gerados. **Obrigatório quando o dono dos repositórios é uma organização** |
| **GitHub Actions** habilitado | Os repositórios gerados usam Actions para CI e deploy |
| **Repositório template** | Criado por você a partir de `templates/app-template` ([CONFIGURACAO.md](CONFIGURACAO.md#2-repositório-template)) |

> **Aviso sobre repositórios públicos.** Com `VS_DEFAULT_REPO_VISIBILITY=public`, ficam públicos o código
> de cada app, os nomes das tabelas escolhidas (`config/data-sources.json`), o host do workspace, IDs de
> warehouse e os logs do GitHub Actions. **Dados e segredos nunca vão para o repositório**, mas avalie se
> isso é aceitável. A opção `internal` só existe em organizações GitHub Enterprise.

## 4. Máquina de quem instala

| Ferramenta | Versão |
|---|---|
| [Databricks CLI](https://docs.databricks.com/dev-tools/cli/install.html) | ≥ 0.250, autenticado (`databricks auth login --profile <perfil>`) |
| `jq`, `uv`, `npm` (Node 20+), `python3` 3.11+ | O instalador para se faltar algum |
| `gh` (GitHub CLI), autenticado | Para criar o template e para o script de liberação |
| Terraform ≥ 1.6 | Só para o pool de SPs de deploy (`infra/terraform`) |
| `shasum`, `bash` | macOS ou Linux |

Para o script de liberação de cada projeto, o **perfil de conta** (admin da conta) precisa ter
`account_id` gravado em `~/.databrickscfg`. O script lê o ID dali, não de variáveis de ambiente:

```ini
[minha-conta]
host       = https://accounts.cloud.databricks.com
account_id = 00000000-0000-0000-0000-000000000000
auth_type  = databricks-cli
```

## 5. Custos

A instalação cria recursos pagos no workspace da plataforma: o app `vibe-studio`, um projeto Lakebase
(escala a zero quando ocioso) e o uso do endpoint do Claude e do warehouse. Cada projeto cria até três
apps (`<slug>-dev`, `<slug>-stg`, `<slug>`). As prévias (`-dev`) são paradas automaticamente depois de um
período sem uso.

Próximo passo: [INSTALACAO.md](INSTALACAO.md).
