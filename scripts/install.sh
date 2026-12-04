#!/usr/bin/env bash
# Instalador do Databricks Vibe Studio como Databricks App.
#
#   scripts/install.sh --profile <perfil> [--target test|prod] [--config instalacao.env]
#                      [--preflight-only] [--skip-build]
#
# Etapas: 1) preflight do workspace  2) secret scope  3) Lakebase  4) build  5) bundle deploy + run
#         6) pasta de trabalho e verificação de saúde.
# Configuração: variáveis em --config (veja scripts/instalacao.env.example) ou no ambiente.
# Nenhum segredo é lido deste script: o token/chave do GitHub é gravado por você no secret scope.
set -euo pipefail

raiz="$(cd "$(dirname "$0")/.." && pwd)"
perfil="" alvo="test" config="" so_preflight=false pular_build=false
while [[ $# -gt 0 ]]; do
  case "$1" in
    --profile) perfil="$2"; shift 2 ;;
    --target) alvo="$2"; shift 2 ;;
    --config) config="$2"; shift 2 ;;
    --preflight-only) so_preflight=true; shift ;;
    --skip-build) pular_build=true; shift ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) echo "Opção desconhecida: $1"; exit 2 ;;
  esac
done
[[ -n "$perfil" ]] || { echo "Informe --profile <perfil do ~/.databrickscfg>"; exit 2; }
if [[ -n "$config" ]]; then
  [[ -f "$config" ]] || { echo "Arquivo de configuração não encontrado: $config"; exit 2; }
  set -a; # shellcheck disable=SC1090
  source "$config"; set +a
fi

# Padrões (sobrescreva no arquivo de configuração)
: "${VS_APP_NAME:=vibe-studio}"
: "${VS_SECRET_SCOPE:=vibe-studio}"
: "${VS_GITHUB_SECRET_KEY:=github-token}"
: "${VS_LLM_ENDPOINT:=databricks-claude-opus-5-5}"
: "${VS_LAKEBASE_PROJECT:=vibe-studio}"
: "${VS_WORKSPACE_ROOT:=}"   # vazio = pasta do SP do app (recomendado)
: "${VS_WAREHOUSE_ID:=}"

db() { databricks "$@" -p "$perfil"; }
ok() { printf '  \033[32m✔\033[0m %s\n' "$*"; }
falha() { printf '  \033[31m✘\033[0m %s\n' "$1"; [[ -n "${2:-}" ]] && printf '    → %s\n' "$2"; erros=$((erros + 1)); }
etapa() { printf '\n\033[1m%s\033[0m\n' "$*"; }
erros=0

for bin in databricks jq uv npm; do
  command -v "$bin" >/dev/null || { echo "Pré-requisito ausente: $bin"; exit 2; }
done

# ---------------------------------------------------------------------------------------------
etapa "1/6 Preflight do workspace (perfil $perfil)"
eu=$(db current-user me -o json 2>/dev/null | jq -r '.userName // empty') || true
if [[ -z "$eu" ]]; then
  falha "Não autenticado no perfil $perfil" "databricks auth login --profile $perfil"
  exit 1
fi
ok "Autenticado como $eu"

ws_id=$(db metastores current -o json 2>/dev/null | jq -r '.workspace_id // empty')
if [[ -n "$ws_id" ]]; then ok "Unity Catalog: metastore atribuído (workspace $ws_id)"
else falha "Workspace sem metastore do Unity Catalog" "Atribua um metastore no console da conta (Catalog → Metastores)"; fi

obo=$(db workspace-settings-v2 get-public-workspace-setting enable_obo_user_apps -o json 2>/dev/null | jq -r '.effective_boolean_val.value // false')
if [[ "$obo" == "true" ]]; then ok "Apps com autorização do usuário (enable_obo_user_apps) habilitado"
else falha "enable_obo_user_apps desligado: apps com user_api_scopes falham com 403 'user token passthrough feature is not enabled'" \
  "databricks workspace-settings-v2 patch-public-workspace-setting enable_obo_user_apps -p $perfil --json '{\"name\":\"enable_obo_user_apps\",\"boolean_val\":{\"value\":true}}'  (aguarde ~2 min)"; fi

if db apps list -o json >/dev/null 2>&1; then ok "Databricks Apps disponível"
else falha "API de Databricks Apps indisponível neste workspace" "Verifique se Databricks Apps está habilitado (região/plano)"; fi

