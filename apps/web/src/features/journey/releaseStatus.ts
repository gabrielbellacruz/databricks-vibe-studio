// Tradução, em linguagem de negócio, do andamento técnico de uma publicação (PR, CI, ambientes e aprovação).
// Só descreve o que o backend já informou: não decide transições (quem decide é GET /journey).
import type { Deployment, Journey } from "@/api/types";
import type { Approval, PullRequest, Release } from "@/api/publishing";

export type Tone = "neutral" | "progress" | "success" | "warning" | "error";

export interface Detail {
  text: string;
  tone: Tone;
}

export interface PublishingData {
  releases?: Release[];
  pullRequests?: PullRequest[];
  approvals?: Approval[];
  environments?: Deployment[];
}

const latest = <T extends { releaseNumber?: number }>(items: T[] | undefined, n: number | undefined) =>
  items?.filter((i) => n === undefined || i.releaseNumber === n).at(-1) ?? items?.at(-1);

export function featurePr(d: PublishingData, releaseNumber?: number): PullRequest | undefined {
  const prs = d.pullRequests?.filter((p) => p.kind === "feature_to_release");
  return latest(prs, releaseNumber);
}

export function promotionPr(d: PublishingData, releaseNumber?: number): PullRequest | undefined {
  const prs = d.pullRequests?.filter((p) => p.kind === "release_to_main");
  return latest(prs, releaseNumber);
}

export function approvalsOf(d: PublishingData, releaseNumber?: number): Approval[] {
  return (d.approvals ?? []).filter((a) => releaseNumber === undefined || a.releaseNumber === releaseNumber);
}

/** Situação da revisão técnica (PR feature/vN → release/vN). */
export function techReviewDetail(pr: PullRequest | undefined): Detail | null {
  if (!pr) return null;
  if (pr.state === "merged") return { text: "Aprovada pela tecnologia", tone: "success" };
  if (pr.state === "closed") return { text: "Pedido de revisão fechado sem aprovação", tone: "warning" };
  if (pr.reviewState === "changes_requested") return { text: "A tecnologia pediu ajustes", tone: "warning" };
  if (pr.checksState === "failure") return { text: "As verificações automáticas encontraram problemas", tone: "error" };
  if (pr.reviewState === "approved") {
    return pr.checksState === "pending"
      ? { text: "Aprovada · verificações automáticas em andamento", tone: "progress" }
      : { text: "Aprovada · entrando no ambiente de teste", tone: "progress" };
  }
  if (pr.checksState === "pending") return { text: "Verificações automáticas em andamento", tone: "progress" };
  return { text: "Aguardando a revisão da tecnologia", tone: "neutral" };
}

function envDetail(env: Deployment | undefined, labels: { deploying: string; failed: string; ready: string }): Detail | null {
  if (!env) return null;
  if (env.status === "pending" || env.status === "deploying") return { text: labels.deploying, tone: "progress" };
  if (env.status === "failed") return { text: labels.failed, tone: "error" };
  if (env.status === "ready") return { text: labels.ready, tone: "success" };
  return null;
}

/** Situação da validação do negócio (ambiente de teste + decisões). */
export function businessDetail(d: PublishingData, releaseNumber?: number): Detail | null {
  const decisions = approvalsOf(d, releaseNumber);
  const last = decisions.at(-1);
  if (last?.decision === "approved") return { text: last.adminOverride ? "Aprovada (exceção de admin)" : "Aprovada pelo negócio", tone: "success" };
  if (last?.decision === "rejected") return { text: "O negócio pediu ajustes", tone: "warning" };
  const staging = d.environments?.find((e) => e.environment === "staging");
  return envDetail(staging, {
    deploying: "Instalando no ambiente de teste",
    failed: "Falha no ambiente de teste",
    ready: "No ambiente de teste · aguardando aprovação",
  });
}

export function prodDetail(d: PublishingData, liveVersion?: number | null): Detail | null {
  const prod = d.environments?.find((e) => e.environment === "prod");
  if (prod?.status === "ready" || (!prod && liveVersion)) {
    const n = prod?.releaseNumber ?? liveVersion;
    return { text: n ? `Versão ${n} no ar` : "No ar", tone: "success" };
  }
  return envDetail(prod, { deploying: "Publicando no ambiente oficial", failed: "Falha na publicação oficial", ready: "No ar" });
}

/**
 * Detalhe curto exibido sob cada etapa do stepper. Etapas futuras não recebem detalhe; etapas já
 * concluídas mostram o desfecho (ex.: "Aprovada pela tecnologia").
 */
export function stageDetails(journey: Journey, d: PublishingData): Partial<Record<number, Detail>> {
  const n = journey.releaseNumber;
  const out: Partial<Record<number, Detail>> = {};
  const status = (num: number) => journey.stages.find((s) => s.number === num)?.status;
  const active = (num: number) => status(num) === "current" || status(num) === "error" || status(num) === "done";

  // Em live o ciclo corrente já é o próximo (N+1): mostramos o desfecho da versão no ar.
  const cycle = journey.state === "live" && journey.liveVersionNumber ? journey.liveVersionNumber : n;

  if (active(3)) {
    const det = techReviewDetail(featurePr(d, cycle));
    if (det) out[3] = det;
  }
  if (active(4)) {
    const det = businessDetail(d, cycle);
    if (det) out[4] = det;
  }
  if (active(5)) {
    const det = prodDetail(d, journey.liveVersionNumber);
    if (det) out[5] = det;
  }
  // Novo ciclo depois de uma versão no ar: a etapa 5 lembra o que está no ar.
  if (journey.liveVersionNumber && !out[5] && journey.state !== "live") {
    out[5] = { text: `Versão ${journey.liveVersionNumber} continua no ar`, tone: "success" };
  }
  return out;
}

export const RELEASE_STATE_LABEL: Record<Release["state"], string> = {
  open: "Em revisão técnica",
  in_staging: "No ambiente de teste",
  approved: "Aprovada pelo negócio",
  live: "No ar",
  abandoned: "Substituída por uma nova versão",
};
