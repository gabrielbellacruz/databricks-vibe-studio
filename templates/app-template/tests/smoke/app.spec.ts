import { expect, test } from '@playwright/test';

test.skip(!process.env.SMOKE_URL, 'Defina SMOKE_URL para rodar o smoke test.');

test('a página inicial abre e mostra os indicadores', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
  await expect(page.getByRole('navigation', { name: 'Navegação principal' })).toBeVisible();
  await expect(page.getByText('Receita', { exact: true })).toBeVisible();
});

test('a consulta de exemplo responde', async ({ request }) => {
  const res = await request.post('/api/analytics/query/vendas_exemplo', {
    data: { parameters: { ate_mes: { __sql_type: 'INT', value: '12' } } },
  });
  expect(res.status()).toBe(200);
});
