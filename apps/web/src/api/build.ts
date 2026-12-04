// Hooks do espaço de construção (T9): conversa, eventos de turn, versões/arquivos, prévia, ambientes e dados.
import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./client";
import { ApiError, unwrap } from "./errors";
import type { components } from "./schema";

type S = components["schemas"];
export type Message = S["Message"];
export type Turn = S["Turn"];
export type TurnEvent = S["TurnEvent"];
export type TurnStatus = S["TurnStatus"];
export type AppVersion = S["AppVersion"];
export type FileEntry = S["FileEntry"];
export type FileContent = S["FileContent"];
export type VersionDiff = S["VersionDiff"];
export type Deployment = S["Deployment"];
export type Warehouse = S["Warehouse"];
export type CatalogItem = S["CatalogItem"];
export type TableSummary = S["TableSummary"];
export type TableDetail = S["TableDetail"];
export type DataSources = S["DataSources"];

export const bk = {
  messages: (p: string) => ["project", p, "messages"] as const,
  versions: (p: string) => ["project", p, "versions"] as const,
  files: (p: string, v: string) => ["project", p, "files", v] as const,
  content: (p: string, v: string, path: string) => ["project", p, "content", v, path] as const,
  diff: (p: string, v: string) => ["project", p, "diff", v] as const,
  preview: (p: string) => ["project", p, "preview"] as const,
  environments: (p: string) => ["project", p, "environments"] as const,
  dataSources: (p: string) => ["project", p, "data-sources"] as const,
};

const TERMINAL: TurnStatus[] = ["succeeded", "failed", "cancelled"];
export const isTerminal = (s?: TurnStatus | null) => !!s && TERMINAL.includes(s);

// --- Conversa -------------------------------------------------------------------------------

export function useMessages(projectId: string) {
  return useQuery({
    queryKey: bk.messages(projectId),
    queryFn: async () =>
      unwrap(await api.GET("/projects/{projectId}/messages", { params: { path: { projectId }, query: { limit: 200 } } }))
        .items,
  });
}

export function useSendMessage(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (text: string) =>
      unwrap(await api.POST("/projects/{projectId}/messages", { params: { path: { projectId } }, body: { text } })),
    onSuccess: (res) => {
      // A mensagem devolvida já vem com segredos removidos pelo backend ("[segredo removido]").
      qc.setQueryData<Message[]>(bk.messages(projectId), (old) => (old ? [...old, res.message] : [res.message]));
      // Recarrega logo em seguida: o aviso de sistema sobre o segredo removido chega logo depois do envio.
      qc.invalidateQueries({ queryKey: bk.messages(projectId) });
    },
    onError: (err) => {
      // turn_in_progress: já há um turn ativo → recarrega o projeto para acompanhar o turn existente.
      if (err instanceof ApiError && err.code === "turn_in_progress") qc.invalidateQueries({ queryKey: ["project", projectId] });
    },
  });
}

export function useCancelTurn(projectId: string) {
  return useMutation({
    mutationFn: async (turnId: string) =>
      unwrap(await api.POST("/projects/{projectId}/turns/{turnId}/cancel", { params: { path: { projectId, turnId } } })),
  });
}

export interface TurnStep {
  key: string;
  label: string;
  status: "started" | "finished" | "failed";
}

export interface TurnView {
  status: TurnStatus | null;
  statusLabel: string | null;
  /** Rascunho ao vivo (soma dos assistant_delta). Substituído por finalText quando chega assistant_message. */
  draftText: string;
  finalText: string | null;
  steps: TurnStep[];
  filesChanged: { path: string; change: string }[];
  version: { versionId: string; number: number; summary: string } | null;
  previewStatus: string | null;
  error: { title: string; detail?: string } | null;
  done: boolean;
  /** O último evento foi um assistant_delta (deltas seguidos são pedaços do mesmo texto). */
  lastWasDelta?: boolean;
}

