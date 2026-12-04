import { defineConfig } from '@playwright/test';

/**
 * Smoke test contra um app já implantado (staging/prod) ou local.
 *   SMOKE_URL   URL do app (ex.: https://meu-app-123.aws.databricksapps.com)
 *   SMOKE_TOKEN token OAuth de quem tem CAN_USE no app (o CI usa o service principal de deploy)
 */
const token = process.env.SMOKE_TOKEN;

export default defineConfig({
  testDir: '.',
  timeout: 60_000,
  retries: process.env.CI ? 2 : 0,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never', outputFolder: '../../playwright-report' }]] : 'list',
  outputDir: '../../test-results',
  use: {
    baseURL: process.env.SMOKE_URL,
    extraHTTPHeaders: token ? { Authorization: `Bearer ${token}` } : {},
    trace: 'retain-on-failure',
  },
});
