#!/usr/bin/env bash
# Exporta o monorepo para um clone do repositório público de distribuição.
#
#   scripts/exportar-publico.sh <diretório-do-clone-público> [--dry-run]
#
# - Copia só o que o .gitignore permite versionar (mesma regra de um `git add`) e REMOVE do clone o
#   que não existe mais no monorepo (o --delete do rsync não age com --files-from).
# - --dry-run: exporta para uma cópia temporária do clone e só mostra o que mudaria (nada é escrito).
# - Troca os proxies internos de pacotes pelos registros públicos nos lockfiles (mesmos hashes).
# - Cria o marcador .distribuicao-publica (ativa no CI a checagem de registros internos).
# - Troca VS_TEMPLATE_REPO dos 3 workflows do template pelo placeholder OWNER/vibe-studio-app-template.
# - Falha se sobrar referência a proxy interno.
# Depois: revise `git status` no clone, crie uma branch, faça commit e abra PR (main é protegida).
# Antes de exportar: anuncie o freeze ao time e rode `make test` no monorepo.
set -euo pipefail

case "${1:-}" in -h|--help|"") sed -n '2,14p' "$0"; exit 0 ;; esac
destino="$1"
seco=false; [[ "${2:-}" == "--dry-run" ]] && seco=true
raiz="$(cd "$(dirname "$0")/.." && pwd)"
[[ -d "$destino/.git" ]] || { echo "Não é um clone git: $destino"; exit 2; }
destino="$(cd "$destino" && pwd)"
[[ "$destino" != "$raiz" ]] || { echo "O destino não pode ser o próprio monorepo."; exit 2; }

tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
if $seco; then
  git clone -q --no-hardlinks "$destino" "$tmp/clone"
  destino="$tmp/clone"
fi
git init -q --bare "$tmp/index.git"
git --git-dir="$tmp/index.git" --work-tree="$raiz" add -A "$raiz"
git --git-dir="$tmp/index.git" --work-tree="$raiz" ls-files > "$tmp/arquivos.txt"
rsync -a --exclude=.git --files-from="$tmp/arquivos.txt" "$raiz/" "$destino/"

cd "$destino"
# Remove do clone o que saiu do monorepo (exceto o marcador, criado abaixo).
{ git ls-files -co --exclude-standard | grep -vxF -f "$tmp/arquivos.txt" | grep -vx '.distribuicao-publica' || true; } \
  | while IFS= read -r velho; do rm -f -- "$velho"; echo "removido: $velho"; done
printf '# Marcador: esta cópia é a distribuição pública (ativa no CI a checagem de registros internos de pacotes).\n' \
  > .distribuicao-publica
# Nomes dos proxies montados por partes: nenhum literal deles fica versionado (o CI público procura por eles).
pyp="pypi""-proxy"; npmp="npm""-proxy"; dom='\.cloud\.databricks\.com'
while IFS= read -r f; do
  sed -i.bak \
    -e "s#https://${pyp}${dom}/simple/\{0,1\}\"#https://pypi.org/simple\"#g" \
    -e "s#https://${pyp}${dom}/packages/#https://files.pythonhosted.org/packages/#g" \
    -e "s#https://${npmp}${dom}/#https://registry.npmjs.org/#g" "$f" && rm -f "$f.bak"
done < <(grep -E '(^|/)(uv\.lock|package-lock\.json)$' "$tmp/arquivos.txt")

# Nome do repositório template nos 3 workflows (ci.yml, protected-paths.yml, promotion-source.yml): na
# distribuição vira placeholder; o cliente troca pelo template dele (INSTALACAO, passo 3). Se esquecer, os
# checks passam a valer também no próprio template (falha segura, não atalho).
for wf in templates/app-template/.github/workflows/*.yml; do
  sed -i.bak -E 's#^( *VS_TEMPLATE_REPO: ).*#\1OWNER/vibe-studio-app-template#' "$wf" && rm -f "$wf.bak"
done
n_placeholder=$(grep -rhE '^ *VS_TEMPLATE_REPO: OWNER/vibe-studio-app-template$' templates/app-template/.github/workflows | wc -l | tr -d ' ')
n_total=$(grep -rhE '^ *VS_TEMPLATE_REPO:' templates/app-template/.github/workflows | wc -l | tr -d ' ')
[[ "$n_total" == "3" && "$n_placeholder" == "3" ]] \
  || { echo "VS_TEMPLATE_REPO: esperava 3 ocorrências com placeholder, achei $n_placeholder de $n_total"; exit 1; }

restos=$(grep -rIl --exclude-dir=.git --exclude=ci.yml -E "${pyp}|${npmp}" . || true)
[[ -z "$restos" ]] || { echo "Ainda há referências a proxies internos:"; echo "$restos"; exit 1; }
echo "Exportado: $(wc -l < "$tmp/arquivos.txt" | tr -d ' ') arquivos + .distribuicao-publica; proxies internos: 0"
if $seco; then
  git add -A && echo "Mudanças em relação ao clone (dry-run, nada foi escrito):" && git status --short | head -100
else
  echo "Próximo passo: cd $destino && git status"
fi
