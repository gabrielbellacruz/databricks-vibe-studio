import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./client";
import { unwrap } from "./errors";
import type { ApprovalCreate, AreaCreate, Journey, Operation, ProjectCreate } from "./types";

export const qk = {
  me: ["me"] as const,
  config: ["config"] as const,
  areas: ["areas"] as const,
  area: (id: string) => ["areas", id] as const,
  templates: ["templates"] as const,
  projects: (areaId?: string) => ["projects", { areaId: areaId ?? null }] as const,
  project: (id: string) => ["project", id] as const,
  journey: (id: string) => ["project", id, "journey"] as const,
  activity: (id: string) => ["project", id, "activity"] as const,
  operation: (id: string) => ["operation", id] as const,
};

export function useMe() {
  return useQuery({ queryKey: qk.me, queryFn: async () => unwrap(await api.GET("/me")), staleTime: 60_000 });
}

export function useConfig() {
  return useQuery({ queryKey: qk.config, queryFn: async () => unwrap(await api.GET("/config")), staleTime: 300_000 });
}

export function useAreas() {
  return useQuery({ queryKey: qk.areas, queryFn: async () => unwrap(await api.GET("/areas")).items });
}

export function useArea(areaId: string) {
  return useQuery({
    queryKey: qk.area(areaId),
    enabled: !!areaId,
    queryFn: async () => unwrap(await api.GET("/areas/{areaId}", { params: { path: { areaId } } })),
  });
}

export function useTemplates() {
  return useQuery({
    queryKey: qk.templates,
    queryFn: async () => unwrap(await api.GET("/templates")).items,
    staleTime: 300_000,
  });
}

export function useProjects(areaId?: string) {
  return useQuery({
    queryKey: qk.projects(areaId),
    queryFn: async () =>
      unwrap(await api.GET("/projects", { params: { query: areaId ? { areaId, limit: 200 } : { limit: 200 } } })).items,
  });
}

/** Intervalo de atualização: rápido enquanto o sistema trabalha, lento quando depende de pessoas. */
export function journeyPollInterval(j: Journey | undefined): number {
  if (!j) return 5_000;
  return j.waitingOn === "system" ? 3_000 : 15_000;
}

export function useProject(projectId: string, refetchInterval?: number) {
  return useQuery({
    queryKey: qk.project(projectId),
    queryFn: async () => unwrap(await api.GET("/projects/{projectId}", { params: { path: { projectId } } })),
    refetchInterval,
  });
}

export function useJourney(projectId: string) {
  return useQuery({
    queryKey: qk.journey(projectId),
    queryFn: async () => unwrap(await api.GET("/projects/{projectId}/journey", { params: { path: { projectId } } })),
    refetchInterval: (q) => journeyPollInterval(q.state.data),
  });
}

export function useActivity(projectId: string, refetchInterval?: number) {
  return useQuery({
    queryKey: qk.activity(projectId),
    queryFn: async () =>
      unwrap(
        await api.GET("/projects/{projectId}/activity", {
          params: { path: { projectId }, query: { limit: 30 } },
        }),
      ).items,
    refetchInterval,
  });
}

export function useOperation(operationId: string | null | undefined, intervalMs = 2_000) {
  return useQuery({
    queryKey: qk.operation(operationId ?? "none"),
    enabled: !!operationId,
    queryFn: async () =>
      unwrap(await api.GET("/operations/{operationId}", { params: { path: { operationId: operationId! } } })),
    refetchInterval: (q) => {
      const s = q.state.data?.status;
      return s === "succeeded" || s === "failed" ? false : intervalMs;
    },
  });
}

export function useCreateArea() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: AreaCreate) => unwrap(await api.POST("/areas", { body })),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qk.areas });
      qc.invalidateQueries({ queryKey: qk.me });
    },
  });
}

