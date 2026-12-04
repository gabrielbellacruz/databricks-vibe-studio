import { test, expect, type APIRequestContext, type Browser, type Page } from '@playwright/test';

// Jornada completa das 5 etapas (contracts/state-machine.json) pela UI, com GitHub/Databricks/LLM
// simulados. Papéis: admin cria a área; maker constrói e publica; a TI (GitHub simulado) aprova e faz
// merge; o negócio aprova; o app fica "No ar".

const ADMIN = 'admin@vibeqa.com';
const MAKER = 'maker@vibeqa.com';
const APPROVER = 'negocio@vibeqa.com';
const REVIEWER = 'ti@vibeqa.com';

async function as(browser: Browser, email: string): Promise<Page> {
  const ctx = await browser.newContext({ extraHTTPHeaders: { 'X-VS-Dev-User': email }, locale: 'pt-BR' });
  return ctx.newPage();
}

function api(request: APIRequestContext, email: string) {
  const headers = { 'X-VS-Dev-User': email };
  return {
    get: (u: string) => request.get(u, { headers }),
    post: (u: string, data?: unknown) => request.post(u, { headers, data }),
    put: (u: string, data?: unknown) => request.put(u, { headers, data }),
  };
}

async function projectState(request: APIRequestContext, pid: string): Promise<string> {
  const r = await api(request, MAKER).get(`/api/projects/${pid}`);
  return (await r.json()).state;
}

async function waitState(request: APIRequestContext, pid: string, state: string, timeout = 60_000) {
  await expect.poll(() => projectState(request, pid), { timeout, intervals: [500, 1000, 2000] }).toBe(state);
}