estado_ep=$(db serving-endpoints get "$VS_LLM_ENDPOINT" -o json 2>/dev/null | jq -r '.state.ready // empty')
if [[ "$estado_ep" == "READY" ]]; then ok "Endpoint do modelo $VS_LLM_ENDPOINT pronto"
else falha "Endpoint $VS_LLM_ENDPOINT não encontrado ou não READY" "Liste: databricks serving-endpoints list -p $perfil | grep -i claude; ajuste VS_LLM_ENDPOINT"; fi

if [[ -z "$VS_WAREHOUSE_ID" ]]; then
  VS_WAREHOUSE_ID=$(db warehouses list -o json 2>/dev/null | jq -r '[.[] | select(.enable_serverless_compute == true)][0].id // empty')
fi
if [[ -n "$VS_WAREHOUSE_ID" ]] && db warehouses get "$VS_WAREHOUSE_ID" -o json >/dev/null 2>&1; then ok "SQL Warehouse $VS_WAREHOUSE_ID"
else falha "SQL Warehouse não encontrado" "Defina VS_WAREHOUSE_ID com o ID de um warehouse (serverless recomendado)"; fi

for v in VS_TEMPLATE_REPO VS_TECH_REVIEW_TEAM VS_PLATFORM_ADMINS VS_STAGING_DEPLOY_CLIENT_IDS VS_PROD_DEPLOY_CLIENT_IDS; do
  if [[ -n "${!v:-}" ]] || [[ "$alvo" == "test" && "$v" =~ ^VS_(TEMPLATE_REPO|TECH_REVIEW_TEAM|PLATFORM_ADMINS)$ ]]; then ok "$v definido"
  else falha "$v não definido" "Preencha em $( [[ -n "$config" ]] && echo "$config" || echo 'scripts/instalacao.env' ) (veja scripts/instalacao.env.example)"; fi
done

if db secrets list-secrets "$VS_SECRET_SCOPE" -o json 2>/dev/null | jq -e --arg k "$VS_GITHUB_SECRET_KEY" '.[] | select(.key == $k)' >/dev/null; then
  ok "Credencial do GitHub presente em $VS_SECRET_SCOPE/$VS_GITHUB_SECRET_KEY"
  tem_segredo=true
else
  tem_segredo=false
  echo "  • Credencial do GitHub ainda não está em $VS_SECRET_SCOPE/$VS_GITHUB_SECRET_KEY (criada na etapa 2)"
fi

# Identificador curto e estável da instalação (marca as federation policies criadas pela plataforma).
: "${VS_INSTALLATION_ID:=vs$(printf '%s' "${ws_id}:${VS_APP_NAME}" | shasum -a 256 | cut -c1-8)}"
if [[ "$VS_INSTALLATION_ID" =~ ^[a-z0-9]{4,12}$ ]]; then ok "Instalação $VS_INSTALLATION_ID"
else falha "VS_INSTALLATION_ID inválido: $VS_INSTALLATION_ID" "Use 4 a 12 caracteres [a-z0-9] (ou deixe vazio para gerar)"; fi

for v in VS_STAGING_DEPLOY_CLIENT_IDS VS_PROD_DEPLOY_CLIENT_IDS; do
  [[ -z "${!v:-}" ]] && continue
  IFS=',' read -ra itens <<<"${!v}"
  for it in "${itens[@]}"; do
    [[ "$it" =~ ^[0-9a-f-]{36}:[0-9]+$ ]] || falha "$v: '$it' fora do formato applicationId:idNumérico" "Use a saída do infra/terraform (terraform output $v)"
  done
done

if (( erros > 0 )); then echo; echo "Preflight com $erros problema(s). Corrija e rode de novo."; exit 1; fi
$so_preflight && { echo; echo "Preflight OK."; exit 0; }

# ---------------------------------------------------------------------------------------------
etapa "2/6 Secret scope $VS_SECRET_SCOPE"
if db secrets list-scopes -o json | jq -e --arg s "$VS_SECRET_SCOPE" '.[] | select(.name == $s)' >/dev/null; then ok "Scope existe"
else db secrets create-scope "$VS_SECRET_SCOPE" && ok "Scope criado"; fi
if ! $tem_segredo; then
  echo "  Grave a credencial do GitHub (PAT fine-grained ou chave privada do GitHub App). Ela não é exibida:"
  echo "    databricks secrets put-secret $VS_SECRET_SCOPE $VS_GITHUB_SECRET_KEY -p $perfil"
  echo "  Depois rode o instalador de novo."
  exit 1
fi

# ---------------------------------------------------------------------------------------------
etapa "3/6 Banco da plataforma (Lakebase $VS_LAKEBASE_PROJECT)"
if ! db postgres get-project "projects/$VS_LAKEBASE_PROJECT" -o json >/dev/null 2>&1; then
  echo "  Criando projeto Lakebase (autoscaling, escala a zero)…"
  db postgres create-project "$VS_LAKEBASE_PROJECT" --json "{\"spec\": {\"display_name\": \"Vibe Studio\"}}" -o json >/dev/null
