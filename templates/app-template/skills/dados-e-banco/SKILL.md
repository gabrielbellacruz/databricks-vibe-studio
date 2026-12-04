---
name: dados-e-banco
description: Padrão de acesso a dados do app (Unity Catalog via SQL Warehouse com permissão do usuário) e quando é necessário um banco transacional (Lakebase).
---

# Padrão de dados e banco

## Padrão (já configurado)

- **Leitura analítica** de tabelas do Unity Catalog pelo SQL Warehouse do app.
- Cada consulta roda **em nome de quem abre o app** (`*.obo.sql`, escopo `sql`): a pessoa só vê os
  dados que já pode ver no Unity Catalog. Nenhuma permissão extra é concedida ao app.
- Sem armazenamento local: o disco do app é temporário. Não grave arquivos nem guarde estado no
  servidor; preferências simples podem ficar no navegador (`localStorage`).

Use este padrão para painéis, relatórios, filtros, buscas com `WHERE` e indicadores.

## Quando precisa de banco (Lakebase / Postgres)

Somente se o app precisa **gravar** dados de quem usa: formulários, aprovações, comentários,
cadastros, listas de tarefas. Nesse caso:

1. **Não implemente sozinho.** Explique à pessoa que gravar dados exige um banco Lakebase, criado e
   autorizado pela equipe de tecnologia (muda `databricks.yml`, `app.yaml` e `terraform/`, que são
   protegidos).
2. Siga com a interface usando dados de exemplo e registre no resumo: "Para salvar as respostas,
   a TI precisa habilitar o banco do app na revisão técnica".
3. A TI adiciona o plugin `lakebase` em `server/server.ts`, o recurso `postgres` no bundle e as
   permissões no Terraform (`terraform/`), seguindo a documentação do AppKit
   (`npx @databricks/appkit docs ./docs/plugins/lakebase.md`).

## Nunca

- Conceder permissões (`GRANT`) ou criar tabelas a partir do app.
- Ler tabelas que não estão em `config/data-sources.json`, ou editar esse arquivo (é gerenciado pela plataforma).
- Copiar dados sensíveis para o código, testes ou textos.
