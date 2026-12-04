#!/usr/bin/env node
/**
 * Validação offline do databricks.yml contra o JSON Schema oficial do CLI
 * (`databricks bundle schema`). Roda no CI de PR, onde não há credenciais do Databricks.
 * A validação completa (`databricks bundle validate`) roda nos workflows de deploy.
 *
 * Uso: node .github/scripts/validar-bundle.mjs <schema.json> [databricks.yml]
 */
import { readFileSync } from 'node:fs';
import Ajv from 'ajv';
import { parse } from 'yaml';

const [schemaPath, bundlePath = 'databricks.yml'] = process.argv.slice(2);
if (!schemaPath) {
  console.error('uso: validar-bundle.mjs <schema.json> [databricks.yml]');
  process.exit(2);
}

const schema = JSON.parse(readFileSync(schemaPath, 'utf8'));
delete schema.$schema;
const bundle = parse(readFileSync(bundlePath, 'utf8'));

const ajv = new Ajv({ allErrors: true, strict: false, unicodeRegExp: true });
const validar = ajv.compile(schema);

const erros = [];
if (!validar(bundle)) {
  for (const e of validar.errors ?? []) erros.push(`${e.instancePath || '/'} ${e.message}`);
}

// Regras do padrão Vibe Studio (complementam o schema).
const targets = Object.keys(bundle.targets ?? {}).sort().join(',');
if (targets !== 'dev,prod,staging') erros.push(`/targets deve ter exatamente dev, staging e prod (tem: ${targets})`);
if (bundle.targets?.prod?.mode !== 'production') erros.push('/targets/prod/mode deve ser "production"');
const app = bundle.resources?.apps?.app;
if (!app) erros.push('/resources/apps/app é obrigatório');
else {
  if (!(app.user_api_scopes ?? []).includes('sql')) erros.push('/resources/apps/app/user_api_scopes deve conter "sql"');
  if (!(app.resources ?? []).some((r) => r.name === 'sql-warehouse'))
    erros.push('/resources/apps/app/resources deve declarar "sql-warehouse"');
}
for (const [nome, alvo] of Object.entries(bundle.targets ?? {})) {
  if (alvo?.workspace?.host) erros.push(`/targets/${nome}/workspace/host não deve ser fixo (use DATABRICKS_HOST)`);
}

if (erros.length) {
  console.error(`databricks.yml inválido (${erros.length} erro(s)):`);
  for (const e of [...new Set(erros)].slice(0, 50)) console.error(`  - ${e}`);
  process.exit(1);
}
console.log('databricks.yml válido (schema do CLI + regras do Vibe Studio).');