export const emptyTurnView: TurnView = {
  status: null,
  statusLabel: null,
  draftText: "",
  finalText: null,
  steps: [],
  filesChanged: [],
  version: null,
  previewStatus: null,
  error: null,
  done: false,
};

type Data = Record<string, unknown>;
const str = (d: Data, k: string) => (typeof d[k] === "string" ? (d[k] as string) : "");

/** Reduz a sequência de eventos ao estado exibido na conversa (puro; testado). */
export function reduceTurnEvents(prev: TurnView, events: TurnEvent[]): TurnView {
  let v = prev;
  for (const e of events) {
    const d = (e.data ?? {}) as Data;
    const prevWasDelta = !!v.lastWasDelta;
    v = { ...v, lastWasDelta: e.type === "assistant_delta" };
    switch (e.type) {
      case "status":
        v = { ...v, status: (str(d, "status") as TurnStatus) || v.status, statusLabel: str(d, "label") || v.statusLabel };
        break;
      case "assistant_delta": {
        // O backend agrupa o streaming em pedaços (≥0,25 s ou ≥120 caracteres), que podem cortar uma
        // palavra ao meio: deltas seguidos são concatenados sem nada entre eles. Só abrimos um novo
        // parágrafo quando outro evento (ex.: uma ferramenta) veio entre duas narrações.
        const sep = !prevWasDelta && v.draftText && !v.draftText.endsWith("\n") ? "\n\n" : "";
        v = { ...v, draftText: v.draftText + sep + str(d, "text") };
        break;
      }
      case "assistant_message":
        v = { ...v, finalText: str(d, "content") };
        break;
      case "tool_call": {
        const key = `${str(d, "tool")}:${str(d, "label")}`;
        const status = (str(d, "status") || "started") as TurnStep["status"];
        const idx = v.steps.findIndex((s) => s.key === key && s.status === "started");
        const steps = [...v.steps];
        if (idx >= 0 && status !== "started") steps[idx] = { ...steps[idx], status };
        else if (status === "started") steps.push({ key, label: str(d, "label") || str(d, "tool"), status });
        v = { ...v, steps };
        break;
      }
      case "file_changed": {
        const path = str(d, "path");
        v = { ...v, filesChanged: [...v.filesChanged.filter((f) => f.path !== path), { path, change: str(d, "change") }] };
        break;
      }
      case "version_created":
        v = { ...v, version: { versionId: str(d, "versionId"), number: Number(d.number ?? 0), summary: str(d, "summary") } };
        break;
      case "preview_status":
        v = { ...v, previewStatus: str(d, "status") };
        break;
      case "error":
        v = { ...v, error: { title: str(d, "title") || "Algo deu errado", detail: str(d, "detail") || undefined } };
        break;
      case "done":
        v = { ...v, done: true, status: (str(d, "status") as TurnStatus) || v.status };
        break;
    }
  }
  return v;
}

/**
 * Acompanha um turn por polling de eventos com cursor (`after=lastSeq`), a cada `intervalMs`,
 * até o evento `done` (sempre o último, contrato T6). Chama `onDone` uma única vez.
 */