fi
branch=$(db postgres list-branches "projects/$VS_LAKEBASE_PROJECT" -o json | jq -r '[.[] | select(.status.default == true or .is_default == true)][0].name // .[0].name')
database=$(db postgres list-databases "$branch" -o json | jq -r '[.[] | select((.status.postgres_database // .spec.postgres_database // "") == "databricks_postgres")][0].name // .[0].name')
[[ -n "$branch" && -n "$database" && "$branch" != null && "$database" != null ]] || { falha "Não consegui resolver branch/database do Lakebase"; exit 1; }
endpoint=$(db postgres list-endpoints "$branch" -o json | jq -r '[.[] | select((.status.endpoint_type // .spec.endpoint_type) == "ENDPOINT_TYPE_READ_WRITE")][0].name // empty')
[[ -n "$endpoint" ]] || { falha "Branch $branch sem endpoint de leitura/escrita"; exit 1; }
ok "Branch $branch"
ok "Database $database"
ok "Endpoint $endpoint"

# ---------------------------------------------------------------------------------------------
etapa "4/6 Build do artefato"
if $pular_build && [[ -f "$raiz/build/app/web/index.html" ]]; then ok "Usando build/app existente"
else "$raiz/scripts/build-app.sh" | sed 's/^/  /'; fi

# ---------------------------------------------------------------------------------------------
etapa "5/6 Deploy (bundle, target $alvo)"
export BUNDLE_VAR_app_name="$VS_APP_NAME"
export BUNDLE_VAR_llm_endpoint="$VS_LLM_ENDPOINT"
export BUNDLE_VAR_warehouse_id="$VS_WAREHOUSE_ID"
export BUNDLE_VAR_secret_scope="$VS_SECRET_SCOPE"
export BUNDLE_VAR_github_secret_key="$VS_GITHUB_SECRET_KEY"
export BUNDLE_VAR_lakebase_branch="$branch"
export BUNDLE_VAR_lakebase_database="$database"
[[ -n "${VS_APP_USERS_GROUP:-}" ]] && export BUNDLE_VAR_app_users_group="$VS_APP_USERS_GROUP"

# Pasta de trabalho das prévias: por padrão, dentro da pasta do SP do app (só ele e os admins do workspace
# têm acesso). /Workspace/Shared herda users:CAN_MANAGE, e qualquer usuário poderia alterar o código das
# prévias. Na 1ª instalação o SP ainda não existe: implanta, descobre o SP e reimplanta com a pasta certa.
sp_atual=$(db apps get "$VS_APP_NAME" -o json 2>/dev/null | jq -r '.service_principal_client_id // empty' || true)
raiz_automatica=false
if [[ -z "$VS_WORKSPACE_ROOT" ]]; then
  raiz_automatica=true
  [[ -n "$sp_atual" ]] && VS_WORKSPACE_ROOT="/Workspace/Users/$sp_atual/vibe-studio"
elif [[ "$VS_WORKSPACE_ROOT" == /Workspace/Shared* ]]; then
  falha "VS_WORKSPACE_ROOT em /Workspace/Shared herda users:CAN_MANAGE (qualquer usuário altera as prévias)" \
    "Deixe VS_WORKSPACE_ROOT vazio (usa a pasta do SP do app) ou use uma pasta com ACL restrita"
  exit 1
fi

