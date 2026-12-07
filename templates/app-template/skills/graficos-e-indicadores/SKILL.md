---
name: graficos-e-indicadores
description: Mostrar dados em gráficos (barras, linhas, área, pizza), tabelas e cartões de indicador (KPI) com os componentes AppKit.
---

# Gráficos, tabelas e indicadores

## Escolha do visual

| Pergunta de negócio | Visual |
|---|---|
| Quanto? (um número) | `Indicador` (`client/src/components/Indicador.tsx`) |
| Como evoluiu no tempo? | `LineChart` ou `AreaChart` |
| Comparar categorias | `BarChart` (horizontal se os nomes forem longos: `orientation="horizontal"`) |
| Participação no total (até 6 fatias) | `PieChart` |
| Relação entre duas medidas | `ScatterChart` |
| Ver os registros | `DataTable` ou `Table` |

## Gráfico ligado a uma consulta

```tsx
import { BarChart } from '@databricks/appkit-ui/react';

<BarChart
  queryKey="vendas_por_regiao"
  parameters={parametros}
  xKey="regiao"
  yKey={['total']}
  ariaLabel="Vendas por região"
/>
```

- O gráfico já trata carregando/erro/vazio. Coloque-o dentro de `Card` com `CardTitle` descritivo.
- `xKey`/`yKey` são aliases das colunas do SQL.
- **Gráfico no tempo:** use a coluna `DATE`/`TIMESTAMP` original como `xKey` e não formate a data no SQL
  (`DATE_FORMAT`, `CAST(... AS STRING)`) para o eixo: o gráfico formata sozinho. Data como texto
  (ex.: `13/01/2016`) num eixo de tempo deixa o gráfico **vazio**, sem linha nem marcas.
- Formate valores com `valueFormatter` usando `client/src/lib/format.ts`.
- Cores vêm do tema (`--chart-cat-1`..`--chart-cat-5` em `theme.css`; o AppKit lê `--chart-cat-N`, não
  `--chart-N`); não fixe cores no componente.
- **Números da consulta podem chegar como texto** (DECIMAL/BIGINT, ex.: `"65000.00"`), mesmo com tipo
  `number`: some e calcule só com `somar`/`paraNumero` de `client/src/lib/format.ts`, nunca com `+` direto.

## Indicadores (KPI)

Calcule a partir de `useAnalyticsQuery` e formate com `formatarMoeda`, `formatarNumero`,
`formatarPercentual`. Passe `valor={null}` enquanto carrega (mostra o esqueleto).

## Boas práticas

- No máximo 3 a 4 indicadores por linha e 2 gráficos por linha em telas largas.
- Títulos dizem o que o gráfico responde ("Vendas por região no período").
- Não use gráfico de pizza com muitas categorias; prefira barras.
- Antes de usar props novas, confira com `npx @databricks/appkit docs "BarChart"`.
