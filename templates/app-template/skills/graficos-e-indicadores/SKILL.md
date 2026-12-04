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
- Formate valores com `valueFormatter` usando `client/src/lib/format.ts`.
- Cores vêm do tema (`--chart-1`..`--chart-5` em `theme.css`); não fixe cores no componente.

## Indicadores (KPI)

Calcule a partir de `useAnalyticsQuery` e formate com `formatarMoeda`, `formatarNumero`,
`formatarPercentual`. Passe `valor={null}` enquanto carrega (mostra o esqueleto).

## Boas práticas

- No máximo 3 a 4 indicadores por linha e 2 gráficos por linha em telas largas.
- Títulos dizem o que o gráfico responde ("Vendas por região no período").
- Não use gráfico de pizza com muitas categorias; prefira barras.
- Antes de usar props novas, confira com `npx @databricks/appkit docs "BarChart"`.
