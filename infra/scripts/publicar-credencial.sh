#!/usr/bin/env bash
# Libera a publicação (staging/prod) de um projeto do Vibe Studio (C5b): cria as federation policies OIDC
# do repositório nos SPs de deploy escolhidos pela plataforma. Executado pela TI com perfil de ADMIN DA
# CONTA, fora da plataforma (a API de federation policies exige account admin; a plataforma não tem
# acesso à conta).
#
#   infra/scripts/publicar-credencial.sh --repo <owner/repo> \
#       --account-profile <perfil admin da conta> --installation-id <VS_INSTALLATION_ID> \
#       --pool-staging "<appId:id,...>" --pool-prod "<appId:id,...>" \
#       --allowed-owners "<owner1,owner2>" \
#       --platform-url <https://vibe-studio-...databricksapps.com> --platform-profile <perfil workspace> \
#       [--dry-run]
#
# Conferências (fail-closed): owner permitido; topic vibe-studio-<installId>; repo.id e owner id iguais aos
# registrados na plataforma (GET /api/projects?repo=); SP de cada Environment pertence ao pool DAQUELE
# ambiente e nenhum SP está nos dois pools (F1). Idempotente: policy com o mesmo subject não é recriada.
#
# Depois: nada a fazer na interface. A plataforma (Syncer) vê VS_DEPLOY_CREDENTIALS=ready, limpa o
# "aguardando liberação" e roda de novo o deploy-staging que falhou por falta de credencial; o usuário
# também pode usar "Tentar instalar no teste de novo".
set -euo pipefail

repo="" perfil="" inst="" pool_stg="" pool_prod="" donos="" url_plat="" perfil_plat="" seco=false
while [[ $# -gt 0 ]]; do
  case "$1" in
    --repo) repo="$2"; shift 2 ;;
    --account-profile) perfil="$2"; shift 2 ;;
    --installation-id) inst="$2"; shift 2 ;;
    --pool-staging) pool_stg="$2"; shift 2 ;;
    --pool-prod) pool_prod="$2"; shift 2 ;;
    --allowed-owners) donos="$2"; shift 2 ;;
    --platform-url) url_plat="${2%/}"; shift 2 ;;
    --platform-profile) perfil_plat="$2"; shift 2 ;;
    --dry-run) seco=true; shift ;;
    -h|--help) sed -n '2,22p' "$0"; exit 0 ;;
    *) echo "Opção desconhecida: $1"; exit 2 ;;
  esac
done
for v in repo perfil inst pool_stg pool_prod donos url_plat perfil_plat; do
  [[ -n "${!v}" ]] || { echo "Parâmetro obrigatório ausente (veja --help)."; exit 2; }
done
erro() { echo "ERRO: $*" >&2; exit 1; }
[[ "$inst" =~ ^[a-z0-9]{4,12}$ ]] || erro "installation-id inválido"

# --- Pools: formato appId:id e nenhum SP nos dois pools (F1) -----------------------------------
valida_pool() {
  local nome="$1" lista="$2" it
  IFS=',' read -ra itens <<<"$lista"
  for it in "${itens[@]}"; do [[ "$it" =~ ^[0-9a-f-]{36}:[0-9]+$ ]] || erro "$nome: '$it' fora do formato applicationId:idNumérico"; done
}
valida_pool pool-staging "$pool_stg"; valida_pool pool-prod "$pool_prod"
id_no_pool() { tr ',' '\n' <<<"$2" | awk -F: -v a="$1" '$1 == a {print $2; exit}'; }
for it in $(tr ',' ' ' <<<"$pool_stg"); do
  [[ -z "$(id_no_pool "${it%%:*}" "$pool_prod")" ]] || erro "SP ${it%%:*} está nos pools de staging e de prod (F1)."
done

conta=$(awk -v p="[$perfil]" '$0==p{f=1;next} /^\[/{f=0} f && $1=="account_id"{print $3}' ~/.databrickscfg)
[[ -n "$conta" ]] || erro "não encontrei account_id no perfil $perfil"

# --- Repositório: owner permitido, topic da instalação ----------------------------------------
info=$(gh api "repos/$repo")
owner=$(jq -r .owner.login <<<"$info"); owner_id=$(jq -r .owner.id <<<"$info")
nome=$(jq -r .name <<<"$info"); repo_id=$(jq -r .id <<<"$info"); criado=$(jq -r .created_at <<<"$info")
tr ',' '\n' <<<"$donos" | awk '{print tolower($1)}' | grep -qx "$(tr '[:upper:]' '[:lower:]' <<<"$owner")" \
  || erro "owner $owner não está em --allowed-owners (F2)."
