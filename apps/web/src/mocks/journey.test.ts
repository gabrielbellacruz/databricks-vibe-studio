import { computeJourney, machine } from "./journey";
import type { ProjectState } from "@/api/types";

const ALL_ROLES = ["maker", "tech_reviewer", "business_approver", "admin"] as const;

describe("journey (mock espelha state-machine.json)", () => {
  const states = Object.keys(machine.states) as ProjectState[];

  test("cobre os 13 estados", () => expect(states).toHaveLength(13));

  test.each(states)("%s: 5 etapas, etapa atual coerente, textos em pt-BR", (state) => {
    const j = computeJourney({ projectId: "p", state, roles: [...ALL_ROLES], releaseNumber: 1, liveVersionNumber: null, publishedByMe: false });
    expect(j.stages).toHaveLength(5);
    expect(j.title.length).toBeGreaterThan(5);
    expect(j.whatNow.length).toBeGreaterThan(10);
    const active = j.stages.filter((s) => s.status === "current" || s.status === "error");
    if (state === "live") expect(j.stages.every((s) => s.status === "done")).toBe(true);
    else {
      expect(active).toHaveLength(1);
      expect(active[0].number).toBe(j.currentStage);
      expect(j.stages.filter((s) => s.number < j.currentStage).every((s) => s.status === "done")).toBe(true);
      expect(j.stages.filter((s) => s.number > j.currentStage).every((s) => s.status === "upcoming")).toBe(true);
    }
  });

  test("segregação de funções: quem publicou não aprova (disabledReason)", () => {
    const j = computeJourney({ projectId: "p", state: "in_business_review", roles: ["maker", "business_approver"], releaseNumber: 1, liveVersionNumber: null, publishedByMe: true });
    const approve = j.actions.find((a) => a.id === "approve")!;
    expect(approve.enabled).toBe(false);
    expect(approve.disabledReason).toMatch(/segregação/);
  });

  test("sem papel de aprovador: aprovar/pedir ajustes desabilitados com motivo", () => {
    const j = computeJourney({ projectId: "p", state: "in_business_review", roles: ["maker"], releaseNumber: 1, liveVersionNumber: null, publishedByMe: false });
    expect(j.actions.filter((a) => a.id === "approve" || a.id === "reject").every((a) => !a.enabled && a.disabledReason)).toBe(true);
  });
});
