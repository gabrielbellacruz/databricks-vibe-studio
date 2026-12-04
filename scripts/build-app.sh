#!/usr/bin/env bash
# Monta o artefato da plataforma em build/app (o que vai para o Databricks App):
#   build/app/vibe_studio/        backend FastAPI (apps/api/src/vibe_studio)
#   build/app/web/                SPA React já compilada (apps/web/dist)
#   build/app/contracts/          state-machine.json + openapi.yaml
#   build/app/requirements.txt    dependências Python travadas (uv.lock, com hashes)
# O runtime do Databricks Apps só instala o requirements.txt e roda `python -m vibe_studio`;
# nada de Node no runtime. Uso: scripts/build-app.sh [--skip-web]
set -euo pipefail
raiz="$(cd "$(dirname "$0")/.." && pwd)"
saida="$raiz/build/app"
pular_web=false
[[ "${1:-}" == "--skip-web" ]] && pular_web=true

echo "==> Limpando $saida"
rm -rf "$saida"
mkdir -p "$saida"

if ! $pular_web; then
  echo "==> Compilando a interface (apps/web)"
  (cd "$raiz/apps/web" && npm ci --no-audit --no-fund && npm run build)
fi
[[ -f "$raiz/apps/web/dist/index.html" ]] || { echo "ERRO: apps/web/dist/index.html não existe (rode sem --skip-web)"; exit 1; }

echo "==> Copiando backend, interface e contratos"
rsync -a --exclude '__pycache__' --exclude '*.pyc' "$raiz/apps/api/src/vibe_studio/" "$saida/vibe_studio/"
rsync -a "$raiz/apps/web/dist/" "$saida/web/"
mkdir -p "$saida/contracts"
cp "$raiz/contracts/state-machine.json" "$raiz/contracts/openapi.yaml" "$saida/contracts/"

echo "==> Exportando dependências Python (uv.lock → requirements.txt)"
(cd "$raiz/apps/api" && uv export --frozen --no-dev --extra postgres --no-emit-project --format requirements-txt -o "$saida/requirements.txt" >/dev/null)

# Metadados de rastreabilidade (sem segredos).
versao="$(cd "$raiz" && git rev-parse --short HEAD 2>/dev/null || echo local)"
# Hash do conteúdo (backend + SPA + contratos + dependências): identifica a versão mesmo sem git.
conteudo=$(cd "$saida" && find vibe_studio web contracts requirements.txt -type f | LC_ALL=C sort | xargs shasum -a 256 | shasum -a 256 | cut -c1-12)
migracao=$(ls "$saida/vibe_studio/db/migrations/versions" | grep -E '^[0-9]{4}_' | LC_ALL=C sort | tail -1 | cut -d_ -f1)
printf '{"version": "%s", "content_sha256": "%s", "last_migration": "%s", "built_at": "%s"}\n' \
  "$versao" "$conteudo" "$migracao" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$saida/build-info.json"

echo "==> Conferindo o artefato"
for f in vibe_studio/__main__.py vibe_studio/db/migrations web/index.html contracts/state-machine.json requirements.txt; do
  [[ -e "$saida/$f" ]] || { echo "ERRO: falta $f no artefato"; exit 1; }
done
if grep -rIlE 'dapi[0-9a-f]{32}|gh[pousr]_[A-Za-z0-9]{30,}|-----BEGIN [A-Z ]*PRIVATE KEY-----' "$saida" >/dev/null; then
  echo "ERRO: possível segredo no artefato"; exit 1
fi
echo "OK: $(du -sh "$saida" | cut -f1) em $saida"
echo "Atenção: build/app ainda não tem app.yaml. Ele é gerado por scripts/install.sh; um 'databricks bundle deploy'"
echo "manual antes disso é recusado pelo hook predeploy do databricks.yml."
