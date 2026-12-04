# Testes E2E (T12 — QA)

Dois níveis de teste ponta a ponta:

## 1. Playwright (UI) — automático, sem credenciais

`specs/jornada.spec.ts` percorre as 5 etapas da jornada (`contracts/state-machine.json`) pela interface,
com a plataforma inteira (API + SPA, como no Databricks Apps) em modo `dev` e integrações simuladas
(GitHub, Databricks e LLM fakes). Cada papel usa um contexto de navegador próprio (`X-VS-Dev-User`):

| Passo | Quem | O que verifica |
|---|---|---|
| 1 | admin | cria a área pela UI e define maker / TI / negócio |
| 2 | maker | cria o projeto → repositório do template; stepper mostra etapa 1 concluída, 2 atual, "É a sua vez", próximos passos |
| 3 | maker | ideia inicial vira 1ª mensagem; conversa; arquivos gerados (governança marcada como protegida); prévia pronta + "Abrir em nova aba" |
| 4 | maker | "Enviar para revisão" → PR `feature/v1 → release/v1`; negócio ainda sem ação |
| 5 | TI (GitHub simulado) | aprova e faz merge → staging → "Aguardando validação do negócio" |
| 6 | negócio | maker não consegue aprovar; negócio aprova → produção → "Seu app está no ar", 5 etapas concluídas |

Pré-requisitos: `uv`, Node 20+, `apps/web` construído (`cd apps/web && npm run build`).

```bash
cd tests/e2e
npm install
npx playwright install chromium
npx playwright test          # sobe a plataforma em 127.0.0.1:8765 (E2E_PORT) e roda
npx playwright show-report report/html
```

Saídas: `report/html/` (relatório), `report/results.json` (máquina), `test-results/` (traces/screenshots de falhas).

## 2. Testes de segurança da API (pytest)

`apps/api/tests/test_qa_security.py` (escritos pelo QA a partir do contrato, independentes dos testes do
backend): IDOR em todas as rotas de projeto do OpenAPI, escalada de papel, ações por papel/estado,
guardas de modo (`X-VS-Dev-User`, rotas `/_simulated-*`), caminhos (C7), agente sob prompt injection (C1/C9),
ferramentas do agente sem rede/shell/segredos, redação de segredos digitados no chat (C6).

```bash
cd apps/api && VS_AUTH_MODE=dev uv run pytest -q tests/test_qa_security.py
```

## 3. E2E real (plataforma instalada + GitHub + Databricks)

Roteiro executado manualmente pelo QA com uma conta GitHub de teste contra a plataforma instalada
no Databricks Apps; evidências (run ids, PRs, horários) no relatório interno de testes
(não publicado).
