# Infra: instalação da plataforma

| Caminho | Para quê |
|---|---|
| `../databricks.yml` | Bundle da plataforma (Databricks App `vibe-studio` + recursos: endpoint Claude, warehouse, secret do GitHub, Lakebase) |
| `../scripts/build-app.sh` | Monta `build/app` (backend Python + SPA compilada + contratos + `requirements.txt` com hashes) |
| `../scripts/install.sh` | Instalador: preflight → secret scope → Lakebase → build → deploy → verificação |
| `../scripts/instalacao.env.example` | Configuração do instalador (sem segredos) |
| `terraform/` | **Infra da instalação** (opcional, admin da conta): pool de SPs de deploy por ambiente, entitlements e atribuições a workspaces. A plataforma **não** recebe papel na conta |
| `scripts/publicar-credencial.sh` | **Liberação de cada projeto pela TI** (admin da conta): cria as federation policies OIDC do repositório nos SPs do pool, com conferências fail-closed (owner permitido, topic, repo.id registrado na plataforma, pool por ambiente) |
| `docker/` | Imagem para instalação fora do Databricks Apps (AWS ECS/Fargate + ALB OIDC) |
| `monitoring/` | Consulta para alerta de auditoria (credenciais/federation policies dos SPs de deploy) |

## Ordem da instalação

1. **Pré-requisitos dos workspaces** (plataforma, staging, prod): metastore do Unity Catalog e
   `enable_obo_user_apps=true`. O instalador confere: `scripts/install.sh --profile <p> --preflight-only`.
2. **Repositório template**: crie a partir de `templates/app-template` (ou faça fork do template publicado),
   marque como *template* e crie a event policy de `pull_request_target` (veja `templates/app-template/terraform/README.md`).
3. **GitHub App** (recomendado) instalado na org, ou PAT fine-grained. Grave a chave/token no secret scope:
   `databricks secrets put-secret vibe-studio github-token -p <perfil>`.
4. **Pool de SPs de deploy**: `cd infra/terraform && terraform apply`. Use **estado remoto** antes do
   primeiro apply (`backend.tf.example` → `backend.tf`, S3 com lock nativo); o estado local some com a máquina. Copie as saídas para `scripts/instalacao.env`.
   Se o grupo `users` não tiver `CAN_USE` no warehouse de staging/prod, conceda a cada SP do pool (no
   workspace do seu ambiente), sem substituir o ACL:
   `databricks permissions update warehouses <id> -p <perfil> --json '{"access_control_list":[{"service_principal_name":"<appId>","permission_level":"CAN_USE"}]}'`
5. **Plataforma**: `scripts/install.sh --profile <perfil> --target prod --config scripts/instalacao.env`.
6. **SP da plataforma nos workspaces de staging/prod** (necessário quando staging ou prod ficam em **outro
   workspace**: preflight, validação do warehouse da área e URL dos apps). Preencha
   `platform_app_sp_application_id` e, por ambiente, `platform_warehouse_ids` em `infra/terraform/terraform.tfvars`
   e rode `terraform apply` de novo. O SP recebe: atribuição **USER** + `workspace_access` + `databricks_sql_access`
   (sem admin, sem grants de dados) e, nos warehouses das áreas, permissão **≥ `CAN_MONITOR`**
   (`platform_warehouse_permission`, padrão `CAN_MONITOR`; `CAN_USE` já serve se o grupo `users` tiver).
   O mínimo não foi medido isoladamente; a mensagem da API ("not authorized to use or monitor") indica que
   `CAN_VIEW` não basta. A permissão é concedida por PATCH, sem substituir o ACL:
   rode os comandos de `terraform output conceder_warehouses_plataforma`.
7. **A cada projeto novo**, quando a plataforma mostrar "Aguardando a equipe de tecnologia liberar a
   publicação", a TI roda `infra/scripts/publicar-credencial.sh --repo <owner/repo> ...` (veja `--help`).
   Criar federation policies exige **admin da conta**, privilégio que a plataforma não tem por desenho.
   Evolução documentada (não na v1): modo por owner com sub OIDC customizado, só para org dedicada.

Atualizar a plataforma: repita o passo 5 (idempotente).

## Desinstalar (SPs de deploy)

`terraform destroy` em `infra/terraform` **apaga na conta** os SPs do pool (e as federation policies publicadas por
`publicar-credencial.sh`), porque o recurso usa `disable_as_user_deletion = false`; o padrão do provider de conta
seria só desativar. O SP da plataforma (`platform_app_sp_application_id`) é lido por `data` e **não** é apagado: ele
some com `databricks apps delete` do app da plataforma. Atenção: `databricks service-principals delete` no
**workspace** só tira o SP do workspace; a identidade (e qualquer segredo OAuth) continua ativa na conta. Confira
sempre na conta: `databricks account service-principals list --filter 'displayName co "vibe-<installation_id>-deploy"'` → `[]`.
O `destroy` usa o valor gravado no state: em instalação feita antes desta mudança, rode `terraform apply` uma vez
(atualiza só o state, sem mexer nos SPs) **antes** do `destroy`. Se uma instalação antiga já rodou `destroy`, os SPs ficaram **desativados**: apague-os com
`databricks account service-principals delete <id>`.