# app.yaml do artefato: comando e variáveis (só as preenchidas; o runtime recusa env sem valor).
: "${VS_GITHUB_AUTH:=app}"
yaml_str() { printf "'%s'" "${1//\'/\'\'}"; }
gerar_app_yaml() {
{
  echo "# Gerado por scripts/install.sh. Não contém segredos (a credencial vem do recurso github-secret)."
  echo "command: ['python', '-m', 'vibe_studio']"
  echo "env:"
  for par in VS_AUTH_MODE=databricks_apps VS_WEB_DIST=web VS_CONTRACTS_DIR=contracts VS_DATABASE_URL=lakebase \
             VS_LLM_PROVIDER=databricks "LAKEBASE_ENDPOINT=$endpoint"; do
    echo "  - name: ${par%%=*}"; echo "    value: $(yaml_str "${par#*=}")"
  done
  for par in VS_LLM_ENDPOINT:serving-endpoint VS_DEFAULT_WAREHOUSE_ID:sql-warehouse; do
    echo "  - name: ${par%%:*}"; echo "    valueFrom: ${par#*:}"
  done
  if [[ "$VS_GITHUB_AUTH" == "app" ]]; then echo "  - name: VS_GITHUB_APP_PRIVATE_KEY"; else echo "  - name: VS_GITHUB_TOKEN"; fi
  echo "    valueFrom: github-secret"
  for var in VS_GITHUB_AUTH VS_GITHUB_APP_ID VS_GITHUB_INSTALLATION_ID VS_TEMPLATE_REPO VS_TECH_REVIEW_TEAM \
             VS_DEFAULT_REPO_VISIBILITY VS_RELEASE_REQUIRED_REVIEWS \
             VS_STAGING_DEPLOY_CLIENT_IDS VS_PROD_DEPLOY_CLIENT_IDS VS_PLATFORM_ADMINS VS_WORKSPACE_ROOT \
             VS_INSTALLATION_ID VS_LLM_EFFORT VS_SYNC_INTERVAL_SECONDS VS_PREVIEW_IDLE_HOURS; do
    [[ -n "${!var:-}" ]] || continue
    echo "  - name: $var"; echo "    value: $(yaml_str "${!var}")"
  done
} > "$raiz/build/app/app.yaml"
ok "app.yaml gerado ($(grep -c '  - name:' "$raiz/build/app/app.yaml") variáveis${VS_WORKSPACE_ROOT:+, prévias em $VS_WORKSPACE_ROOT})"
}
implantar() {
  (cd "$raiz" && databricks bundle validate --strict -t "$alvo" -p "$perfil" >/dev/null) && ok "Bundle válido"
  (cd "$raiz" && databricks bundle deploy -t "$alvo" -p "$perfil" --auto-approve) 2>&1 | sed 's/^/  /'
  (cd "$raiz" && databricks bundle run vibe_studio -t "$alvo" -p "$perfil") 2>&1 | tail -5 | sed 's/^/  /'
}
gerar_app_yaml
implantar
if $raiz_automatica && [[ -z "$VS_WORKSPACE_ROOT" ]]; then
  sp_atual=$(db apps get "$VS_APP_NAME" -o json | jq -r '.service_principal_client_id')
  VS_WORKSPACE_ROOT="/Workspace/Users/$sp_atual/vibe-studio"
  echo "  1ª instalação: SP do app criado ($sp_atual); reimplantando com a pasta de prévias dele."
  gerar_app_yaml
  implantar
fi

# ---------------------------------------------------------------------------------------------
etapa "6/6 Pasta de trabalho e verificação"
app=$(db apps get "$VS_APP_NAME" -o json)
url=$(jq -r '.url' <<<"$app")
estado=$(jq -r '.app_status.state' <<<"$app")
sp_app=$(jq -r '.service_principal_client_id' <<<"$app")
[[ "$estado" == "RUNNING" ]] && ok "App $VS_APP_NAME RUNNING" || falha "App em estado $estado" "databricks apps logs $VS_APP_NAME -p $perfil"
if [[ "$VS_WORKSPACE_ROOT" == "/Workspace/Users/$sp_app/"* ]]; then
  # Pasta do próprio SP: ele já é dono; usuários comuns não enxergam nem alteram.
  ok "Prévias em $VS_WORKSPACE_ROOT (pasta do SP do app; sem acesso de outros usuários)"
else
  db workspace mkdirs "$VS_WORKSPACE_ROOT" && ok "Pasta $VS_WORKSPACE_ROOT"
  db workspace update-permissions directories "$(db workspace get-status "$VS_WORKSPACE_ROOT" -o json | jq -r .object_id)" \
    --json "{\"access_control_list\":[{\"service_principal_name\":\"$sp_app\",\"permission_level\":\"CAN_MANAGE\"}]}" >/dev/null \
    && ok "SP do app ($sp_app) com CAN_MANAGE em $VS_WORKSPACE_ROOT (confira se a pasta não herda acesso de users)"
fi
token=$(databricks auth token -p "$perfil" 2>/dev/null | jq -r '.access_token // empty' || true)
if [[ -n "$token" ]]; then
  saude=$(curl -sS -m 30 -H "Authorization: Bearer $token" "$url/api/health" || true)
  if jq -e '.status' >/dev/null 2>&1 <<<"$saude"; then ok "Saúde: $(jq -c '{status, checks}' <<<"$saude")"
  else falha "/api/health não respondeu como esperado" "databricks apps logs $VS_APP_NAME -p $perfil"; fi
fi

echo
echo "Vibe Studio instalado: $url"
echo "SP do app: $sp_app"
echo "Credenciais de deploy de cada projeto: a TI libera com infra/scripts/publicar-credencial.sh (admin da conta)."
(( erros == 0 )) || exit 1
