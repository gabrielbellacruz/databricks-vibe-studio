import { useEffect, useMemo, useState } from "react";
import { ChevronRight, Database, Eye, Plus, Save, Search, Table2, Trash2, Undo2 } from "lucide-react";
import {
  useCatalogs,
  useDataSources,
  useSaveDataSources,
  useSchemas,
  useTableDetail,
  useTables,
  useWarehouses,
  type CatalogItem,
} from "@/api/build";
import { ApiError, errorMessage } from "@/api/errors";
import type { JourneyAction } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/input";
import { Alert, EmptyState, Skeleton, Spinner } from "@/components/ui/misc";
import { cn } from "@/lib/utils";

const MAX_TABLES = 20;

export function DataPanel({ projectId, selectAction }: { projectId: string; selectAction?: JourneyAction }) {
  const sources = useDataSources(projectId);
  const save = useSaveDataSources(projectId);
  const editable = !!selectAction?.enabled;
  const warehouses = useWarehouses(editable);

  const saved = useMemo(() => sources.data?.tables.map((t) => t.fullName) ?? [], [sources.data]);
  const [tables, setTables] = useState<string[]>([]);
  // Escolha explícita do usuário ("" = não mexeu). O efetivo cai para o salvo e, sem ele, para uma sugestão.
  const [warehouseChoice, setWarehouseChoice] = useState<string>("");
  const [browsing, setBrowsing] = useState(false);
  const [inspect, setInspect] = useState<string | null>(null);

  useEffect(() => {
    if (sources.data) {
      setTables(sources.data.tables.map((t) => t.fullName));
      setWarehouseChoice("");
    }
  }, [sources.data]);
  const savedWarehouse = sources.data?.warehouseId ?? "";
  // Sugestão quando nada foi salvo: o primeiro em execução (ou o primeiro da lista). Não conta como alteração.
  const suggested = warehouses.data?.length ? (warehouses.data.find((w) => w.state === "RUNNING") ?? warehouses.data[0]).id : "";
  const warehouseId = warehouseChoice || savedWarehouse || suggested;
  const setWarehouseId = setWarehouseChoice;

  const tablesChanged = tables.length !== saved.length || tables.some((t, i) => t !== saved[i]);
  const dirty = tablesChanged || (!!warehouseChoice && warehouseChoice !== savedWarehouse);
  const full = tables.length >= MAX_TABLES;

  function toggle(fullName: string) {
    setTables((ts) => (ts.includes(fullName) ? ts.filter((t) => t !== fullName) : full ? ts : [...ts, fullName]));
  }

  if (sources.isLoading) return <Skeleton className="h-60" />;
  if (sources.error) return <Alert variant="error" title="Não conseguimos carregar os dados do projeto">{errorMessage(sources.error).detail}</Alert>;

  const saveErr = save.error ? dataError(save.error) : null;

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-end gap-3">
        <div className="min-w-0 flex-1">
          <h3 className="text-sm font-semibold">Dados que o app usa</h3>
          <p className="text-xs text-muted-foreground">
            O app lê as tabelas do Unity Catalog com a permissão de quem o usa — ninguém vê dados aos quais já não tem acesso.
          </p>
        </div>
        {editable ? (
          <Button size="sm" variant={browsing ? "secondary" : "outline"} onClick={() => setBrowsing((b) => !b)} aria-expanded={browsing}>
            <Plus /> {browsing ? "Fechar catálogo" : "Adicionar tabelas"}
          </Button>
        ) : null}
      </div>

      {!editable && selectAction?.disabledReason ? <Alert title="Escolha de dados indisponível agora">{selectAction.disabledReason}</Alert> : null}

      {tables.length === 0 ? (
        <EmptyState
          icon={<Database className="h-8 w-8" />}
          title="Nenhuma tabela escolhida"
          description="Escolha as tabelas que o app deve mostrar. O assistente usa os nomes e as colunas para criar as consultas."
          action={
            editable && !browsing ? (
              <Button size="sm" onClick={() => setBrowsing(true)}>
                <Plus /> Escolher tabelas
              </Button>
            ) : undefined
          }
        />
      ) : (
        <ul className="divide-y rounded-md border" aria-label="Tabelas escolhidas">
          {tables.map((t) => {
            const info = sources.data?.tables.find((x) => x.fullName === t);
            const isNew = !saved.includes(t);
            return (
              <li key={t} className="flex items-center gap-2 px-3 py-2 text-sm">
                <Table2 className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden />
                <span className="truncate font-mono text-xs">{t}</span>
                {isNew ? <Badge variant="accent">nova</Badge> : null}
                {info?.columns?.length ? <span className="text-xs text-muted-foreground">{info.columns.length} colunas</span> : null}
                <span className="ml-auto flex gap-1">
                  <Button size="sm" variant="ghost" className="h-7" onClick={() => setInspect(inspect === t ? null : t)} aria-label={`Ver detalhes de ${t}`}>
                    <Eye />
                  </Button>
                  {editable ? (
                    <Button size="sm" variant="ghost" className="h-7" onClick={() => toggle(t)} aria-label={`Remover ${t}`}>
                      <Trash2 />
                    </Button>
                  ) : null}
                </span>
              </li>
            );
          })}
        </ul>
      )}

      {editable ? (
        <div className="flex flex-wrap items-end gap-3">
          <div className="flex min-w-[220px] flex-col gap-1">
            <label htmlFor="data-warehouse" className="text-xs font-medium">
              SQL Warehouse (quem executa as consultas)
            </label>
            {warehouses.isLoading ? (
              <Skeleton className="h-9 w-64" />
            ) : warehouses.error ? (
              <p className="text-xs text-destructive">{errorMessage(warehouses.error).title}</p>
            ) : (
              <Select id="data-warehouse" value={warehouseId} onChange={(e) => setWarehouseId(e.target.value)} className="w-72">
                {!warehouseId ? <option value="">Escolha um warehouse</option> : null}
                {warehouses.data?.map((w) => (
                  <option key={w.id} value={w.id}>
                    {w.name}
                    {w.serverless ? " · serverless" : ""}
                    {w.state !== "RUNNING" ? " · desligado" : ""}
                  </option>
                ))}
              </Select>
            )}
          </div>
          <div className="ml-auto flex items-center gap-2">
            <span className="text-xs text-muted-foreground">
              {tables.length}/{MAX_TABLES} tabelas
            </span>
            {dirty ? (
              <Button
                size="sm"
                variant="ghost"
                onClick={() => {
                  setTables(saved);
                  setWarehouseId("");
                }}
              >
                <Undo2 /> Desfazer
              </Button>
            ) : null}
            <Button
              size="sm"
              disabled={!dirty || save.isPending || (tables.length > 0 && !warehouseId)}
              onClick={() => save.mutate({ tables, ...(warehouseId ? { warehouseId } : {}) })}
            >
              {save.isPending ? <Spinner /> : <Save />} Salvar dados do app
            </Button>
          </div>
        </div>
      ) : null}

      {saveErr ? <Alert variant="error" title={saveErr.title}>{saveErr.detail}</Alert> : null}
      {save.isSuccess && !dirty ? (
        <Alert title="Dados salvos">Criamos uma nova versão com as tabelas escolhidas e a prévia está sendo atualizada.</Alert>
      ) : null}

      {inspect ? <TableInspector fullName={inspect} warehouseId={warehouseId || null} onClose={() => setInspect(null)} /> : null}
      {browsing && editable ? (
        <CatalogBrowser selected={tables} full={full} onToggle={toggle} onInspect={setInspect} warehouseId={warehouseId || null} />
      ) : null}
    </div>
  );
}

