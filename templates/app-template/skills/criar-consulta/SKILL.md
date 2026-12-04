---
name: criar-consulta
description: Ler dados de tabelas do Unity Catalog com um arquivo SQL em config/queries e declarar o tipo do resultado para a interface.
---

# Criar uma consulta de dados

Os dados chegam à interface **somente** por arquivos SQL em `config/queries/`. Cada arquivo vira uma
chave de consulta usada por `useAnalyticsQuery('<chave>')` ou por gráficos (`queryKey="<chave>"`).

## 1. Arquivo SQL

- Nome: `config/queries/<chave>.obo.sql`; `<chave>` em `snake_case` (`vendas_por_regiao`).
  O sufixo `.obo` faz a consulta rodar **com a permissão de quem abre o app**. Use sempre `.obo.sql`:
  um `.sql` sem `.obo` rodaria com a identidade do app e é recusado pelos testes de contrato.
- No servidor (`server/**`), se precisar consultar, faça só dentro do escopo do usuário:
  `await appkit.asUser(req).analytics.query('<chave>')` ou `appkit.asUser(req).run(async (kit) => kit.analytics.query(...))`.
  Execução direta de SQL (`statementExecution`, `getWorkspaceClient()`) é proibida e falha no CI.
- Somente leitura: um único `SELECT` (ou `WITH ... SELECT`), sem `;` no meio.
- Use apenas as tabelas listadas em `config/data-sources.json` (escolhidas pela pessoa no Vibe Studio),
  **sempre** com o nome completo de 3 partes `catalogo.schema.tabela`. Nomes de 1 ou 2 partes (`pedidos`,
  `vendas.pedidos`) são recusados ao gravar a consulta. Se faltar uma tabela, peça para a pessoa escolhê-la
  na tela de dados.
- Filtros vêm de parâmetros nomeados, declarados com tipo (e valor de exemplo opcional):
  ```sql
  -- @param data_inicio DATE = 2024-01-01
  -- @param regiao STRING = Sul
  -- @param limite INT = 100
  SELECT regiao, SUM(valor) AS total
  FROM main.vendas.pedidos
  WHERE data_pedido >= :data_inicio AND regiao = :regiao
  GROUP BY regiao
  ORDER BY total DESC
  LIMIT :limite
  ```
- Agregue no SQL (GROUP BY) em vez de trazer milhares de linhas; use `LIMIT` (tipo `INT`).
- Dê aliases claros às colunas (`AS total_vendas`); eles viram os nomes no código e nos gráficos.

## 2. Tipo do resultado (obrigatório)

Adicione/atualize a entrada em `shared/appkit-types/analytics.d.ts`, dentro de `interface QueryRegistry`.
Use o tipo da coluna no Databricks para escolher o tipo TypeScript:

| Databricks | Parâmetro (`parameters`) | Resultado (`result`) |
|---|---|---|
| STRING | `SQLStringMarker` | `string` |
| INT, BIGINT, DOUBLE, DECIMAL | `SQLNumberMarker` | `number` |
| BOOLEAN | `SQLBooleanMarker` | `boolean` |
| DATE | `SQLDateMarker` | `string` (ISO `AAAA-MM-DD`) |
| TIMESTAMP | `SQLTimestampMarker` | `string` (ISO) |

```ts
    vendas_por_regiao: {
      name: "vendas_por_regiao";
      parameters: {
        /** DATE - use sql.date() */
        data_inicio: SQLDateMarker;
        /** STRING - use sql.string() */
        regiao: SQLStringMarker;
        /** INT - use sql.int() */
        limite: SQLNumberMarker;
      };
      result: Array<{
        /** @sqlType STRING */
        regiao: string;
        /** @sqlType DECIMAL(38,2) */
        total: number;
      }>;
    };
```

Sem parâmetros: `parameters: Record<string, never>;`. Ao remover uma consulta, remova também o tipo.
Em ambientes com acesso ao warehouse, `npm run typegen` regenera este arquivo automaticamente.

## 3. Usar na interface

```tsx
import { useMemo } from 'react';
import { useAnalyticsQuery } from '@databricks/appkit-ui/react';
import { sql } from '@databricks/appkit-ui/js';

const parametros = useMemo(
  () => ({ data_inicio: sql.date('2024-01-01'), regiao: sql.string(regiao), limite: sql.int(100) }),
  [regiao]
);
const { data, loading, error } = useAnalyticsQuery('vendas_por_regiao', parametros);
```

Sempre memorize `parametros` com `useMemo` (evita consultas repetidas).

## 4. Testes

`tests/unit/contrato.test.ts` verifica automaticamente que a consulta é somente leitura e que o tipo
existe. Rode `npm run test`.
