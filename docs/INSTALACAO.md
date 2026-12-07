# Instalação passo a passo (Databricks Apps)

Este guia instala o Vibe Studio como um **Databricks App** no workspace da plataforma. Tempo estimado:
1 a 2 horas na primeira vez, a maior parte em GitHub e permissões. Para a opção em contêiner na AWS,
veja [INSTALACAO-AWS.md](INSTALACAO-AWS.md).

Antes de começar, confira os [pré-requisitos](PRE-REQUISITOS.md). Nos comandos abaixo:

| Marcador | Significado |
|---|---|
| `<perfil>` | Perfil do Databricks CLI do **workspace da plataforma** (admin do workspace) |
| `<perfil-conta>` | Perfil do CLI da **conta** Databricks (admin da conta), com `account_id` |
| `<org>` | Conta ou organização GitHub onde ficam o template e os repositórios dos apps |

Visão geral da ordem:

```
1 Obter o código ─ 2 Workspaces ─ 3 Template GitHub ─ 4 Credencial GitHub ─ 5 Configuração
      ─ 6 Preflight ─ 7 Pool de SPs de deploy ─ 8 Segredo ─ 9 Instalar ─ 10 Conferir ─ 11 Primeiro projeto
```

## 1. Obter o código

```bash
git clone https://github.com/gabrielbellacruz/databricks-vibe-studio.git
cd databricks-vibe-studio
databricks auth login --profile <perfil>    # se ainda não tiver o perfil
```

## 2. Preparar os workspaces

Em **cada** workspace usado (plataforma, staging e prod; podem ser o mesmo):

1. Confirme o metastore do Unity Catalog: `databricks metastores current -p <perfil>`.
2. Habilite a autorização do usuário em apps:

   ```bash
   databricks workspace-settings-v2 patch-public-workspace-setting enable_obo_user_apps -p <perfil> \
     --json '{"name":"enable_obo_user_apps","boolean_val":{"value":true}}'
   ```

3. Anote o ID de um SQL Warehouse (serverless recomendado): `databricks warehouses list -p <perfil>`.

No workspace da plataforma, anote também o nome do endpoint do Claude:
`databricks serving-endpoints list -p <perfil> | grep -i claude`.

## 3. Criar o repositório template no GitHub

Os apps nascem de um repositório **template** seu, criado a partir de `templates/app-template`:

```bash
cp -R templates/app-template /tmp/vibe-studio-app-template && cd /tmp/vibe-studio-app-template
# Aponte os checks de governança para o SEU template. Valor de partida: OWNER/vibe-studio-app-template
# (em ci, protected-paths e promotion-source):
sed -i.bak -E 's#^( *VS_TEMPLATE_REPO: ).*#\1<org>/vibe-studio-app-template#' .github/workflows/*.yml \
  && rm -f .github/workflows/*.bak
grep -rn 'VS_TEMPLATE_REPO:' .github/workflows/    # as 3 linhas devem mostrar <org>/vibe-studio-app-template
git init -b main && git add . && git commit -m "Modelo padrão do Vibe Studio"
gh repo create <org>/vibe-studio-app-template --private --source . --push
gh api -X PATCH repos/<org>/vibe-studio-app-template -F is_template=true
cd - && rm -rf /tmp/vibe-studio-app-template
```