function dataError(err: unknown) {
  if (err instanceof ApiError && err.code === "forbidden_data") {
    return {
      title: err.problem?.title ?? "Você não tem acesso a esta tabela",
      detail: err.detail ?? "Peça acesso (SELECT) ao responsável pelos dados no Unity Catalog.",
    };
  }
  return errorMessage(err);
}

function Column({
  title,
  items,
  loading,
  error,
  selected,
  onPick,
  emptyText,
}: {
  title: string;
  items?: CatalogItem[];
  loading: boolean;
  error: unknown;
  selected: string | null;
  onPick: (name: string) => void;
  emptyText: string;
}) {
  const [q, setQ] = useState("");
  const list = (items ?? []).filter((i) => i.name.toLowerCase().includes(q.trim().toLowerCase()));
  return (
    <div className="flex min-h-0 flex-col border-r last:border-r-0">
      <div className="border-b p-2">
        <p className="mb-1 text-xs font-semibold">{title}</p>
        <Input aria-label={`Buscar ${title.toLowerCase()}`} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Buscar…" className="h-7 text-xs" />
      </div>
      <ul className="max-h-64 min-h-0 overflow-auto p-1 text-xs" role="listbox" aria-label={title}>
        {loading ? (
          <li className="p-2">
            <Spinner />
          </li>
        ) : error ? (
          <li className="p-2 text-destructive">{dataError(error).title}</li>
        ) : list.length === 0 ? (
          <li className="p-2 text-muted-foreground">{emptyText}</li>
        ) : (
          list.map((i) => (
            <li key={i.fullName} role="option" aria-selected={selected === i.name}>
              <button
                type="button"
                onClick={() => onPick(i.name)}
                title={i.comment ?? i.fullName}
                className={cn(
                  "flex w-full items-center gap-1 rounded px-2 py-1.5 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                  selected === i.name ? "bg-secondary font-medium" : "hover:bg-muted",
                )}
              >
                <span className="truncate">{i.name}</span>
                <ChevronRight className="ml-auto h-3 w-3 shrink-0 text-muted-foreground" aria-hidden />
              </button>
            </li>
          ))
        )}
      </ul>
    </div>
  );
}

