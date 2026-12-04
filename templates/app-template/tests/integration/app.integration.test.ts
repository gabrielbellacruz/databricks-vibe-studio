/**
 * Sobe o app de verdade (plugin analytics + servidor do kit em porta efêmera) com o kit de testes do AppKit:
 * sem workspace, sem credenciais e sem rede. Roda no CI de todo PR.
 */
import { existsSync } from 'node:fs';
import path from 'node:path';
import { analytics } from '@databricks/appkit';
import { createSuccessfulSQLResponse, createTestApp } from '@databricks/appkit/testing';
import { describe, expect, test } from 'vitest';

const ENV = { DATABRICKS_WAREHOUSE_ID: 'warehouse-de-teste' };

const LINHAS = [
  ['Jan', 1, 65000, 45000, 850],
  ['Fev', 2, 72000, 48000, 920],
];
const COLUNAS = [
  { name: 'mes', type_name: 'STRING' },
  { name: 'mes_num', type_name: 'INT' },
  { name: 'receita', type_name: 'INT' },
  { name: 'despesas', type_name: 'INT' },
  { name: 'clientes', type_name: 'INT' },
];

describe('app (integração)', () => {
  test('executa a consulta de exemplo em nome do usuário (OBO)', async () => {
    const app = await createTestApp({
      plugins: [analytics()],
      env: ENV,
      responses: {
        'statementExecution.executeStatement': createSuccessfulSQLResponse(LINHAS, COLUNAS),
      },
    });
    try {
      const res = await app.post('/api/analytics/query/vendas_exemplo', {
        body: { parameters: { ate_mes: { __sql_type: 'INT', value: '2' } } },
        obo: true,
      });
      expect(res.status).toBe(200);
      const corpo = await res.text();
      expect(corpo).toContain('Fev');
    } finally {
      await app.close();
    }
  });

  test('recusa consulta que não existe', async () => {
    const app = await createTestApp({ plugins: [analytics()], env: ENV });
    try {
      const res = await app.post('/api/analytics/query/nao_existe', { body: {}, obo: true });
      const corpo = await res.text();
      expect(res.status === 404 || corpo.includes('error')).toBe(true);
    } finally {
      await app.close();
    }
  });

  test.runIf(existsSync(path.resolve(__dirname, '../../client/dist/index.html')))(
    'serve a interface compilada',
    async () => {
      const app = await createTestApp({ plugins: [analytics()], env: ENV, nodeEnv: 'production' });
      try {
        const res = await app.get('/');
        expect(res.status).toBe(200);
        expect(await res.text()).toContain('<div id="root"></div>');
      } finally {
        await app.close();
      }
    }
  );
});
