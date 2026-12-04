/**
 * Testes de contrato do repositório: garantem que o projeto continua compatível com o
 * Databricks Vibe Studio e com o pipeline (bundle, consultas, tipos e arquivos protegidos).
 */
import { existsSync, readdirSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { parse } from 'yaml';
import { describe, expect, test } from 'vitest';

const raiz = path.resolve(__dirname, '../..');
const ler = (arquivo: string) => readFileSync(path.join(raiz, arquivo), 'utf8');

interface VibeProject {
  schemaVersion: number;
  project: { name: string; slug: string; area: string };
  apps: { dev: string; staging: string; prod: string };
  style: { theme: string; primaryColor: string };
  agent: { writable: string[]; protected: string[] };
}

const manifesto = JSON.parse(ler('vibe.project.json')) as VibeProject;
const PADRAO_NOME_APP = /^[a-z][a-z0-9-]*$/;

describe('vibe.project.json', () => {
  test('usa o schema v1', () => {
    expect(manifesto.schemaVersion).toBe(1);
  });

  test('slug válido (até 20 caracteres)', () => {
    expect(manifesto.project.slug).toMatch(/^[a-z][a-z0-9-]{1,19}$/);
  });

  test('nomes dos apps seguem o padrão slug-dev / slug-stg / slug', () => {
    const { slug } = manifesto.project;
    expect(manifesto.apps).toEqual({ dev: `${slug}-dev`, staging: `${slug}-stg`, prod: slug });
    for (const nome of Object.values(manifesto.apps)) {
      expect(nome).toMatch(PADRAO_NOME_APP);
      expect(nome.length).toBeLessThanOrEqual(26);
    }
  });

  test('cor principal em hexadecimal', () => {
    expect(manifesto.style.primaryColor).toMatch(/^#[0-9a-fA-F]{6}$/);
  });

  test('arquivos de governança continuam protegidos', () => {
    for (const caminho of [
      '.github/**',
      'CODEOWNERS',
      'terraform/**',
      'databricks.yml',
      'app.yaml',
      'vibe.project.json',
      'AGENTS.md',
      'CLAUDE.md',
      'skills/**',
      'config/data-sources.json',
    ]) {
      expect(manifesto.agent.protected).toContain(caminho);
    }
  });

  test('nenhum caminho gravável aponta para arquivos protegidos', () => {
    const protegidosRaiz = manifesto.agent.protected.map((p) => p.replace('/**', ''));
    for (const gravavel of manifesto.agent.writable) {
      const base = gravavel.replace('/**', '');
      expect(protegidosRaiz).not.toContain(base);
    }
  });
});

describe('config/data-sources.json', () => {
  const fontes = JSON.parse(ler('config/data-sources.json')) as {
    schemaVersion: number;
    warehouseId: string;
    tables: string[];
  };

  test('usa o schema v1', () => {
    expect(fontes.schemaVersion).toBe(1);
    expect(typeof fontes.warehouseId).toBe('string');
    expect(Array.isArray(fontes.tables)).toBe(true);
  });

  test('tabelas com nome completo catalogo.schema.tabela', () => {
    for (const tabela of fontes.tables) expect(tabela).toMatch(/^[^.\s]+\.[^.\s]+\.[^.\s]+$/);
  });

  test('vibe.project.json não guarda mais a escolha de dados', () => {
    expect(manifesto).not.toHaveProperty('data');
  });
});

describe('databricks.yml (bundle)', () => {
  const bundle = parse(ler('databricks.yml')) as {
    variables: Record<string, unknown>;
    targets: Record<string, unknown>;
    resources: { apps: { app: { user_api_scopes: string[]; resources: Array<{ name: string }> } } };
  };

  test('tem os ambientes dev, staging e prod', () => {
    expect(Object.keys(bundle.targets).sort()).toEqual(['dev', 'prod', 'staging']);
  });

  test('declara as variáveis usadas pelo pipeline', () => {
    expect(Object.keys(bundle.variables)).toEqual(expect.arrayContaining(['app_slug', 'warehouse_id']));
  });

  test('app consulta dados com a permissão do usuário e usa o recurso sql-warehouse', () => {
    expect(bundle.resources.apps.app.user_api_scopes).toContain('sql');
    expect(bundle.resources.apps.app.resources.map((r) => r.name)).toContain('sql-warehouse');
  });

  test('app.yaml lê o warehouse do recurso sql-warehouse', () => {
    const app = parse(ler('app.yaml')) as { env: Array<{ name: string; valueFrom?: string }> };
    expect(app.env).toContainEqual({ name: 'DATABRICKS_WAREHOUSE_ID', valueFrom: 'sql-warehouse' });
  });
});

describe('config/queries', () => {
  const pasta = path.join(raiz, 'config/queries');
  const consultas = readdirSync(pasta).filter((f) => f.endsWith('.sql'));
  const tipos = existsSync(path.join(raiz, 'shared/appkit-types/analytics.d.ts'))
    ? ler('shared/appkit-types/analytics.d.ts')
    : '';
  const PROIBIDO = /\b(INSERT|UPDATE|DELETE|MERGE|DROP|CREATE|ALTER|TRUNCATE|GRANT|REVOKE|COPY|OPTIMIZE|VACUUM)\b/i;

  test('existe pelo menos uma consulta', () => {
    expect(consultas.length).toBeGreaterThan(0);
  });

  test.each(consultas)('%s é somente leitura (SELECT/WITH)', (arquivo) => {
    const sql = readFileSync(path.join(pasta, arquivo), 'utf8')
      .replace(/--.*$/gm, '')
      .replace(/'(?:[^']|'')*'/g, "''")
      .trim();
    expect(sql).toMatch(/^(SELECT|WITH)\b/i);
    expect(sql).not.toMatch(PROIBIDO);
    expect(sql).not.toMatch(/;\s*\S/);
  });

  test.each(consultas)('%s tem tipos em shared/appkit-types/analytics.d.ts', (arquivo) => {
    const chave = arquivo.replace(/\.sql$/, '').replace(/\.obo$/, '');
    expect(chave).toMatch(/^[a-z][a-z0-9_]*$/);
    expect(tipos).toContain(`${chave}: {`);
  });
});

describe('dados com a permissão do usuário (D1)', () => {
  test('toda consulta em config/queries roda em nome do usuário (.obo.sql)', () => {
    const consultas = readdirSync(path.join(raiz, 'config/queries')).filter((f) => f.endsWith('.sql'));
    for (const arquivo of consultas) expect(arquivo).toMatch(/\.obo\.sql$/);
  });

  const arquivosServidor = (dir: string): string[] =>
    readdirSync(path.join(raiz, dir), { withFileTypes: true }).flatMap((e) => {
      const rel = `${dir}/${e.name}`;
      if (e.isDirectory()) return arquivosServidor(rel);
      return /\.(ts|tsx|js|mjs)$/.test(e.name) && !/\.test\./.test(e.name) ? [rel] : [];
    });

  test.each(arquivosServidor('server'))('%s não consulta dados com a identidade do app', (arquivo) => {
    const linhas = ler(arquivo).split('\n');
    // Execução de SQL direta (fora do AppKit) usa o service principal do app: proibida.
    const direto = /statementExecution|executeStatement|sql\/statements|getWorkspaceClient\(/;
    // analytics.query só dentro de um escopo do usuário: appkit.asUser(req)... ou kit.analytics (run).
    const consulta = /\.analytics\.query\(/;
    const doUsuario = /asUser\(|\bkit\.analytics\.query\(/;
    linhas.forEach((linha, i) => {
      expect({ linha: i + 1, direto: direto.test(linha) }).toEqual({ linha: i + 1, direto: false });
      if (consulta.test(linha)) {
        expect({ linha: i + 1, doUsuario: doUsuario.test(linha) }).toEqual({ linha: i + 1, doUsuario: true });
      }
    });
  });
});

describe('segurança do repositório', () => {
  test('nenhum segredo versionado em arquivos de configuração', () => {
    const arquivos = ['app.yaml', 'databricks.yml', 'vibe.project.json', 'config/data-sources.json'];
    const PADROES = [/dapi[0-9a-f]{32}/i, /gh[pousr]_[A-Za-z0-9]{30,}/, /-----BEGIN [A-Z ]*PRIVATE KEY-----/];
    for (const arquivo of arquivos) {
      const conteudo = ler(arquivo);
      for (const padrao of PADROES) expect(conteudo).not.toMatch(padrao);
    }
  });
});

describe('CODEOWNERS', () => {
  const linhas = ler('CODEOWNERS')
    .split('\n')
    .map((l) => l.trim())
    .filter((l) => l && !l.startsWith('#'));
  const caminhos = linhas.map((l) => l.split(/\s+/)[0]);

  test('escolha de dados fica fora do CODEOWNERS (revisada no PR, sem code owner)', () => {
    expect(caminhos.some((c) => c.includes('data-sources') || c === '/config/')).toBe(false);
  });

  test('cobre todos os arquivos de governança e instruções do assistente', () => {
    for (const caminho of [
      '/.github/',
      '/CODEOWNERS',
      '/terraform/',
      '/databricks.yml',
      '/app.yaml',
      '/vibe.project.json',
      '/AGENTS.md',
      '/CLAUDE.md',
      '/skills/',
    ]) {
      expect(caminhos).toContain(caminho);
    }
  });

  test('cada linha tem um dono (placeholder do template, usuário ou time)', () => {
    for (const linha of linhas) {
      const donos = linha.split(/\s+/).slice(1);
      expect(donos.length).toBeGreaterThan(0);
      for (const dono of donos) expect(dono).toMatch(/^@[A-Za-z0-9-]+(\/[A-Za-z0-9._-]+)?$/);
    }
  });
});

describe('workflows de CI/CD', () => {
  const workflow = (nome: string) =>
    parse(ler(`.github/workflows/${nome}`)) as {
      on: Record<string, unknown>;
      permissions: Record<string, string>;
      jobs: Record<string, { name?: string }>;
    };

  test('job "ci" existe (status check obrigatório)', () => {
    expect(workflow('ci.yml').jobs.ci.name).toBe('ci');
  });

  test('protected-paths roda em pull_request_target só com leitura e sem checkout', () => {
    const wf = workflow('protected-paths.yml');
    expect(Object.keys(wf.on)).toEqual(['pull_request_target']);
    expect(wf.permissions).toEqual({ contents: 'read', 'pull-requests': 'read' });
    expect(wf.jobs['protected-paths'].name).toBe('protected-paths');
    const texto = ler('.github/workflows/protected-paths.yml');
    expect(texto).not.toMatch(/actions\/checkout/);
    expect(texto).not.toMatch(/secrets\./);
    expect(texto).not.toMatch(/github\.event\.pull_request\.(head\.ref|title|body)/);
  });

  test('promotion-source só lê e valida o deploy de staging do commit', () => {
    const wf = workflow('promotion-source.yml');
    expect(Object.keys(wf.on)).toEqual(['pull_request_target']);
    expect(wf.permissions).toEqual({ contents: 'read', 'pull-requests': 'read', deployments: 'read', actions: 'read' });
    expect(wf.jobs['promotion-source'].name).toBe('promotion-source');
    const texto = ler('.github/workflows/promotion-source.yml');
    expect(texto).not.toMatch(/actions\/checkout/);
    expect(texto).not.toMatch(/secrets\./);
    expect(texto).toMatch(/deploy-staging\.yml/);
    expect(texto).toMatch(/15368/);
  });

  test.each(['protected-paths.yml', 'promotion-source.yml'])(
    '%s: job obrigatório nunca é pulado por if (job pulado conta como aprovado)',
    (nome) => {
      const wf = parse(ler(`.github/workflows/${nome}`)) as {
        env?: Record<string, string>;
        jobs: Record<string, { if?: string }>;
      };
      for (const job of Object.values(wf.jobs)) expect(job.if).toBeUndefined();
      expect(wf.env?.VS_TEMPLATE_REPO).toMatch(/^[\w.-]+\/[\w.-]+$/);
      const texto = ler(`.github/workflows/${nome}`);
      expect(texto).not.toMatch(/is_template/);
      expect(texto).not.toMatch(/PROTECTED_PATHS_ENFORCE/);
    }
  );

  test('deploy de prod só implanta commit vindo de release/vN, mesmo em execução manual', () => {
    const wf = parse(ler('.github/workflows/deploy-prod.yml')) as { jobs: Record<string, { if?: string }> };
    const condicao = wf.jobs.deploy.if ?? '';
    expect(condicao).toContain("needs.origem.outputs.release != ''");
    expect(condicao).not.toMatch(/workflow_dispatch/);
  });

  test('deploys usam GitHub Environments staging e prod', () => {
    expect(ler('.github/workflows/deploy-staging.yml')).toMatch(/name: staging/);
    expect(ler('.github/workflows/deploy-prod.yml')).toMatch(/name: prod/);
  });
});
