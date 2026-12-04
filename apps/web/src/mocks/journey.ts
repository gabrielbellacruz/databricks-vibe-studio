// Cálculo do view model da jornada NO MOCK, espelhando o que o backend faz a partir de
// contracts/state-machine.json. A UI real nunca recalcula regras: ela só renderiza GET /journey.
import sm from "../../../../contracts/state-machine.json";
import type { ActionId, Journey, ProjectState, Role } from "@/api/types";

type SmState = {
  stage: number;
  stageStatus: "current" | "error" | "done";
  waitingOn: Journey["waitingOn"];
  title: string;
  whatNow: string;
  nextSteps: string[];
  actions: ActionId[];
};

export const machine = sm as unknown as {
  stages: { number: number; id: Journey["stages"][number]["id"]; label: string; description: string }[];
  actions: Record<ActionId, { label: string; roles: Role[] }>;
  states: Record<ProjectState, SmState>;
  transitions: { from: ProjectState; event: string; to: ProjectState; by: string; effects?: string[] }[];
};

export function stageOf(state: ProjectState): number {
  return machine.states[state].stage;
}

export function nextState(from: ProjectState, event: string): ProjectState | null {
  return machine.transitions.find((t) => t.from === from && t.event === event)?.to ?? null;
}

export function transitionsFrom(from: ProjectState) {
  return machine.transitions.filter((t) => t.from === from);
}

export interface JourneyInput {
  projectId: string;
  state: ProjectState;
  roles: Role[];
  releaseNumber: number;
  liveVersionNumber: number | null;
  /** O usuário atual publicou a release corrente (segregação de funções, C4). */
  publishedByMe: boolean;
  links?: Journey["links"];
  lastError?: Journey["lastError"];
  completedAt?: Partial<Record<number, string>>;
  notices?: Journey["notices"];
}

export function computeJourney(i: JourneyInput): Journey {
  const st = machine.states[i.state];
  const current = st.stage;
  const stages = machine.stages.map((s) => {
    let status: Journey["stages"][number]["status"];
    if (i.state === "live") status = "done";
    else if (s.number < current) status = "done";
    else if (s.number === current) status = st.stageStatus === "error" ? "error" : "current";
    else status = "upcoming";
    return { ...s, status, completedAt: status === "done" ? i.completedAt?.[s.number] ?? null : null };
  });
  const actions = st.actions.map((id) => {
    const def = machine.actions[id];
    const hasRole = def.roles.some((r) => i.roles.includes(r));
    let enabled = hasRole;
    let disabledReason: string | undefined;
    if (!hasRole) {
      disabledReason =
        id === "approve" || id === "reject"
          ? "Somente quem aprova pelo negócio nesta área pode fazer isso."
          : "Você não tem permissão para esta ação nesta área.";
    } else if ((id === "approve") && i.publishedByMe) {
      enabled = false;
      disabledReason =
        "Você enviou esta versão para revisão. Para garantir a segregação de funções, outra pessoa do negócio precisa aprovar." +
        (i.roles.includes("admin") ? " Como admin da área, você pode fazer uma aprovação excepcional com justificativa." : "");
    }
    return { id, label: def.label, enabled, ...(disabledReason ? { disabledReason } : {}) };
  });
  return {
    projectId: i.projectId,
    state: i.state,
    currentStage: current,
    title: st.title,
    whatNow: st.whatNow,
    nextSteps: st.nextSteps,
    waitingOn: st.waitingOn,
    releaseNumber: i.releaseNumber,
    liveVersionNumber: i.liveVersionNumber,
    stages,
    actions,
    links: i.links ?? {},
    lastError: i.lastError ?? null,
    ...(i.notices?.length ? { notices: i.notices } : {}),
  };
}
