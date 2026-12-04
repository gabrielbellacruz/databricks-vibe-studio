.PHONY: install contracts gen-api dev-api dev-web dev-web-mock test build run package preflight deploy

install:  ## instalação reprodutível: falha se os lockfiles não baterem com os manifests
	cd apps/api && uv sync --frozen
	cd apps/web && npm ci

contracts:  ## valida openapi.yaml + state-machine.json
	uv run --no-project --with openapi-spec-validator --with pyyaml python contracts/check_contracts.py

gen-api:    ## regenera o cliente TS a partir do OpenAPI
	cd apps/web && npm run gen:api

dev-api:
	cd apps/api && VS_AUTH_MODE=dev VS_SIMULATE_INTEGRATIONS=true VS_PLATFORM_ADMINS=dev@example.com uv run uvicorn vibe_studio.main:app --reload --port 8000

dev-web:
	cd apps/web && npm run dev

dev-web-mock:  ## UI sem backend (dados simulados)
	cd apps/web && npm run dev:mock

test: contracts
	cd apps/api && VS_AUTH_MODE=dev uv run pytest -q
	cd apps/web && npm run typecheck && npm test && npm run build

build: gen-api
	cd apps/web && npm run build

run: build  ## SPA + API num único processo (como no Databricks Apps)
	cd apps/api && VS_AUTH_MODE=dev VS_SIMULATE_INTEGRATIONS=true VS_PLATFORM_ADMINS=dev@example.com uv run uvicorn vibe_studio.main:app --port $${DATABRICKS_APP_PORT:-8000}

package:  ## monta build/app (artefato do Databricks App)
	scripts/build-app.sh

preflight:  ## confere pré-requisitos do workspace: make preflight PROFILE=<perfil>
	scripts/install.sh --profile $(PROFILE) --preflight-only $(if $(CONFIG),--config $(CONFIG),)

deploy:  ## instala/atualiza a plataforma: make deploy PROFILE=<perfil> TARGET=test CONFIG=scripts/instalacao.env
	scripts/install.sh --profile $(PROFILE) --target $(or $(TARGET),test) $(if $(CONFIG),--config $(CONFIG),)
