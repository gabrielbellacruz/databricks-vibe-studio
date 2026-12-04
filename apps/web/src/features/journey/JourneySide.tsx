import { Fragment } from "react";
import { ShieldAlert } from "lucide-react";
import { ExternalLink, GitPullRequest, GitBranch, Globe, FlaskConical, Eye } from "lucide-react";
import type { Activity, Deployment, Journey, Project } from "@/api/types";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/misc";
import { cn, formatDateTime, timeAgo } from "@/lib/utils";

export function NextSteps({ steps }: { steps: string[] }) {
  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="text-base">Próximos passos</CardTitle>
      </CardHeader>
      <CardContent>
        {steps.length === 0 ? (
          <p className="text-sm text-muted-foreground">Nada pendente por enquanto.</p>
        ) : (
          <ol className="flex flex-col gap-3">
            {steps.map((s, i) => (
              <li key={i} className="flex items-start gap-3 text-sm">
                <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-secondary text-xs font-semibold">
                  {i + 1}
                </span>
                <span className="pt-0.5">{s}</span>
              </li>
            ))}
          </ol>
        )}
      </CardContent>
    </Card>
  );
}

/** Ambientes (GET /environments: dev, staging, prod) em linguagem de negócio; detalhes técnicos recolhidos. */
export function EnvironmentLinks({
  journey,
  project,
  environments,
}: {
  journey: Journey;
  project: Project;
  environments?: Deployment[];
}) {
  const l = journey.links ?? {};
  const byEnv = (e: Deployment["environment"]) => environments?.find((d) => d.environment === e);
  const envs = [
    { env: "dev" as const, label: "Prévia", hint: "Só você e o time do projeto", fallbackUrl: l.previewUrl, icon: Eye },
    { env: "staging" as const, label: "Ambiente de teste", hint: "Para o negócio validar", fallbackUrl: l.stagingUrl, icon: FlaskConical },
    { env: "prod" as const, label: "Ambiente oficial", hint: "Para todos usarem", fallbackUrl: l.prodUrl, icon: Globe },
  ].map((e) => {
    const d = byEnv(e.env);
    const url = d ? (d.status === "ready" ? d.url : null) : e.fallbackUrl;
    const status = d?.statusLabel ?? (e.env === "prod" && journey.liveVersionNumber ? `Versão ${journey.liveVersionNumber} no ar` : null);
    return { ...e, d, url, status };
  });
  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="text-base">Onde ver o app</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-2">
        {envs.map((e) => (
          <div key={e.env} className="flex items-center gap-3 rounded-md border p-2.5" data-env={e.env}>
            <e.icon className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden />
            <div className="flex min-w-0 flex-col">
              <span className="text-sm font-medium">{e.d?.label ?? e.label}</span>
              <span className="text-xs text-muted-foreground">
                {e.status ? (
                  <span className={envStatusClass(e.d?.status)}>
                    {e.status}
                    {e.d?.versionNumber ? ` · versão ${e.d.versionNumber}` : ""}
                  </span>
                ) : (
                  e.hint
                )}
              </span>
              {e.d?.status === "failed" && e.d.message ? <span className="text-xs text-destructive">{e.d.message}</span> : null}
            </div>
            {e.url ? (
              <a
                className="ml-auto inline-flex min-h-8 items-center gap-1 text-sm text-primary hover:underline"
                href={e.url}
                target="_blank"
                rel="noreferrer"
              >
                Abrir <ExternalLink className="h-3.5 w-3.5" aria-hidden />
              </a>
            ) : null}
          </div>
        ))}
        <details className="mt-1 text-sm">
          <summary className="cursor-pointer text-muted-foreground hover:text-foreground">Detalhes técnicos</summary>
          <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs">
            {project.repo?.url ? (
              <>
                <dt className="text-muted-foreground">Repositório</dt>
                <dd>
                  <a className="inline-flex items-center gap-1 text-primary hover:underline" href={project.repo.url} target="_blank" rel="noreferrer">
                    <GitBranch className="h-3 w-3" aria-hidden />
                    {project.repo.owner}/{project.repo.name}
                  </a>
                </dd>
              </>
            ) : null}
            {l.pullRequestUrl ? (
              <>
                <dt className="text-muted-foreground">Pedido de revisão</dt>
                <dd>
                  <a className="inline-flex items-center gap-1 text-primary hover:underline" href={l.pullRequestUrl} target="_blank" rel="noreferrer">
                    <GitPullRequest className="h-3 w-3" aria-hidden />
                    Pull request
                  </a>
                </dd>
              </>
            ) : null}
            <dt className="text-muted-foreground">Branches</dt>
            <dd className="font-mono">
              feature/v{project.currentReleaseNumber} → release/v{project.currentReleaseNumber} → main
            </dd>
            {project.appNames ? (
              <>
                <dt className="text-muted-foreground">Apps</dt>
                <dd className="font-mono">
                  {[project.appNames.dev, project.appNames.staging, project.appNames.prod].filter(Boolean).join(" · ")}
                </dd>
              </>
            ) : null}
            {envs
              .filter((e) => e.d?.workflowRunUrl)
              .map((e) => (
                <Fragment key={e.env}>
                  <dt className="text-muted-foreground">Execução ({e.env})</dt>
                  <dd>
                    <a className="text-primary hover:underline" href={e.d!.workflowRunUrl!} target="_blank" rel="noreferrer">
                      GitHub Actions
                    </a>
                  </dd>
                </Fragment>
              ))}
            <dt className="text-muted-foreground">Estado</dt>
            <dd className="font-mono">{project.state}</dd>
          </dl>
        </details>
      </CardContent>
    </Card>
  );
}