function CatalogBrowser({
  selected,
  full,
  onToggle,
  onInspect,
  warehouseId: _w,
}: {
  selected: string[];
  full: boolean;
  onToggle: (fullName: string) => void;
  onInspect: (fullName: string) => void;
  warehouseId: string | null;
}) {
  const catalogs = useCatalogs();
  const [catalog, setCatalog] = useState<string | null>(null);
  const [schema, setSchema] = useState<string | null>(null);
  const schemas = useSchemas(catalog);
  const tables = useTables(catalog, schema);
  const [q, setQ] = useState("");
  const tableList = (tables.data ?? []).filter((t) => t.name.toLowerCase().includes(q.trim().toLowerCase()));

  return (
    <div className="rounded-md border" aria-label="Catálogo de dados">
      <div className="grid grid-cols-1 sm:grid-cols-3">
        <Column
          title="Catálogo"
          items={catalogs.data}
          loading={catalogs.isLoading}
          error={catalogs.error}
          selected={catalog}
          onPick={(c) => {
            setCatalog(c);
            setSchema(null);
          }}
          emptyText="Nenhum catálogo visível para você."
        />
        <Column
          title="Schema"
          items={schemas.data}
          loading={schemas.isLoading && !!catalog}
          error={schemas.error}
          selected={schema}
          onPick={setSchema}
          emptyText={catalog ? "Nenhum schema visível." : "Escolha um catálogo."}
        />
        <div className="flex min-h-0 flex-col">
          <div className="border-b p-2">
            <p className="mb-1 text-xs font-semibold">Tabela</p>
            <div className="relative">
              <Search className="pointer-events-none absolute left-2 top-2 h-3 w-3 text-muted-foreground" aria-hidden />
              <Input aria-label="Buscar tabela" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Buscar…" className="h-7 pl-6 text-xs" />
            </div>
          </div>
          <ul className="max-h-64 min-h-0 overflow-auto p-1 text-xs" aria-label="Tabelas">
            {!schema ? (
              <li className="p-2 text-muted-foreground">Escolha um schema.</li>
            ) : tables.isLoading ? (
              <li className="p-2">
                <Spinner />
              </li>
            ) : tables.error ? (
              <li className="p-2 text-destructive">{dataError(tables.error).title}</li>
            ) : tableList.length === 0 ? (
              <li className="p-2 text-muted-foreground">Nenhuma tabela.</li>
            ) : (
              tableList.map((t) => {
                const checked = selected.includes(t.fullName);
                return (
                  <li key={t.fullName} className="flex items-center gap-1 rounded px-1 hover:bg-muted">
                    <label className="flex min-w-0 flex-1 cursor-pointer items-center gap-2 py-1.5" title={t.comment ?? t.fullName}>
                      <input
                        type="checkbox"
                        checked={checked}
                        disabled={!checked && full}
                        onChange={() => onToggle(t.fullName)}
                        className="h-3.5 w-3.5 accent-[hsl(var(--primary))]"
                      />
                      <span className="truncate">{t.name}</span>
                      {t.tableType === "VIEW" || t.tableType === "METRIC_VIEW" ? (
                        <span className="text-[10px] text-muted-foreground">{t.tableType === "VIEW" ? "visão" : "métricas"}</span>
                      ) : null}
                    </label>
                    <Button size="sm" variant="ghost" className="h-6 px-1.5" onClick={() => onInspect(t.fullName)} aria-label={`Ver detalhes de ${t.name}`}>
                      <Eye className="h-3.5 w-3.5" />
                    </Button>
                  </li>
                );
              })
            )}
          </ul>
        </div>
      </div>
      {full ? <p className="border-t px-3 py-2 text-xs text-muted-foreground">Limite de {MAX_TABLES} tabelas por app atingido.</p> : null}
    </div>
  );
}

