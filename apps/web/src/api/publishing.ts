// Hooks de publicação (T10): releases, pedidos de revisão (PRs) e aprovações do negócio.
import { useQuery } from "@tanstack/react-query";
import { api } from "./client";
import { unwrap } from "./errors";
import type { components } from "./schema";

type S = components["schemas"];
export type Release = S["Release"];
export type PullRequest = S["PullRequest"];
export type Approval = S["Approval"];

export const pk = {
  releases: (p: string) => ["project", p, "releases"] as const,
  pullRequests: (p: string) => ["project", p, "pull-requests"] as const,
  approvals: (p: string) => ["project", p, "approvals"] as const,
};

export function useReleases(projectId: string, refetchInterval?: number) {
  return useQuery({
    queryKey: pk.releases(projectId),
    queryFn: async () => unwrap(await api.GET("/projects/{projectId}/releases", { params: { path: { projectId } } })).items,
    refetchInterval,
  });
}

export function usePullRequests(projectId: string, refetchInterval?: number) {
  return useQuery({
    queryKey: pk.pullRequests(projectId),
    queryFn: async () => unwrap(await api.GET("/projects/{projectId}/pull-requests", { params: { path: { projectId } } })).items,
    refetchInterval,
  });
}

export function useApprovals(projectId: string, refetchInterval?: number) {
  return useQuery({
    queryKey: pk.approvals(projectId),
    queryFn: async () => unwrap(await api.GET("/projects/{projectId}/approvals", { params: { path: { projectId } } })).items,
    refetchInterval,
  });
}