export function useTurnStream(
  projectId: string,
  turnId: string | null | undefined,
  opts: { intervalMs?: number; onDone?: (v: TurnView) => void } = {},
) {
  const [view, setView] = useState<TurnView>(emptyTurnView);
  const onDoneRef = useRef(opts.onDone);
  onDoneRef.current = opts.onDone;
  const interval = opts.intervalMs ?? 1000;

  useEffect(() => {
    setView(emptyTurnView);
    if (!turnId) return;
    let cancelled = false;
    let lastSeq = 0;
    let acc = emptyTurnView;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let failures = 0;

    const tick = async () => {
      try {
        const res = unwrap(
          await api.GET("/projects/{projectId}/turns/{turnId}/events", {
            params: { path: { projectId, turnId }, query: lastSeq ? { after: lastSeq } : {} },
          }),
        );
        failures = 0;
        if (cancelled) return;
        if (res.items.length) {
          acc = reduceTurnEvents(acc, res.items);
          lastSeq = Math.max(lastSeq, res.lastSeq, ...res.items.map((e) => e.seq));
        }
        if (!acc.done && isTerminal(res.turnStatus) && res.items.length === 0) {
          // Terminal sem 'done' entregue (não deveria ocorrer): encerra mesmo assim.
          acc = { ...acc, done: true, status: res.turnStatus };
        }
        setView(acc);
        if (acc.done) {
          onDoneRef.current?.(acc);
          return;
        }
      } catch {
        failures += 1;
        if (failures >= 5) {
          setView({ ...acc, error: { title: "Perdemos a conexão com o assistente", detail: "Recarregue a página para ver o resultado." } });
          return;
        }
      }
      if (!cancelled) timer = setTimeout(tick, interval);
    };
    tick();
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [projectId, turnId, interval]);

  return view;
}

// --- Versões e arquivos -------------------------------------------------------------------------

export function useVersions(projectId: string) {
  return useQuery({
    queryKey: bk.versions(projectId),
    queryFn: async () =>
      unwrap(await api.GET("/projects/{projectId}/versions", { params: { path: { projectId }, query: { limit: 100 } } })).items,
  });
}

export function useFiles(projectId: string, versionId: string) {
  return useQuery({
    queryKey: bk.files(projectId, versionId),
    queryFn: async () =>
      unwrap(await api.GET("/projects/{projectId}/versions/{versionId}/files", { params: { path: { projectId, versionId } } })),
  });
}

export function useFileContent(projectId: string, versionId: string, path: string | null) {
  return useQuery({
    queryKey: bk.content(projectId, versionId, path ?? ""),
    enabled: !!path,
    staleTime: versionId === "draft" ? 0 : Infinity,
    queryFn: async () =>
      unwrap(
        await api.GET("/projects/{projectId}/versions/{versionId}/files/content", {
          params: { path: { projectId, versionId }, query: { path: path! } },
        }),
      ),
  });
}

export function useVersionDiff(projectId: string, versionId: string | null) {
  return useQuery({
    queryKey: bk.diff(projectId, versionId ?? ""),
    enabled: !!versionId,
    staleTime: Infinity,
    queryFn: async () =>
      unwrap(await api.GET("/projects/{projectId}/versions/{versionId}/diff", { params: { path: { projectId, versionId: versionId! } } })),
  });
}

export function useRestoreVersion(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (versionId: string) =>
      unwrap(await api.POST("/projects/{projectId}/versions/{versionId}/restore", { params: { path: { projectId, versionId } } })),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["project", projectId] }),
  });
}

// --- Prévia e ambientes -----------------------------------------------------------------------

const BUSY: Deployment["status"][] = ["pending", "deploying"];
export const isDeploying = (d?: Deployment | null) => !!d && BUSY.includes(d.status);

export function usePreview(projectId: string) {
  return useQuery({
    queryKey: bk.preview(projectId),
    queryFn: async (): Promise<Deployment | null> => {
      const res = await api.GET("/projects/{projectId}/preview", { params: { path: { projectId } } });
      if (res.response.status === 404) return null; // prévia nunca criada
      return unwrap(res);
    },
    // Implantando: acompanha a cada 3 s. Pronta: "batimento" a cada 10 min enquanto a aba está visível —
    // o backend só registra uso (last_viewed_at) em GET /preview e desliga prévias ociosas há 2 h
    // (VS_PREVIEW_IDLE_HOURS); sem isso, quem usa só o iframe teria a prévia desligada no meio do uso.
    // (O react-query não repete com a aba em segundo plano: refetchIntervalInBackground=false.)
    refetchInterval: (q) => previewPollInterval(q.state.data),
  });
}