export function ActivityTimeline({ items, loading }: { items?: Activity[]; loading?: boolean }) {
  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="text-base">Linha do tempo</CardTitle>
      </CardHeader>
      <CardContent>
        {loading ? (
          <div className="flex flex-col gap-2">
            <Skeleton className="h-4 w-3/4" />
            <Skeleton className="h-4 w-1/2" />
          </div>
        ) : !items?.length ? (
          <p className="text-sm text-muted-foreground">Ainda não há atividades.</p>
        ) : (
          <ol className="relative flex flex-col gap-3 border-l pl-4">
            {items.slice(0, 12).map((a) => (
              <li key={a.id} className="relative text-sm" data-kind={a.kind}>
                <span
                  className={cn(
                    "absolute -left-[21px] top-1.5 h-2.5 w-2.5 rounded-full border-2 border-card",
                    ALERT_KINDS.has(a.kind) ? "bg-destructive" : SUCCESS_KINDS.has(a.kind) ? "bg-success" : "bg-primary/70",
                  )}
                  aria-hidden
                />
                {a.kind === "governance_alert" ? (
                  <p className="flex items-start gap-1 font-medium text-destructive">
                    <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
                    <span>
                      <span className="sr-only">Alerta de governança: </span>
                      {a.title}
                    </span>
                  </p>
                ) : (
                  <p>{a.title}</p>
                )}
                <p className="text-xs text-muted-foreground" title={formatDateTime(a.at)}>
                  {timeAgo(a.at)} · {actorLabel(a.actor)}
                </p>
              </li>
            ))}
          </ol>
        )}
      </CardContent>
    </Card>
  );
}

const ALERT_KINDS = new Set(["governance_alert", "setup_failed", "staging_failed", "prod_failed", "publish_failed"]);
const SUCCESS_KINDS = new Set(["prod_deployed", "approved", "staging_deployed", "review_approved"]);

function actorLabel(actor?: string) {
  if (!actor || actor === "system") return "Vibe Studio";
  if (actor === "github") return "GitHub";
  return actor;
}

function envStatusClass(status?: Deployment["status"]) {
  if (status === "ready") return "text-success";
  if (status === "failed") return "text-destructive";
  if (status === "pending" || status === "deploying") return "text-[hsl(38_92%_32%)]";
  return undefined;
}
