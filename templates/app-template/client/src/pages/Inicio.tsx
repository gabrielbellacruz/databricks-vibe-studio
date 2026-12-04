import { useMemo, useState } from 'react';
import {
  BarChart,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Label,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  useAnalyticsQuery,
} from '@databricks/appkit-ui/react';
import { sql } from '@databricks/appkit-ui/js';
import { Indicador } from '@/components/Indicador';
import { formatarMoeda, formatarNumero, formatarPercentual, margem, somar } from '@/lib/format';

const MESES = ['Jan', 'Fev', 'Mar', 'Abr', 'Mai', 'Jun', 'Jul', 'Ago', 'Set', 'Out', 'Nov', 'Dez'];

/** Página inicial do app: indicadores e gráfico a partir de config/queries/vendas_exemplo.obo.sql. */
export function Inicio() {
  const [ateMes, setAteMes] = useState(12);
  const parametros = useMemo(() => ({ ate_mes: sql.int(ateMes) }), [ateMes]);
  const { data, loading, error } = useAnalyticsQuery('vendas_exemplo', parametros);

  const linhas = data ?? [];
  const receita = somar(linhas, (l) => l.receita);
  const despesas = somar(linhas, (l) => l.despesas);
  const pronto = !loading && !error;

  return (
    <div className="mx-auto w-full max-w-6xl space-y-6">
      <div className="flex flex-col gap-4 md:flex-row md:items-end md:justify-between">
        <div>
          <h2 className="text-2xl font-bold text-foreground">Visão geral</h2>
          <p className="text-sm text-muted-foreground">Dados de exemplo. Peça ao assistente para usar os seus dados.</p>
        </div>
        <div className="w-full space-y-2 md:w-56">
          <Label htmlFor="ate-mes">Período</Label>
          <Select value={String(ateMes)} onValueChange={(valor) => setAteMes(Number(valor))}>
            <SelectTrigger id="ate-mes">
              <SelectValue placeholder="Ano inteiro" />
            </SelectTrigger>
            <SelectContent>
              {MESES.map((mes, i) => (
                <SelectItem key={mes} value={String(i + 1)}>
                  {i === 11 ? 'Ano inteiro' : `Jan até ${mes}`}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      </div>

      {error && (
        <div role="alert" className="rounded-md bg-destructive/10 p-3 text-sm text-destructive">
          Não foi possível carregar os dados: {error}
        </div>
      )}

      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        <Indicador titulo="Receita" valor={pronto ? formatarMoeda(receita) : null} />
        <Indicador titulo="Margem" valor={pronto ? formatarPercentual(margem(receita, despesas)) : null} />
        <Indicador
          titulo="Clientes no último mês"
          valor={pronto ? formatarNumero(linhas.at(-1)?.clientes ?? 0) : null}
        />
      </div>

      <Card className="min-w-0">
        <CardHeader>
          <CardTitle>Receita e despesas por mês</CardTitle>
        </CardHeader>
        <CardContent>
          <BarChart
            queryKey="vendas_exemplo"
            parameters={parametros}
            xKey="mes"
            yKey={['receita', 'despesas']}
            ariaLabel="Receita e despesas por mês"
          />
        </CardContent>
      </Card>
    </div>
  );
}