export const PREVIEW_HEARTBEAT_MS = 10 * 60_000;
export function previewPollInterval(d: Deployment | null | undefined): number | false {
  if (isDeploying(d)) return 3_000;
  return d?.status === "ready" ? PREVIEW_HEARTBEAT_MS : false;
}

export function useRefreshPreview(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () => unwrap(await api.POST("/projects/{projectId}/preview", { params: { path: { projectId } } })),
    onSuccess: (d) => {
      qc.setQueryData(bk.preview(projectId), d);
      qc.invalidateQueries({ queryKey: bk.environments(projectId) });
    },
  });
}

export function useEnvironments(projectId: string, refetchInterval?: number) {
  return useQuery({
    queryKey: bk.environments(projectId),
    queryFn: async () =>
      unwrap(await api.GET("/projects/{projectId}/environments", { params: { path: { projectId } } })).items,
    refetchInterval: (q) => (q.state.data?.some(isDeploying) ? 3_000 : (refetchInterval ?? false)),
  });
}

// --- Dados do Databricks ------------------------------------------------------------------------

export function useWarehouses(enabled = true) {
  return useQuery({
    queryKey: ["data", "warehouses"],
    enabled,
    staleTime: 60_000,
    queryFn: async () => unwrap(await api.GET("/data/warehouses")).items,
  });
}

export function useCatalogs(enabled = true) {
  return useQuery({
    queryKey: ["data", "catalogs"],
    enabled,
    staleTime: 60_000,
    queryFn: async () => unwrap(await api.GET("/data/catalogs")).items,
  });
}

export function useSchemas(catalog: string | null) {
  return useQuery({
    queryKey: ["data", "schemas", catalog],
    enabled: !!catalog,
    staleTime: 60_000,
    queryFn: async () => unwrap(await api.GET("/data/catalogs/{catalog}/schemas", { params: { path: { catalog: catalog! } } })).items,
  });
}

export function useTables(catalog: string | null, schema: string | null) {
  return useQuery({
    queryKey: ["data", "tables", catalog, schema],
    enabled: !!catalog && !!schema,
    staleTime: 60_000,
    queryFn: async () =>
      unwrap(
        await api.GET("/data/catalogs/{catalog}/schemas/{schema}/tables", { params: { path: { catalog: catalog!, schema: schema! } } }),
      ).items,
  });
}

export function useTableDetail(fullName: string | null, opts: { sample?: boolean; warehouseId?: string | null } = {}) {
  return useQuery({
    queryKey: ["data", "table", fullName, !!opts.sample, opts.warehouseId ?? null],
    enabled: !!fullName,
    staleTime: 60_000,
    retry: false,
    queryFn: async () =>
      unwrap(
        await api.GET("/data/tables/{fullName}", {
          params: {
            path: { fullName: fullName! },
            query: { ...(opts.sample ? { sample: true } : {}), ...(opts.warehouseId ? { warehouseId: opts.warehouseId } : {}) },
          },
        }),
      ),
  });
}

export function useDataSources(projectId: string) {
  return useQuery({
    queryKey: bk.dataSources(projectId),
    queryFn: async () => unwrap(await api.GET("/projects/{projectId}/data-sources", { params: { path: { projectId } } })),
  });
}

export function useSaveDataSources(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: { warehouseId?: string; tables: string[] }) =>
      unwrap(await api.PUT("/projects/{projectId}/data-sources", { params: { path: { projectId } }, body })),
    onSuccess: (d) => {
      qc.setQueryData(bk.dataSources(projectId), d);
      // PUT gera nova versão (source=platform) e atualiza a prévia.
      qc.invalidateQueries({ queryKey: ["project", projectId] });
    },
  });
}

/** Depois que um turn termina: atualiza conversa, versões, arquivos, prévia e jornada. */
export function invalidateAfterTurn(qc: ReturnType<typeof useQueryClient>, projectId: string) {
  qc.invalidateQueries({ queryKey: ["project", projectId] });
}