test.describe.serial('jornada ponta a ponta', () => {
  let areaId = '';
  let projectId = '';
  const slug = `painel-${Date.now().toString(36)}`;

  test('1. admin cria a área pela UI e define os papéis', async ({ browser, request }) => {
    const page = await as(browser, ADMIN);
    await page.goto('/');
    await page.getByRole('button', { name: 'Nova área' }).first().click();
    const dlg = page.getByRole('dialog');
    await dlg.getByLabel('Nome da área').fill('Comercial QA');
    await dlg.getByLabel('Organização no GitHub').fill('acme');
    await dlg.getByRole('button', { name: /Criar/ }).click();
    await expect(page.getByRole('heading', { name: 'Comercial QA' })).toBeVisible();
    areaId = page.url().split('/').filter(Boolean).pop() ?? '';
    const areas = await (await api(request, ADMIN).get('/api/areas')).json();
    areaId = areas.items.find((a: { name: string }) => a.name === 'Comercial QA').id;
    const r = await api(request, ADMIN).put(`/api/areas/${areaId}/members`, {
      items: [
        { email: ADMIN, roles: ['admin'] },
        { email: MAKER, roles: ['maker'] },
        { email: REVIEWER, roles: ['tech_reviewer'] },
        { email: APPROVER, roles: ['business_approver'] },
      ],
    });
    expect(r.status()).toBe(200);
  });

  test('2. maker cria o projeto: repositório a partir do template (etapa 1 → 2)', async ({ browser, request }) => {
    const page = await as(browser, MAKER);
    await page.goto(`/areas/${areaId}`);
    await page.getByRole('link', { name: /Novo projeto/ }).or(page.getByRole('button', { name: /Novo projeto/ })).first().click();
    await page.getByLabel('Nome do app').fill('Painel QA');
    await page.getByLabel('Qual é a ideia?').fill('Quero ver as vendas por região em um gráfico de barras.');
    await page.getByText('Opções avançadas').click();
    await page.getByLabel('Identificador do projeto').fill(slug);
    await page.getByRole('button', { name: /Criar|Começar/ }).last().click();
    await page.waitForURL(/\/projetos\//);
    projectId = page.url().split('/projetos/')[1].split(/[/?#]/)[0];
    await waitState(request, projectId, 'building');
    // stepper em linguagem de negócio
    await expect(page.getByText('Construa o seu app').first()).toBeVisible();
    const steps = page.getByRole('navigation', { name: 'Etapas da jornada' }).getByRole('listitem');
    await expect(steps).toHaveCount(5);
    await expect(steps.nth(0)).toContainText('Começar');
    await expect(steps.nth(0)).toContainText('Concluída');
    await expect(steps.nth(1)).toContainText('Construir');
    await expect(steps.nth(1)).toContainText('Etapa atual');
    for (const [i, label] of ['Revisão técnica', 'Validação do negócio', 'No ar'].entries()) {
      await expect(steps.nth(i + 2)).toContainText(label);
      await expect(steps.nth(i + 2)).toContainText('Próxima');
    }
    // o que fazer agora e próximos passos, em linguagem de negócio
    await expect(page.getByRole('region', { name: 'Construa o seu app' })).toContainText('É a sua vez');
    await expect(page.getByRole('heading', { name: 'Próximos passos' })).toBeVisible();
  });

  test('3. maker conversa, vê arquivos gerados e a prévia (etapa 2)', async ({ browser, request }) => {
    const page = await as(browser, MAKER);
    await page.goto(`/projetos/${projectId}`);
    // a ideia inicial vira a primeira mensagem e o assistente responde
    await expect(page.getByRole('region', { name: 'Conversa com o assistente' })).toBeVisible();
    await expect.poll(async () => {
      const r = await api(request, MAKER).get(`/api/projects/${projectId}/messages`);
      return (await r.json()).items.filter((m: { role: string }) => m.role === 'assistant').length;
    }, { timeout: 60_000 }).toBeGreaterThan(0);
    const box = page.getByRole('textbox', { name: 'Mensagem para o assistente' });
    await box.fill('Adicione um título "Vendas por região" na página inicial.');
    await page.getByRole('button', { name: 'Enviar mensagem' }).click();
    await expect.poll(async () => {
      const r = await api(request, MAKER).get(`/api/projects/${projectId}/messages`);
      return (await r.json()).items.filter((m: { role: string }) => m.role === 'assistant').length;
    }, { timeout: 60_000 }).toBeGreaterThan(1);
    // arquivos: a árvore mostra o que foi gerado e arquivos de governança aparecem como protegidos
    const files = await (await api(request, MAKER).get(`/api/projects/${projectId}/versions/draft/files`)).json();
    const paths = files.items.map((f: { path: string }) => f.path);
    expect(paths).toContain('vibe.project.json');
    expect(files.items.find((f: { path: string }) => f.path === 'vibe.project.json').protected).toBe(true);
    await page.getByRole('tab', { name: /Arquivos/ }).click();
    await expect(page.getByText('client', { exact: true }).first()).toBeVisible();
    await page.getByRole('tab', { name: /Prévia/ }).click();
    await expect.poll(async () => {
      const r = await api(request, MAKER).get(`/api/projects/${projectId}/preview`);
      return r.status() === 200 ? (await r.json()).status : 'none';
    }, { timeout: 60_000 }).toBe('ready');
    await expect(page.getByRole('tabpanel', { name: 'Prévia' })).toContainText('Prévia pronta');
    await expect(page.getByRole('link', { name: 'Abrir em nova aba' })).toBeVisible();
  });

  test('4. maker envia para revisão técnica: commit em feature/ e PR (etapa 2 → 3)', async ({ browser, request }) => {
    const page = await as(browser, MAKER);
    await page.goto(`/projetos/${projectId}`);
    await page.getByRole('button', { name: 'Enviar para revisão' }).first().click();
    const summary = page.getByLabel('O que mudou nesta versão? (opcional)');
    if (await summary.isVisible().catch(() => false)) {
      await summary.fill('Primeira versão do painel de vendas.');
      await page.getByRole('dialog').getByRole('button', { name: /Enviar/ }).last().click();
    }
    await waitState(request, projectId, 'in_tech_review');
    await expect(page.getByText('Em revisão pela tecnologia').first()).toBeVisible();
    const prs = await (await api(request, MAKER).get(`/api/projects/${projectId}/pull-requests`)).json();
    expect(prs.items[0].kind).toBe('feature_to_release');
    // o approver do negócio ainda não tem ação aqui
    const neg = await as(browser, APPROVER);
    await neg.goto(`/projetos/${projectId}`);
    await expect(neg.getByRole('button', { name: 'Aprovar e publicar' })).toHaveCount(0);
  });

  test('5. TI aprova e faz merge no GitHub → ambiente de teste (etapa 3 → 4)', async ({ request }) => {
    const ti = api(request, REVIEWER);
    expect((await ti.post(`/api/_simulated-github/${projectId}/approve`)).status()).toBe(200);
    const r = await ti.post(`/api/_simulated-github/${projectId}/merge`);
    expect(r.status()).toBe(200);
    await waitState(request, projectId, 'in_business_review');
  });

  test('6. negócio valida no ambiente de teste e aprova → No ar (etapa 4 → 5)', async ({ browser, request }) => {
    const mk = await as(browser, MAKER);
    await mk.goto(`/projetos/${projectId}`);
    await expect(mk.getByText('Aguardando validação do negócio').first()).toBeVisible();
    // maker não aprova: ação ausente ou desabilitada com o motivo (Journey.actions[].disabledReason)
    const mkApprove = mk.getByRole('button', { name: 'Aprovar e publicar' });
    if (await mkApprove.count()) await expect(mkApprove.first()).toBeDisabled();
    const mj = await (await api(request, MAKER).get(`/api/projects/${projectId}/journey`)).json();
    const ap = mj.actions.find((a: { id: string }) => a.id === 'approve');
    expect(ap === undefined || ap.enabled === false).toBe(true);

    const page = await as(browser, APPROVER);
    await page.goto(`/projetos/${projectId}`);
    await page.getByRole('button', { name: /Aprovar/ }).first().click();
    const confirm = page.getByRole('button', { name: 'Aprovar e publicar' });
    if (await confirm.isVisible().catch(() => false)) await confirm.click();
    await expect.poll(() => projectState(request, projectId), { timeout: 60_000 })
      .toMatch(/promoting|deploying_prod|live/);
    await api(request, REVIEWER).post(`/api/projects/${projectId}/sync`);
    await waitState(request, projectId, 'live');
    await page.reload();
    await expect(page.getByText('Seu app está no ar').first()).toBeVisible();
    const j = await (await api(request, MAKER).get(`/api/projects/${projectId}/journey`)).json();
    expect(j.stages.map((s: { status: string }) => s.status)).toEqual(['done', 'done', 'done', 'done', 'done']);
  });
});
