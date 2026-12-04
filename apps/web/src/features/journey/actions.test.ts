import { primaryAction } from "./actions";
import { computeJourney } from "@/mocks/journey";
import type { ProjectState } from "@/api/types";

const j = (state: ProjectState, publishedByMe = false) =>
  computeJourney({ projectId: "p", state, roles: ["maker", "business_approver"], releaseNumber: 1, liveVersionNumber: null, publishedByMe });

test.each([
  ["building", "publish"],
  ["changes_requested", "send_message"],
  ["staging_failed", "send_message"],
  ["in_tech_review", undefined],
  ["deploying_staging", undefined],
  ["in_business_review", "approve"],
  ["setup_failed", "retry_setup"],
] as const)("%s → destaque %s", (state, expected) => {
  expect(primaryAction(j(state))?.id).toBe(expected);
});

test("quem publicou não tem 'Aprovar' em destaque", () => {
  expect(primaryAction(j("in_business_review", true))).toBeUndefined();
});

test("falha no teste por credencial pendente (TI): destaque é tentar de novo; sem o aviso, conversar", () => {
  const base = j("staging_failed");
  expect(primaryAction(base)?.id).toBe("send_message");
  const withNotice = { ...base, notices: [{ kind: "deploy_credentials_pending", title: "Aguardando a TI" }] };
  expect(primaryAction(withNotice)?.id).toBe("retry_staging");
  // Outro aviso qualquer não muda o destaque.
  expect(primaryAction({ ...base, notices: [{ kind: "outro", title: "x" }] })?.id).toBe("send_message");
});
