import { defineConfig, devices } from '@playwright/test';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, '../..');
const port = Number(process.env.E2E_PORT ?? 8765);
const db = path.join(here, '.tmp', `e2e-${Date.now()}.db`);

// Plataforma inteira (API + SPA) num processo, como no Databricks Apps, em modo dev com integrações
// simuladas (GitHub/Databricks/LLM fakes). Usuários trocados por contexto via X-VS-Dev-User.
export default defineConfig({
  testDir: './specs',
  timeout: 90_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [['list'], ['html', { outputFolder: 'report/html', open: 'never' }], ['json', { outputFile: 'report/results.json' }]],
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    locale: 'pt-BR',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    ...devices['Desktop Chrome'],
  },
  webServer: {
    command: `mkdir -p "${path.join(here, '.tmp')}" && cd "${path.join(root, 'apps/api')}" && uv run uvicorn vibe_studio.main:app --port ${port} --host 127.0.0.1`,
    url: `http://127.0.0.1:${port}/api/health`,
    reuseExistingServer: false,
    timeout: 120_000,
    env: {
      VS_AUTH_MODE: 'dev',
      VS_SIMULATE_INTEGRATIONS: 'true',
      VS_DATABASE_URL: `sqlite:///${db}`,
      VS_PLATFORM_ADMINS: 'admin@vibeqa.com',
      VS_DEV_USER: 'admin@vibeqa.com',
      VS_WEB_DIST: path.join(root, 'apps/web/dist'),
      VS_RELEASE_REQUIRED_REVIEWS: '0',
      VS_SYNC_INTERVAL_SECONDS: '5',
    },
  },
});
