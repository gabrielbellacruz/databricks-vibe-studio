#!/usr/bin/env bash
# Emite um token OAuth de curta duração do service principal de deploy, usado só pelo smoke test
# (o CLI do Databricks autentica sozinho; este script existe porque o Playwright precisa do token).
#   - Com DATABRICKS_CLIENT_SECRET: client credentials (fallback).
#   - Sem segredo: troca o token OIDC do GitHub Actions (workload identity federation).
# Uso: token-databricks.sh <arquivo-de-saida>
# Grava o token no arquivo (permissão 600) e emite ::add-mask:: no stdout do runner, para que o
# valor nunca apareça nos logs. Não capture a saída deste script com $(...).
set -euo pipefail
saida="${1:?informe o arquivo de saida}"
umask 077
host="${DATABRICKS_HOST%/}"
: "${DATABRICKS_CLIENT_ID:?DATABRICKS_CLIENT_ID não definido}"

if [[ -n "${DATABRICKS_CLIENT_SECRET:-}" ]]; then
  resposta=$(curl -sS --fail -u "${DATABRICKS_CLIENT_ID}:${DATABRICKS_CLIENT_SECRET}" \
    "${host}/oidc/v1/token" -d 'grant_type=client_credentials&scope=all-apis')
else
  : "${ACTIONS_ID_TOKEN_REQUEST_URL:?Sem id-token: o job precisa de permissions.id-token: write}"
  audiencia="${DATABRICKS_TOKEN_AUDIENCE:-}"
  url="${ACTIONS_ID_TOKEN_REQUEST_URL}"
  [[ -n "$audiencia" ]] && url="${url}&audience=${audiencia}"
  jwt=$(curl -sS --fail -H "Authorization: bearer ${ACTIONS_ID_TOKEN_REQUEST_TOKEN}" "$url" | jq -r .value)
  echo "::add-mask::${jwt}"
  resposta=$(curl -sS --fail "${host}/oidc/v1/token" \
    --data-urlencode 'grant_type=urn:ietf:params:oauth:grant-type:token-exchange' \
    --data-urlencode "client_id=${DATABRICKS_CLIENT_ID}" \
    --data-urlencode "subject_token=${jwt}" \
    --data-urlencode 'subject_token_type=urn:ietf:params:oauth:token-type:jwt' \
    --data-urlencode 'scope=all-apis')
fi
token=$(jq -r .access_token <<<"$resposta")
[[ -n "$token" && "$token" != "null" ]] || { echo "Não foi possível obter token" >&2; exit 1; }
echo "::add-mask::${token}"
printf '%s' "$token" > "$saida"
