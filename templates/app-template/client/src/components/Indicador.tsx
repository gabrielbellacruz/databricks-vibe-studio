import { Card, CardContent, CardHeader, CardTitle, Skeleton } from '@databricks/appkit-ui/react';

interface IndicadorProps {
  titulo: string;
  valor: string | null;
  descricao?: string;
}

/** Cartão de indicador (KPI) com estado de carregamento. */
export function Indicador({ titulo, valor, descricao }: IndicadorProps) {
  return (
    <Card>
      <CardHeader className="pb-2">
        <CardTitle className="text-sm font-medium text-muted-foreground">{titulo}</CardTitle>
      </CardHeader>
      <CardContent>
        {valor === null ? (
          <Skeleton className="h-8 w-2/3" />
        ) : (
          <div className="text-2xl font-bold text-foreground">{valor}</div>
        )}
        {descricao && <p className="mt-1 text-xs text-muted-foreground">{descricao}</p>}
      </CardContent>
    </Card>
  );
}
