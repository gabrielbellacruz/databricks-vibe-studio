import { businessDetail, prodDetail, stageDetails, techReviewDetail } from "./releaseStatus";
import type { PullRequest } from "@/api/publishing";
import { computeJourney } from "@/mocks/journey";

const pr = (o: Partial<PullRequest>): PullRequest => ({
  id: "1", kind: "feature_to_release", number: 1, url: "u", head: "feature/v1", base: "release/v1", state: "open",
  reviewState: "pending", checksState: "pending", releaseNumber: 1, ...o,
});

test.each([
  [{}, "Verificações automáticas em andamento"],
  [{ checksState: "success" }, "Aguardando a revisão da tecnologia"],
  [{ checksState: "failure" }, "As verificações automáticas encontraram problemas"],
  [{ reviewState: "changes_requested" }, "A tecnologia pediu ajustes"],
  [{ reviewState: "approved", checksState: "success" }, "Aprovada · entrando no ambiente de teste"],
  [{ state: "merged" }, "Aprovada pela tecnologia"],
  [{ state: "closed" }, "Pedido de revisão fechado sem aprovação"],
] as const)("revisão técnica %o → %s", (o, text) => {
  expect(techReviewDetail(pr(o as Partial<PullRequest>))?.text).toBe(text);
});

test("validação do negócio: ambiente e decisões", () => {
  const staging = { environment: "staging" as const, status: "ready" as const };
  expect(businessDetail({ environments: [staging] }, 1)?.text).toBe("No ambiente de teste · aguardando aprovação");
  expect(businessDetail({ environments: [{ ...staging, status: "deploying" }] }, 1)?.text).toBe("Instalando no ambiente de teste");
  const approved = { id: "a", releaseNumber: 1, decision: "approved" as const, approverEmail: "x@y.com", at: "2026-01-01T00:00:00Z" };
  expect(businessDetail({ environments: [staging], approvals: [approved] }, 1)?.text).toBe("Aprovada pelo negócio");
  expect(businessDetail({ approvals: [{ ...approved, adminOverride: true }] }, 1)?.text).toBe("Aprovada (exceção de admin)");
  expect(businessDetail({ approvals: [{ ...approved, decision: "rejected" }] }, 1)?.tone).toBe("warning");
});

test("ambiente oficial", () => {
  expect(prodDetail({ environments: [{ environment: "prod", status: "ready", releaseNumber: 2 }] })?.text).toBe("Versão 2 no ar");
  expect(prodDetail({ environments: [{ environment: "prod", status: "failed" }] })?.tone).toBe("error");
});

test("stepper: só etapas atuais/concluídas recebem detalhe", () => {
  const j = computeJourney({ projectId: "p", state: "in_tech_review", roles: ["maker"], releaseNumber: 1, liveVersionNumber: null, publishedByMe: true });
  const d = stageDetails(j, { pullRequests: [pr({ checksState: "success" })], environments: [{ environment: "staging", status: "not_deployed" }] });
  expect(d[3]?.text).toBe("Aguardando a revisão da tecnologia");
  expect(d[4]).toBeUndefined();
  expect(d[5]).toBeUndefined();
});
