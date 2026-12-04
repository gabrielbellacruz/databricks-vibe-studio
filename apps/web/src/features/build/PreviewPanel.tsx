import { useEffect, useRef, useState } from "react";
import { ExternalLink, Eye, RefreshCw, RotateCw } from "lucide-react";
import { isDeploying, usePreview, useRefreshPreview, type Deployment } from "@/api/build";
import { errorMessage } from "@/api/errors";
import type { JourneyAction } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Alert, EmptyState, Skeleton, Spinner } from "@/components/ui/misc";
import { formatDateTime } from "@/lib/utils";

/** Se o iframe não disparar `load` nesse tempo, sugerimos fortemente abrir em nova aba (embed bloqueado, R1). */
const EMBED_TIMEOUT_MS = 15_000;

const STATUS_VARIANT: Record<Deployment["status"], "success" | "warning" | "destructive" | "secondary"> = {
  ready: "success",
  pending: "warning",
  deploying: "warning",
  failed: "destructive",
  stopped: "secondary",
  not_deployed: "secondary",
};

export function PreviewPanel({ projectId, refreshAction }: { projectId: string; refreshAction?: JourneyAction }) {
  const preview = usePreview(projectId);
  const refresh = useRefreshPreview(projectId);
  const d = preview.data;

  // Última URL pronta: continua visível enquanto uma nova versão é implantada.
  const [shown, setShown] = useState<{ url: string; key: string; versionNumber?: number | null } | null>(null);
  useEffect(() => {
    if (d?.status === "ready" && d.url) {
      const key = `${d.id ?? ""}:${d.versionId ?? ""}:${d.finishedAt ?? ""}`;
      setShown((s) => (s?.key === key ? s : { url: d.url!, key, versionNumber: d.versionNumber }));
    }
  }, [d?.status, d?.url, d?.id, d?.versionId, d?.finishedAt, d?.versionNumber]);

  const [nonce, setNonce] = useState(0);
  const [loaded, setLoaded] = useState(false);
  const [slow, setSlow] = useState(false);
  const iframeKey = shown ? `${shown.key}#${nonce}` : "";
  const timer = useRef<ReturnType<typeof setTimeout>>();
  useEffect(() => {
    setLoaded(false);
    setSlow(false);
    if (!iframeKey) return;
    timer.current = setTimeout(() => setSlow(true), EMBED_TIMEOUT_MS);
    return () => clearTimeout(timer.current);
  }, [iframeKey]);

  const canRefresh = !!refreshAction?.enabled && !isDeploying(d) && !refresh.isPending;
  const openUrl = shown?.url ?? (d?.status === "ready" ? d.url : null);

  if (preview.isLoading) return <Skeleton className="h-[480px]" />;
  if (preview.error) return <Alert variant="error" title="Não conseguimos consultar a prévia">{errorMessage(preview.error).detail}</Alert>;

  return (
    <div className="flex h-full min-h-0 flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2">
        {d ? (
          <Badge variant={STATUS_VARIANT[d.status]} data-testid="preview-status">
            {isDeploying(d) ? <Spinner className="h-3 w-3" /> : null}
            {d.statusLabel ?? d.status}
          </Badge>
        ) : (
          <Badge variant="secondary">Ainda sem prévia</Badge>
        )}
        {shown?.versionNumber ? <span className="text-xs text-muted-foreground">Mostrando a versão {shown.versionNumber}</span> : null}
        <div className="ml-auto flex items-center gap-1">
          {shown ? (
            <Button size="sm" variant="ghost" onClick={() => setNonce((n) => n + 1)} title="Recarregar a prévia nesta tela">
              <RotateCw /> Recarregar
            </Button>
          ) : null}
          {refreshAction ? (
            <Button
              size="sm"
              variant="outline"
              disabled={!canRefresh}
              title={refreshAction.disabledReason ?? "Implanta de novo a versão atual na prévia"}
              onClick={() => refresh.mutate()}
            >
              {refresh.isPending ? <Spinner /> : <RefreshCw />} {refreshAction.label}
            </Button>
          ) : null}
          {openUrl ? (
            <Button size="sm" asChild>
              <a href={openUrl} target="_blank" rel="noreferrer noopener">
                <ExternalLink /> Abrir em nova aba
              </a>
            </Button>
          ) : null}
        </div>
      </div>

      {isDeploying(d) ? (
        <p className="flex items-center gap-2 rounded-md bg-muted/60 px-3 py-2 text-sm" role="status" aria-live="polite">
          <Spinner className="text-primary" />
          {d?.message ?? "Preparando a prévia…"}
          {d?.versionNumber ? <span className="text-muted-foreground">(versão {d.versionNumber})</span> : null}
        </p>
      ) : null}
      {d?.status === "failed" ? (
        <Alert variant="error" title="A prévia não conseguiu subir">
          {d.message ?? "Peça ao assistente para corrigir o erro ou tente atualizar a prévia."}
          {d.finishedAt ? <span className="block text-xs opacity-70">{formatDateTime(d.finishedAt)}</span> : null}
        </Alert>
      ) : null}
      {d?.status === "stopped" ? (
        <Alert title="A prévia foi pausada por falta de uso">Clique em “{refreshAction?.label ?? "Atualizar prévia"}” para ligá-la de novo.</Alert>
      ) : null}
      {refresh.error ? <Alert variant="error" title={errorMessage(refresh.error).title}>{errorMessage(refresh.error).detail}</Alert> : null}

      {shown ? (
        <div className="relative min-h-[420px] flex-1 overflow-hidden rounded-md border bg-white">
          <iframe
            key={iframeKey}
            src={shown.url}
            title="Prévia do app"
            className="absolute inset-0 h-full w-full"
            referrerPolicy="no-referrer"
            onLoad={() => {
              setLoaded(true);
              clearTimeout(timer.current);
            }}
          />
          {!loaded ? (
            <div className="pointer-events-none absolute inset-0 flex items-center justify-center bg-card/70">
              <Spinner className="h-6 w-6 text-primary" />
            </div>
          ) : null}
        </div>
      ) : !isDeploying(d) ? (
        <EmptyState
          icon={<Eye className="h-8 w-8" />}
          title="A prévia aparece aqui"
          description="Assim que o assistente criar a primeira versão, o app é instalado num ambiente só seu para você testar."
          action={
            refreshAction?.enabled ? (
              <Button variant="outline" onClick={() => refresh.mutate()} disabled={!canRefresh}>
                <RefreshCw /> Criar a prévia agora
              </Button>
            ) : undefined
          }
        />
      ) : (
        <Skeleton className="min-h-[420px] flex-1" />
      )}

      {shown ? (
        slow && !loaded ? (
          <Alert title="A prévia está demorando para aparecer aqui">
            Alguns navegadores bloqueiam apps dentro de outra página. Use <strong>Abrir em nova aba</strong> para ver o app.
          </Alert>
        ) : (
          <p className="text-xs text-muted-foreground">
            Não apareceu? Alguns navegadores bloqueiam a prévia dentro da página — use “Abrir em nova aba”.
          </p>
        )
      ) : null}
    </div>
  );
}