jq -e --arg t "vibe-studio-$inst" '.topics | index($t)' <<<"$info" >/dev/null \
  || erro "$repo não tem o topic vibe-studio-$inst (não é um projeto desta instalação)."

# --- Conferência com a plataforma: repo.id/ownerId registrados (F2) ---------------------------
token_plat=$(databricks auth token -p "$perfil_plat" | jq -r .access_token)
proj=$(curl -sS --fail -m 30 -H "Authorization: Bearer $token_plat" \
  --get --data-urlencode "repo=$owner/$nome" "$url_plat/api/projects") || erro "não consegui consultar a plataforma"
[[ "$(jq '.items | length' <<<"$proj")" == "1" ]] || erro "a plataforma não tem exatamente 1 projeto para $owner/$nome."
[[ "$(jq -r '.items[0].repo.id' <<<"$proj")" == "$repo_id" ]] || erro "repo.id do GitHub ($repo_id) difere do registrado na plataforma (F2)."
[[ "$(jq -r '.items[0].repo.ownerId' <<<"$proj")" == "$owner_id" ]] || erro "owner id difere do registrado na plataforma (F2)."
projeto=$(jq -r '.items[0].id' <<<"$proj")
var_proj=$(gh api "repos/$repo/actions/variables/VS_PROJECT_ID" --jq .value 2>/dev/null || true)
[[ "$var_proj" == "$projeto" ]] || erro "VS_PROJECT_ID do repo ($var_proj) difere do projeto da plataforma ($projeto)."
slug=$(jq -r '.items[0].slug' <<<"$proj")
[[ "$slug" =~ ^[a-z][a-z0-9-]{1,19}$ ]] || erro "slug inválido: $slug"

# F3: o GitHub emite subject com IDs numéricos para repositórios criados, renomeados ou transferidos a partir
# de 15/07/2026 (docs Databricks/GitHub OIDC). Usamos created_at como heurística; um repositório antigo
# renomeado/transferido depois dessa data também usa o formato numérico e precisa ser tratado à mão.
if [[ "$criado" > "2026-07-15" ]]; then prefixo="repo:$owner@$owner_id/$nome@$repo_id"; else prefixo="repo:$owner/$nome"; fi

for env in staging prod; do
  if [[ "$env" == staging ]]; then sufixo=stg; pool="$pool_stg"; outro="$pool_prod"; else sufixo=prod; pool="$pool_prod"; outro="$pool_stg"; fi
  app_id=$(gh api "repos/$repo/environments/$env/variables/DATABRICKS_CLIENT_ID" --jq .value 2>/dev/null || true)
  [[ -n "$app_id" ]] || erro "Environment $env sem DATABRICKS_CLIENT_ID (a plataforma ainda não configurou)."
  [[ -z "$(id_no_pool "$app_id" "$outro")" ]] || erro "Environment $env aponta para um SP do pool do OUTRO ambiente (F1)."
  sp_id=$(id_no_pool "$app_id" "$pool")
  [[ -n "$sp_id" ]] || erro "SP $app_id do Environment $env não está no pool de $env."
  subject="$prefixo:environment:$env"
  policy_id="vs-$inst-$slug-$sufixo"
  politicas=$(databricks account service-principal-federation-policy list "$sp_id" -p "$perfil" -o json)
  existente=$(jq -r --arg s "$subject" '[.[] | select(.oidc_policy.subject == $s)][0].name // empty' <<<"$politicas")
  if $seco; then
    if [[ -n "$existente" ]]; then echo "✔ $env: já existe ($existente)"; else echo "• $env: criaria $policy_id no SP $sp_id ($subject)"; fi
    continue
  fi
  if [[ -z "$existente" ]]; then
    corpo=$(jq -n --arg s "$subject" --arg a "$conta" --arg d "vibe-studio:$inst:$projeto" \
      '{description: $d, oidc_policy: {issuer: "https://token.actions.githubusercontent.com", audiences: [$a], subject: $s}}')
    databricks account service-principal-federation-policy create "$sp_id" --policy-id "$policy_id" --json "$corpo" -p "$perfil" -o json \
      | jq -r '"✔ '"$env"': criada " + .name'
  else
    echo "✔ $env: já existe ($existente)"
  fi
  # Sinais para a plataforma (Syncer). Não são controle de segurança: sem a policy o deploy falha.
  gh variable set DATABRICKS_TOKEN_AUDIENCE --env "$env" -R "$repo" --body "$conta"
  gh variable set VS_DEPLOY_CREDENTIALS --env "$env" -R "$repo" --body ready
  echo "✔ $env: DATABRICKS_TOKEN_AUDIENCE e VS_DEPLOY_CREDENTIALS=ready"
done
echo "Pronto. Nada a fazer na interface: a plataforma detecta a liberação e reexecuta o deploy de teste."