> **Por que trocar `VS_TEMPLATE_REPO`.** Os checks `protected-paths` e `promotion-source` usam esse valor para
> reconhecer o repositório template, que não tem releases nem time de revisão, e aprová-lo sem análise. O `ci`
> o usa para aceitar o marcador `@OWNER/TECH-TEAM` do `CODEOWNERS` só no template. Nos repositórios dos apps,
> eles sempre rodam por completo. Se você esquecer de trocar `OWNER/vibe-studio-app-template`, a falha é
> **segura**: os checks passam a valer também no próprio template, então o CI dele falha (marcador não
> substituído) e os PRs dele para `main` falham em `promotion-source`, até você corrigir o valor. Use o mesmo valor de `VS_TEMPLATE_REPO` da instalação ([passo 5](#5-preencher-a-configuração)).

Confira: `gh api repos/<org>/vibe-studio-app-template --jq '{visibility, is_template}'` deve trazer
`"is_template": true`. Recomendado: proteja a branch `main` do template (PR obrigatório + check `ci`),
porque toda mudança nele chega a todos os apps novos. Detalhes em
[CONFIGURACAO.md](CONFIGURACAO.md#2-repositório-template).

## 4. Criar a credencial do GitHub

Escolha uma opção (detalhes e permissões em [CONFIGURACAO.md](CONFIGURACAO.md#1-credencial-do-github)):

- **GitHub App** (**obrigatório em produção**; prefira uma organização GitHub): crie o App na organização, instale-o em `<org>` com acesso
  a todos os repositórios (ou ao template + repositórios dos apps) e anote o **App ID**, o
  **Installation ID** e a **chave privada** (`.pem`).
- **PAT** (só avaliação e testes: em modo token a aprovação do negócio é só detectiva): emitido por uma conta de serviço, restrito a `<org>`.

Guarde a chave ou o token fora do repositório. Ele vai para o secret scope no passo 8.

## 5. Preencher a configuração

```bash
cp scripts/instalacao.env.example scripts/instalacao.env
```

Edite `scripts/instalacao.env` (o arquivo está no `.gitignore` e **não contém segredos**). Mínimo:

| Variável | Valor |
|---|---|
| `VS_APP_NAME` | Nome do app da plataforma (ex.: `vibe-studio`) |
| `VS_PLATFORM_ADMINS` | E-mails, separados por vírgula, de quem pode criar áreas |
| `VS_LLM_ENDPOINT` | Endpoint do Claude anotado no passo 2 |
| `VS_WAREHOUSE_ID` | Warehouse da plataforma (vazio = o primeiro serverless) |
| `VS_GITHUB_AUTH` | `app` ou `token` |
| `VS_GITHUB_APP_ID`, `VS_GITHUB_INSTALLATION_ID` | Só com `app` |
| `VS_TEMPLATE_REPO` | `<org>/vibe-studio-app-template` |
| `VS_TECH_REVIEW_TEAM` | Time de revisão técnica, ex.: `@<org>/time-ti` |
| `VS_DEFAULT_REPO_VISIBILITY` | `private` (exige GitHub Team/Pro/Enterprise) ou `public` |
| `VS_RELEASE_REQUIRED_REVIEWS` | `1` (deixe assim em produção) |
| `VS_WORKSPACE_ROOT` | Deixe vazio: o instalador usa a pasta do SP do app, que é privada ([por quê](CONFIGURACAO.md#5-variáveis-da-instalação)) |

`VS_STAGING_DEPLOY_CLIENT_IDS` e `VS_PROD_DEPLOY_CLIENT_IDS` são preenchidas no passo 7. A lista
completa de variáveis está em [CONFIGURACAO.md](CONFIGURACAO.md#5-variáveis-da-instalação).

## 6. Rodar o preflight

```bash
make preflight PROFILE=<perfil> CONFIG=scripts/instalacao.env
```

O preflight confere autenticação, metastore, `enable_obo_user_apps`, Databricks Apps, endpoint,
warehouse, variáveis e formato do pool. Cada problema aparece com `✘` e a correção (`→`).

Nesta primeira rodada, é esperado que falhem só `VS_STAGING_DEPLOY_CLIENT_IDS` e
`VS_PROD_DEPLOY_CLIENT_IDS`. Anote a linha **`✔ Instalação vsXXXXXXXX`**: é o `VS_INSTALLATION_ID`.
**Grave esse valor em `scripts/instalacao.env`** (`VS_INSTALLATION_ID=vsXXXXXXXX`). Ele é calculado a
partir do workspace e do nome do app e **nunca deve mudar** depois da instalação.

## 7. Criar o pool de service principals de deploy (admin da conta)

O GitHub Actions de cada app implanta staging e prod com service principals (SPs) de um **pool** por
ambiente, autenticados por OIDC, sem segredo. O Terraform em `infra/terraform` cria esses SPs, atribui
aos workspaces e concede os entitlements `workspace_access` e `databricks_sql_access`:

```bash
cd infra/terraform
cp terraform.tfvars.example terraform.tfvars   # preencha: account id, <perfil-conta>, installation_id
                                               # (o VS_INSTALLATION_ID do passo 6), hosts, IDs e perfis
                                               # dos workspaces de staging e prod, pool_size
cp backend.tf.example backend.tf               # estado remoto (recomendado): ajuste bucket, key e região
terraform init && terraform apply
terraform output -raw VS_STAGING_DEPLOY_CLIENT_IDS
terraform output -raw VS_PROD_DEPLOY_CLIENT_IDS
cd ../..
```

> **Estado do Terraform.** Sem `backend.tf`, o estado fica só na máquina de quem aplicou e se perde com ela.
> O exemplo usa S3 com versionamento, criptografia e lock nativo (`use_lockfile`, Terraform ≥ 1.10). Se você já
> aplicou com estado local, crie o `backend.tf` e rode `terraform init -migrate-state`. O estado não tem
> segredos, mas tem IDs dos SPs: restrinja o bucket à TI.

Copie as duas saídas (formato `applicationId:idNumérico`, separados por vírgula) para
`scripts/instalacao.env`. Um mesmo SP **não pode** estar nos dois pools.

Cada SP do pool precisa de **`CAN_USE`** no SQL Warehouse do seu ambiente: SPs de staging no
warehouse do workspace de teste, SPs de prod no do workspace oficial. Se o grupo `users` já tem
`CAN_USE` nesse warehouse (como no *Serverless Starter Warehouse*), não há nada a fazer. Senão, conceda
por SP:

```bash
databricks permissions update warehouses <warehouse-id> -p <perfil-do-ambiente> \
  --json '{"access_control_list":[{"service_principal_name":"<applicationId>","permission_level":"CAN_USE"}]}'
```

> Use `update` (acrescenta). **Não use `set-permissions`**: ele substitui a lista inteira e remove o
> acesso de quem já usa o warehouse. `CAN_MANAGE` não é necessário. O SP de cada app gerado recebe
> `CAN_USE` sozinho, pelo recurso do bundle.

Cada SP atende até 18 projetos (`VS_DEPLOY_PROJECTS_PER_SP`; o limite da Databricks é 20). Para mais
projetos, aumente `pool_size` e rode `terraform apply` de novo.

> Já tem SPs de deploy? Você pode usá-los no lugar do Terraform. Eles precisam de atribuição `USER` aos
> workspaces de staging/prod com `workspace_access` + `databricks_sql_access`, `CAN_USE` no warehouse e
> nenhum papel de admin nem grant de Unity Catalog.

## 8. Gravar a credencial do GitHub no secret scope

```bash
databricks secrets create-scope vibe-studio -p <perfil>          # se ainda não existir
databricks secrets put-secret vibe-studio github-token -p <perfil>
```

O segundo comando pede o valor interativamente (não fica no histórico do shell). Cole a **chave privada
`.pem` inteira** do GitHub App, ou o PAT. Restrinja o scope: só admins com `MANAGE`. O instalador dá `READ`
ao app.

## 9. Instalar

```bash
make deploy PROFILE=<perfil> TARGET=prod CONFIG=scripts/instalacao.env
```

As 6 etapas do instalador:

| Etapa | O que faz |
|---|---|
| 1 Preflight | O mesmo do passo 6 |
| 2 Secret scope | Cria o scope, se não existir, e confere a credencial do GitHub. Se faltar, para e mostra o comando |
| 3 Lakebase | Cria o projeto Lakebase (`VS_LAKEBASE_PROJECT`, escala a zero), se não existir, e resolve branch, banco e endpoint |
| 4 Build | Monta `build/app`: backend, interface compilada, contratos e dependências com hash |
| 5 Deploy | Gera o `app.yaml` (sem segredos), valida e implanta o bundle (`databricks.yml`) e inicia o app |
| 6 Verificação | Cria a pasta das prévias (padrão: `/Workspace/Users/<SP do app>/vibe-studio`) com `CAN_MANAGE` para o SP do app e chama `/api/health` |

No fim aparecem a URL da plataforma (`Vibe Studio instalado: https://…databricksapps.com`) e o
**SP do app**. O instalador é idempotente: para atualizar a plataforma, rode o mesmo comando de novo.

**Obrigatório se staging ou prod ficarem em outro workspace** (recomendado sempre): atribua o SP do app
aos workspaces de staging e prod, com `USER` + `workspace_access` + `databricks_sql_access`. Assim a
plataforma confere os pré-requisitos e os warehouses das áreas. Preencha `platform_app_sp_application_id`
em `infra/terraform/terraform.tfvars` com o SP do app e rode `terraform apply` de novo. Depois, o SP do app
precisa de permissão **`CAN_MONITOR` ou maior** em cada warehouse que as áreas vão usar nesses workspaces.
Se o grupo `users` já tem `CAN_USE` no warehouse (padrão do warehouse serverless), não há nada a fazer.
Senão, liste os warehouses em `platform_warehouse_ids` (em `staging` e/ou `prod` do `terraform.tfvars`),
rode `terraform apply` e execute os comandos de `terraform output conceder_warehouses_plataforma`
(a permissão vem de `platform_warehouse_permission`, padrão `CAN_MONITOR`). Equivale a, por warehouse:

```bash
databricks permissions update warehouses <warehouse-id> -p <perfil-do-ambiente> \
  --json '{"access_control_list":[{"service_principal_name":"<SP do app>","permission_level":"CAN_MONITOR"}]}'
```

## 10. Conferir a instalação

```bash
TOKEN=$(databricks auth token -p <perfil> | jq -r .access_token)
URL=$(databricks apps get <VS_APP_NAME> -p <perfil> -o json | jq -r .url)
curl -s -H "Authorization: Bearer $TOKEN" "$URL/api/health"   # {"status":"ok","checks":{"database":"ok","oboApps":"ok","workspaceRoot":"ok"}}
curl -s -H "Authorization: Bearer $TOKEN" "$URL/api/config"   # authMode=databricks_apps, llmAvailable=true, githubConfigured=true
```

Abra a URL no navegador com um usuário de `VS_PLATFORM_ADMINS`. A tela inicial deve oferecer
**"Nova área"**. Se algo falhar, veja [TROUBLESHOOTING.md](TROUBLESHOOTING.md#instalação).

## 11. Primeira área e primeiro projeto

1. **Crie uma área** (ex.: "Comercial"). Informe a conta ou organização GitHub e, em "Opções avançadas",
   os workspaces e warehouses de teste e oficial e o time de revisão técnica. Veja
   [CONFIGURACAO.md](CONFIGURACAO.md#4-áreas).
2. **Dê os papéis às pessoas da área** (maker, revisão técnica, aprovação do negócio). Veja
   [GUIA-DA-TI.md](GUIA-DA-TI.md#pessoas-e-papéis-da-área).
3. Um maker **cria um projeto**. Em cerca de 1 minuto o repositório é gerado e a etapa 2 começa.
4. A plataforma mostra **"Aguardando a equipe de tecnologia liberar a publicação deste projeto"**. A TI
   (admin da conta) roda o script de liberação. Veja
   [GUIA-DA-TI.md](GUIA-DA-TI.md#liberar-a-publicação-de-um-projeto-novo):

   ```bash
   infra/scripts/publicar-credencial.sh --repo <org>/<slug> --account-profile <perfil-conta> \
     --installation-id <VS_INSTALLATION_ID> \
     --pool-staging "<VS_STAGING_DEPLOY_CLIENT_IDS>" --pool-prod "<VS_PROD_DEPLOY_CLIENT_IDS>" \
     --allowed-owners "<org>" --platform-url "$URL" --platform-profile <perfil> --dry-run
   # sem --dry-run para aplicar
   ```

A partir daqui, o fluxo é o do [Guia do usuário](GUIA-DO-USUARIO.md).

## Atualizar e desinstalar

- **Atualizar:** baixe a nova versão do código e rode `make deploy ...` de novo. As migrações do banco
  rodam ao iniciar o app. **Não mude** `VS_APP_NAME` nem `VS_INSTALLATION_ID`.
- **Vindo de uma versão anterior que usava `/Workspace/Shared/vibe-studio`:** deixe `VS_WORKSPACE_ROOT` vazio,
  reinstale (as prévias passam para a pasta do SP do app) e confira que o `/api/health` mostra
  `"workspaceRoot":"ok"`. Depois, verifique se a pasta antiga ainda existe e apague-a:

  ```bash
  databricks workspace get-status /Workspace/Shared/vibe-studio -p <perfil>      # existe?
  databricks workspace delete /Workspace/Shared/vibe-studio --recursive -p <perfil>
  ```
- **Desinstalar:** pare e remova o app (`databricks apps delete <VS_APP_NAME> -p <perfil>`), o projeto
  Lakebase (veja o aviso abaixo), o secret scope
  (`databricks secrets delete-scope vibe-studio -p <perfil>`) e os **service principals na conta** (veja abaixo). Os repositórios e apps dos projetos (`<slug>-dev`, `-stg` e o de prod) **não** são
  removidos automaticamente.

> **Service principals: apague também na conta.** Remover um SP de um workspace não o apaga da conta, e o
> segredo OAuth dele continua ativo (`databricks service-principals delete`, sem `account`, só tira o SP do
> workspace). Na desinstalação:
>
> - **SPs do pool de deploy:** antes de tudo, **guarde a lista** com `terraform output -json pool > pool-removido.json`
>   (ela traz os `applicationId`). Depois, `terraform destroy` em `infra/terraform` **apaga-os na conta**, junto com as
>   federation policies dos projetos. Instalação feita com uma versão anterior do `infra/terraform`: rode
>   `terraform apply` uma vez **antes** do `destroy` (só atualiza o state; senão o `destroy` apenas desativa os SPs).
>   Se um `destroy` antigo já rodou, os SPs ficaram **desativados** na conta: apague-os pelo `applicationId`, como
>   abaixo.
> - **SPs criados à mão** (por exemplo, um SP de deploy antigo ou de teste): apague **um a um, pelo
>   `applicationId` que você já conhece** do registro da TI (ou de `terraform output pool`, se vieram do pool).
>   O `delete` recebe o **ID numérico da conta** (campo `id`), não o `applicationId`: (1) ache o `id` desse
>   `applicationId` exato, (2) apague por esse `id`, (3) repita o `list`, que deve voltar `[]`:
>
> ```bash
> databricks account service-principals list -p <perfil-conta> \
>   --filter 'applicationId eq "<applicationId conhecido>"' -o json | jq -r '.[] | "\(.id) \(.displayName)"'
> databricks account service-principals delete <id-numérico> -p <perfil-conta>
> ```
>
> **Nunca apague em lote pelo resultado de um filtro por nome** (ex.: `displayName co "vibe"`). Ele serve só
> para *listar* e conferir, porque pode trazer o SP do app ativo da plataforma (`app-<código> <VS_APP_NAME>`),
> SPs de outra instalação ou de outros sistemas da empresa com o mesmo trecho no nome. O SP do app da
> plataforma é gerenciado pelo Databricks Apps e some junto com o app (observado na v1): não o apague à mão.
> Os SPs do pool criados pelo Terraform se chamam `vibe-<VS_INSTALLATION_ID>-deploy-<ambiente>-<n>`. No fim,
> confira na conta, **por `applicationId`**, cada SP removido (os do `pool-removido.json` e os manuais):
> `databricks account service-principals list -p <perfil-conta> --filter 'applicationId eq "<applicationId>"'`
> deve voltar `[]`. Se algum ainda aparecer (inclusive desativado), apague-o pelo passo manual acima.
>
> A remoção na conta pelo `terraform destroy` (`disable_as_user_deletion = false`) ainda **não foi validada com
> um destroy real** na v1. Por isso a conferência por `applicationId` e o passo manual são obrigatórios.

> **Lakebase: remoção em duas fases.** `databricks postgres delete-project projects/<VS_LAKEBASE_PROJECT> -p <perfil>`
> faz um *soft delete*: o projeto fica recuperável por **7 dias** (`databricks postgres undelete-project`) e só
> depois é apagado de vez (o `purge_time` aparece em `databricks postgres get-project`). A documentação da
> Databricks não diz se o armazenamento é cobrado durante esses 7 dias. Como os dados continuam existindo, conte
> com cobrança de armazenamento até a remoção definitiva e confira em `system.billing.usage`
> (`billing_origin_product = 'LAKEBASE'`). Se não precisar recuperar nada, apague de vez na hora com
> `--purge`, que é **irreversível**:
>
> ```bash
> databricks postgres delete-project projects/<VS_LAKEBASE_PROJECT> --purge -p <perfil>
> ```
>
> Use `--purge` **na primeira remoção**. Num projeto que já está em soft delete, `delete-project --purge`
> responde `not found` (observado na v1): ele só some de vez no `purge_time`. Para antecipar, seria preciso
> `undelete-project` e depois `delete-project --purge` (caminho não testado).

