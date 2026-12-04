import { CheckCircle2, Circle, ExternalLink, GitPullRequest, Loader2, ShieldAlert, XCircle } from "lucide-react";
import type { Deployment, Journey } from "@/api/types";
import type { Approval } from "@/api/publishing";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { cn, formatDateTime, timeAgo } from "@/lib/utils";
import {
  RELEASE_STATE_LABEL,
  approvalsOf,
  businessDetail,
  featurePr,
  prodDetail,
  promotionPr,
  techReviewDetail,
  type Detail,
  type PublishingData,
} from "./releaseStatus";

const CHECKS_LABEL: Record<string, string> = {
  pending: "em andamento",
  success: "ok",
  failure: "com problemas",
  none: "não configuradas",
};

/**
 * "Publicação da versão N": os marcos de revisão técnica → ambiente de teste → aprovação do negócio →
 * ambiente oficial, com o que o backend reporta (PRs, ambientes, aprovações).
 */
export function ReleaseProgress({ journey, data }: { journey: Journey; data: PublishingData }) {
  const releases = data.releases ?? [];
  const n = journey.state === "live" && journey.liveVersionNumber ? journey.liveVersionNumber : journey.releaseNumber;
  const release = releases.find((r) => r.number === n) ?? releases.at(-1);
  if (!release) return null;

  const pr = featurePr(data, release.number);
  const promo = promotionPr(data, release.number);
  const decisions = approvalsOf(data, release.number);
  const staging = data.environments?.find((e) => e.environment === "staging");
  const prod = data.environments?.find((e) => e.environment === "prod");
  const isLive = release.state === "live";
  const past = releases.filter((r) => r.number !== release.number).reverse();

  const steps: { title: string; detail: Detail | null; body?: React.ReactNode; done: boolean }[] = [
    {
      title: "Revisão técnica",
      detail: techReviewDetail(pr) ?? { text: "Preparando o pedido de revisão", tone: "progress" },
      done: pr?.state === "merged",
      body: pr ? (
        <div className="space-y-1">
          <p className="text-xs text-muted-foreground">
            Verificações automáticas: {CHECKS_LABEL[pr.checksState ?? "none"] ?? pr.checksState}
            {pr.reviewers?.length ? ` · Revisores: ${pr.reviewers.join(", ")}` : ""}
            {pr.updatedAt ? ` · atualizado ${timeAgo(pr.updatedAt)}` : ""}
          </p>
          {pr.lastReviewComment ? (
            <blockquote className="border-l-2 border-warning pl-2 text-xs italic" data-testid="review-comment">
              “{pr.lastReviewComment}”
            </blockquote>
          ) : null}
          <a href={pr.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs text-primary hover:underline">
            <GitPullRequest className="h-3 w-3" aria-hidden /> Ver o pedido de revisão no GitHub
          </a>
        </div>
      ) : null,
    },
    {
      title: "Ambiente de teste",
      detail: envOnly(staging, "Aguardando a aprovação técnica"),
      done: staging?.status === "ready",
      body: staging ? <EnvBody env={staging} /> : null,
    },
    {
      title: "Aprovação do negócio",
      detail: decisions.length ? businessDetail(data, release.number) : { text: "Aguardando a validação do negócio", tone: "neutral" },
      done: decisions.at(-1)?.decision === "approved",
      body: decisions.length ? <ApprovalList items={decisions} /> : null,
    },
    {
      title: "Ambiente oficial",
      detail: prodDetail(data, journey.liveVersionNumber) ?? { text: "Depois da aprovação do negócio", tone: "neutral" },
      done: isLive,
      body: (
        <div className="space-y-1">
          {prod ? <EnvBody env={prod} /> : null}
          {promo ? (
            <a href={promo.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs text-primary hover:underline">
              <GitPullRequest className="h-3 w-3" aria-hidden /> Ver a publicação no GitHub
            </a>
          ) : null}
        </div>
      ),
    },
  ];

  return (
    <Card role="region" aria-label={`Publicação da versão ${release.number}`}>
      <CardHeader className="pb-3">
        <CardTitle className="flex flex-wrap items-center gap-2 text-base">
          Publicação da versão {release.number}
          <Badge variant={isLive ? "success" : release.state === "abandoned" ? "secondary" : "accent"}>{RELEASE_STATE_LABEL[release.state]}</Badge>
        </CardTitle>
      </CardHeader>
      <CardContent>
        <ol className="relative space-y-4">
          {steps.map((s, i) => (
            <li key={s.title} className="flex gap-3" data-testid={`release-step-${i + 1}`}>
              <StepIcon done={s.done} detail={s.detail} />
              <div className="min-w-0 flex-1">
                <p className="text-sm font-medium">{s.title}</p>
                {s.detail ? <p className={cn("text-sm", toneText(s.detail))}>{s.detail.text}</p> : null}
                {s.body ? <div className="mt-1">{s.body}</div> : null}
              </div>
            </li>
          ))}
        </ol>
        {past.length ? (
          <details className="mt-4 text-sm">
            <summary className="cursor-pointer text-muted-foreground hover:text-foreground">Publicações anteriores ({past.length})</summary>
            <ul className="mt-2 space-y-1">
              {past.map((r) => (
                <li key={r.id} className="flex flex-wrap items-center gap-2 text-xs">
                  <span className="font-medium">Versão {r.number}</span>
                  <Badge variant={r.state === "live" ? "success" : "secondary"}>{RELEASE_STATE_LABEL[r.state]}</Badge>
                  {r.liveAt ? <span className="text-muted-foreground">no ar desde {formatDateTime(r.liveAt)}</span> : null}
                  <ApprovalList items={approvalsOf(data, r.number)} compact />
                </li>
              ))}
            </ul>
          </details>
        ) : null}
      </CardContent>
    </Card>
  );
}

function envOnly(env: Deployment | undefined, fallback: string): Detail {
  if (!env || env.status === "not_deployed") return { text: fallback, tone: "neutral" };
  if (env.status === "ready") return { text: env.statusLabel ?? "No ar", tone: "success" };
  if (env.status === "failed") return { text: env.statusLabel ?? "Falhou", tone: "error" };
  if (env.status === "stopped") return { text: env.statusLabel ?? "Parado", tone: "neutral" };
  return { text: env.statusLabel ?? "Instalando", tone: "progress" };
}

function EnvBody({ env }: { env: Deployment }) {
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
      {env.versionNumber ? <span>versão {env.versionNumber}</span> : null}
      {env.status === "failed" && env.message ? <span className="text-destructive">{env.message}</span> : null}
      {env.status === "ready" && env.url ? (
        <a href={env.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-primary hover:underline">
          Abrir <ExternalLink className="h-3 w-3" aria-hidden />
        </a>
      ) : null}
      {env.workflowRunUrl ? (
        <a href={env.workflowRunUrl} target="_blank" rel="noreferrer" className="hover:underline">
          detalhes técnicos
        </a>
      ) : null}
    </div>
  );
}

export function ApprovalList({ items, compact = false }: { items: Approval[]; compact?: boolean }) {
  if (!items.length) return null;
  return (
    <ul className={cn(compact ? "inline-flex flex-wrap gap-1" : "space-y-1")} aria-label="Decisões do negócio">
      {items.map((a) => (
        <li key={a.id} className="text-xs" data-testid="approval-item">
          <span className={cn("font-medium", a.decision === "approved" ? "text-success" : "text-[hsl(38_92%_32%)]")}>
            {a.decision === "approved" ? "Aprovada" : "Ajustes pedidos"}
          </span>
          {!compact ? (
            <>
              {" "}
              por {a.approverEmail} · {timeAgo(a.at)}
            </>
          ) : null}
          {a.adminOverride ? (
            <Badge variant="warning" className="ml-1" title="Aprovação feita por admin que também publicou a versão; registrada para auditoria.">
              <ShieldAlert className="h-3 w-3" aria-hidden /> Aprovado por admin (exceção)
            </Badge>
          ) : null}
          {!compact && a.comment ? <p className="italic text-muted-foreground">“{a.comment}”</p> : null}
        </li>
      ))}
    </ul>
  );
}

function toneText(d: Detail) {
  return d.tone === "success"
    ? "text-success"
    : d.tone === "error"
      ? "text-destructive"
      : d.tone === "warning" || d.tone === "progress"
        ? "text-[hsl(38_92%_32%)]"
        : "text-muted-foreground";
}

function StepIcon({ done, detail }: { done: boolean; detail: Detail | null }) {
  const cls = "mt-0.5 h-5 w-5 shrink-0";
  if (done) return <CheckCircle2 className={cn(cls, "text-success")} aria-label="concluído" />;
  if (detail?.tone === "error") return <XCircle className={cn(cls, "text-destructive")} aria-label="com problema" />;
  if (detail?.tone === "progress") return <Loader2 className={cn(cls, "animate-spin text-[hsl(38_92%_32%)]")} aria-label="em andamento" />;
  if (detail?.tone === "warning") return <ShieldAlert className={cn(cls, "text-[hsl(38_92%_32%)]")} aria-label="atenção" />;
  return <Circle className={cn(cls, "text-muted-foreground")} aria-label="pendente" />;
}