export function useCreateProject() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: ProjectCreate) => unwrap(await api.POST("/projects", { body })),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["projects"] });
      qc.invalidateQueries({ queryKey: qk.areas });
    },
  });
}

/** Ações da jornada (botões do stepper). Ações de construção (chat, dados, prévia) ficam na T9. */
export type JourneyCommand =
  | { kind: "retry_setup" }
  | { kind: "sync" }
  | { kind: "publish"; summary?: string }
  | { kind: "approval"; body: ApprovalCreate }
  | { kind: "retry_promotion" }
  | { kind: "retry_staging" };

export function useJourneyCommand(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (cmd: JourneyCommand): Promise<Operation | null> => {
      const path = { projectId };
      switch (cmd.kind) {
        case "retry_setup":
          return unwrap(await api.POST("/projects/{projectId}/retry-setup", { params: { path } }));
        case "sync":
          unwrap(await api.POST("/projects/{projectId}/sync", { params: { path } }));
          return null;
        case "publish":
          return unwrap(
            await api.POST("/projects/{projectId}/publish", {
              params: { path },
              body: cmd.summary ? { summary: cmd.summary } : {},
            }),
          );
        case "approval": {
          const res = unwrap(await api.POST("/projects/{projectId}/approvals", { params: { path }, body: cmd.body }));
          return res.operation ?? null;
        }
        case "retry_promotion":
          return unwrap(await api.POST("/projects/{projectId}/promote/retry", { params: { path } }));
        case "retry_staging":
          return unwrap(await api.POST("/projects/{projectId}/staging/retry", { params: { path } }));
      }
    },
    onSettled: () => qc.invalidateQueries({ queryKey: ["project", projectId] }),
  });
}

// --- Pessoas da área ----------------------------------------------------------------------------

export type AreaMember = import("./schema").components["schemas"]["AreaMember"];

export function useAreaMembers(areaId: string, enabled = true) {
  return useQuery({
    queryKey: ["areas", areaId, "members"] as const,
    enabled: !!areaId && enabled,
    queryFn: async () => unwrap(await api.GET("/areas/{areaId}/members", { params: { path: { areaId } } })).items,
  });
}

/** Substitui a lista inteira de membros (PUT); envie sempre todos. */
export function useReplaceMembers(areaId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (items: AreaMember[]) =>
      unwrap(await api.PUT("/areas/{areaId}/members", { params: { path: { areaId } }, body: { items } })).items,
    onSuccess: (items) => {
      qc.setQueryData(["areas", areaId, "members"], items);
      // Papéis podem ter mudado (inclusive os seus): atualiza áreas, "me" e projetos (allowedActions).
      qc.invalidateQueries({ queryKey: qk.areas });
      qc.invalidateQueries({ queryKey: qk.me });
      qc.invalidateQueries({ queryKey: ["project"] });
      qc.invalidateQueries({ queryKey: ["projects"] });
    },
  });
}

export type AreaUpdate = import("./schema").components["schemas"]["AreaUpdate"];

/** PATCH /areas/{id}: envie só os campos alterados. A resposta pode trazer warnings[]. */
export function useUpdateArea(areaId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: AreaUpdate) => unwrap(await api.PATCH("/areas/{areaId}", { params: { path: { areaId } }, body })),
    onSuccess: (area) => {
      qc.setQueryData(qk.area(areaId), area);
      qc.invalidateQueries({ queryKey: qk.areas });
    },
  });
}

/** DELETE /areas/{id} (só admin da plataforma; 409 area_not_empty se houver projetos não arquivados). */
export function useDeleteArea(areaId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const res = await api.DELETE("/areas/{areaId}", { params: { path: { areaId } } });
      unwrap(res);
    },
    onSuccess: () => {
      qc.removeQueries({ queryKey: qk.area(areaId) });
      qc.invalidateQueries({ queryKey: qk.areas });
      qc.invalidateQueries({ queryKey: qk.me });
    },
  });
}