function TableInspector({ fullName, warehouseId, onClose }: { fullName: string; warehouseId: string | null; onClose: () => void }) {
  const [withSample, setWithSample] = useState(false);
  const detail = useTableDetail(fullName);
  const sample = useTableDetail(withSample ? fullName : null, { sample: true, warehouseId });
  useEffect(() => setWithSample(false), [fullName]);
  const s = sample.data?.sample;
  return (
    <div className="rounded-md border bg-muted/20 p-3" aria-label={`Detalhes de ${fullName}`}>
      <div className="flex items-center gap-2">
        <Table2 className="h-4 w-4 text-muted-foreground" aria-hidden />
        <p className="truncate font-mono text-xs font-semibold">{fullName}</p>
        <Button size="sm" variant="ghost" className="ml-auto h-7" onClick={onClose}>
          Fechar
        </Button>
      </div>
      {detail.isLoading ? (
        <Skeleton className="mt-2 h-20" />
      ) : detail.error ? (
        <Alert variant="error" title={dataError(detail.error).title} className="mt-2">
          {dataError(detail.error).detail}
        </Alert>
      ) : detail.data ? (
        <>
          {detail.data.comment ? <p className="mt-1 text-xs text-muted-foreground">{detail.data.comment}</p> : null}
          <div className="mt-2 flex flex-wrap gap-1">
            {detail.data.columns.map((c) => (
              <span key={c.name} className="rounded border bg-card px-1.5 py-0.5 text-[11px]" title={c.comment ?? undefined}>
                <span className="font-medium">{c.name}</span> <span className="text-muted-foreground">{c.type}</span>
              </span>
            ))}
          </div>
          <div className="mt-3">
            {!withSample ? (
              <Button size="sm" variant="outline" onClick={() => setWithSample(true)}>
                <Eye /> Ver amostra (até 10 linhas)
              </Button>
            ) : sample.isLoading ? (
              <p className="flex items-center gap-2 text-xs text-muted-foreground">
                <Spinner /> Consultando a amostra…
              </p>
            ) : sample.error ? (
              <Alert variant="error" title={dataError(sample.error).title}>
                {dataError(sample.error).detail}
              </Alert>
            ) : s?.columns?.length ? (
              <div className="max-h-64 overflow-auto rounded border bg-card">
                <table className="w-full text-[11px]">
                  <thead className="sticky top-0 bg-muted">
                    <tr>
                      {s.columns.map((c) => (
                        <th key={c} className="whitespace-nowrap px-2 py-1 text-left font-semibold">
                          {c}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {(s.rows ?? []).map((r, i) => (
                      <tr key={i} className="border-t">
                        {r.map((v, j) => (
                          <td key={j} className="whitespace-nowrap px-2 py-1">
                            {v === null || v === undefined ? <span className="text-muted-foreground">—</span> : String(v)}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="text-xs text-muted-foreground">A tabela está vazia ou a amostra não está disponível.</p>
            )}
          </div>
        </>
      ) : null}
    </div>
  );
}
