import { useEffect, useMemo, useState } from "react";
import { ChevronDown, ChevronRight, File, FileCode2, Folder, FolderOpen, History, Lock, RotateCcw, Search } from "lucide-react";
import {
  useFileContent,
  useFiles,
  useRestoreVersion,
  useVersionDiff,
  useVersions,
  type AppVersion,
  type FileEntry,
} from "@/api/build";
import { errorMessage } from "@/api/errors";
import type { JourneyAction } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input, Select } from "@/components/ui/input";
import { Alert, EmptyState, Skeleton, Spinner } from "@/components/ui/misc";
import { cn, formatDateTime, timeAgo } from "@/lib/utils";
import { buildTree, defaultExpanded, filterEntries, formatBytes, type TreeDir } from "./fileTree";

const SOURCE_LABEL: Record<AppVersion["source"], string> = {
  template: "Modelo inicial",
  agent: "Assistente",
  restore: "Versão restaurada",
  github_sync: "Ajuste feito pela tecnologia",
  platform: "Vibe Studio",
};

interface Props {
  projectId: string;
  restoreAction?: JourneyAction;
  /** Versão a abrir (vinda do chat: "ver mudanças"). */
  focusVersionId?: string | null;
  /** Arquivo a abrir (vindo do chat). */
  focusPath?: string | null;
  view: "files" | "history";
  onViewChange: (v: "files" | "history") => void;
}

export function FilesPanel({ projectId, restoreAction, focusVersionId, focusPath, view, onViewChange }: Props) {
  const versions = useVersions(projectId);
  const [versionId, setVersionId] = useState<string>("draft");

  useEffect(() => {
    if (focusVersionId) setVersionId(isDraftId(versions.data, focusVersionId) ? "draft" : focusVersionId);
  }, [focusVersionId, versions.data]);

  return (
    <div className="flex h-full min-h-0 flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2">
        <div className="inline-flex rounded-md border p-0.5" role="group" aria-label="Modo de visualização">
          <Button size="sm" variant={view === "files" ? "secondary" : "ghost"} className="h-7" aria-pressed={view === "files"} onClick={() => onViewChange("files")}>
            <FileCode2 /> Arquivos
          </Button>
          <Button size="sm" variant={view === "history" ? "secondary" : "ghost"} className="h-7" aria-pressed={view === "history"} onClick={() => onViewChange("history")}>
            <History /> Histórico de versões
          </Button>
        </div>
        {view === "files" ? (
          <div className="ml-auto flex items-center gap-2">
            <label htmlFor="files-version" className="text-xs text-muted-foreground">
              Versão
            </label>
            <Select id="files-version" className="h-8 w-56 text-xs" value={versionId} onChange={(e) => setVersionId(e.target.value)}>
              <option value="draft">Atual (rascunho)</option>
              {(versions.data ?? [])
                .filter((v) => !v.isDraft)
                .map((v) => (
                  <option key={v.id} value={v.id}>
                    Versão {v.number} · {SOURCE_LABEL[v.source]}
                  </option>
                ))}
            </Select>
          </div>
        ) : null}
      </div>
      {view === "files" ? (
        <FileBrowser projectId={projectId} versionId={versionId} focusPath={focusPath} />
      ) : (
        <VersionHistory
          projectId={projectId}
          versions={versions.data}
          loading={versions.isLoading}
          error={versions.error}
          restoreAction={restoreAction}
          focusVersionId={focusVersionId}
          onOpenFiles={(id) => {
            setVersionId(isDraftId(versions.data, id) ? "draft" : id);
            onViewChange("files");
          }}
        />
      )}
    </div>
  );
}

function isDraftId(versions: AppVersion[] | undefined, id: string) {
  return !!versions?.find((v) => v.id === id)?.isDraft;
}

function FileBrowser({ projectId, versionId, focusPath }: { projectId: string; versionId: string; focusPath?: string | null }) {
  const files = useFiles(projectId, versionId);
  const [query, setQuery] = useState("");
  const [onlyChanged, setOnlyChanged] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const entries = files.data?.items ?? [];
  const filtered = useMemo(() => filterEntries(entries, query, onlyChanged), [entries, query, onlyChanged]);
  const tree = useMemo(() => buildTree(filtered), [filtered]);
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const searching = !!query.trim() || onlyChanged;

  // Abre por padrão as pastas com mudanças (ou as principais) quando a lista chega.
  useEffect(() => {
    if (entries.length) setExpanded(defaultExpanded(buildTree(entries)));
  }, [files.data?.versionId]); // eslint-disable-line react-hooks/exhaustive-deps

  // Arquivo pedido pelo chat ou o primeiro arquivo alterado.
  useEffect(() => {
    if (!entries.length) return;
    const target = focusPath && entries.some((e) => e.path === focusPath) ? focusPath : null;
    if (target) {
      setSelected(target);
      setExpanded((s) => new Set([...s, ...ancestors(target)]));
    } else if (!selected || !entries.some((e) => e.path === selected)) {
      const first = entries.find((e) => e.changedInVersion) ?? entries.find((e) => e.path.startsWith("client/src/")) ?? entries[0];
      setSelected(first.path);
      setExpanded((s) => new Set([...s, ...ancestors(first.path)]));
    }
  }, [focusPath, files.data?.versionId, entries.length]); // eslint-disable-line react-hooks/exhaustive-deps

  const changedCount = entries.filter((e) => e.changedInVersion).length;

  if (files.isLoading) return <Skeleton className="h-[420px]" />;
  if (files.error) return <Alert variant="error" title="Não conseguimos listar os arquivos">{errorMessage(files.error).detail}</Alert>;
  if (!entries.length) return <EmptyState icon={<Folder className="h-8 w-8" />} title="Ainda não há arquivos" description="Os arquivos aparecem quando o projeto termina de ser preparado." />;

  const selEntry = entries.find((e) => e.path === selected) ?? null;

  return (
    <div className="grid min-h-[420px] flex-1 grid-cols-1 gap-2 md:grid-cols-[minmax(220px,2fr)_5fr]">
      <div className="flex min-h-0 flex-col rounded-md border">
        <div className="space-y-2 border-b p-2">
          <div className="relative">
            <Search className="pointer-events-none absolute left-2 top-2.5 h-3.5 w-3.5 text-muted-foreground" aria-hidden />
            <Input
              aria-label="Buscar arquivo"
              placeholder="Buscar arquivo…"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              className="h-8 pl-7 text-xs"
            />
          </div>
          <label className="flex items-center gap-2 text-xs">
            <input type="checkbox" checked={onlyChanged} onChange={(e) => setOnlyChanged(e.target.checked)} className="h-3.5 w-3.5 accent-[hsl(var(--primary))]" />
            Só o que mudou nesta versão ({changedCount})
          </label>
        </div>
        <div className="max-h-[520px] min-h-0 flex-1 overflow-auto p-1" role="tree" aria-label="Arquivos do app">
          {tree.children.length === 0 ? (
            <p className="p-3 text-xs text-muted-foreground">Nenhum arquivo encontrado.</p>
          ) : (
            <TreeLevel
              dir={tree}
              depth={0}
              expanded={expanded}
              forceOpen={searching}
              selected={selected}
              onToggle={(p) =>
                setExpanded((s) => {
                  const n = new Set(s);
                  if (n.has(p)) n.delete(p);
                  else n.add(p);
                  return n;
                })
              }
              onSelect={setSelected}
            />
          )}
        </div>
      </div>
      <FileViewer projectId={projectId} versionId={versionId} entry={selEntry} />
    </div>
  );
}

function ancestors(path: string): string[] {
  const parts = path.split("/");
  return parts.slice(0, -1).map((_, i) => parts.slice(0, i + 1).join("/"));
}

function TreeLevel({
  dir,
  depth,
  expanded,
  forceOpen,
  selected,
  onToggle,
  onSelect,
}: {
  dir: TreeDir;
  depth: number;
  expanded: Set<string>;
  forceOpen: boolean;
  selected: string | null;
  onToggle: (p: string) => void;
  onSelect: (p: string) => void;
}) {
  return (
    <ul role={depth === 0 ? "none" : "group"} className="text-xs">
      {dir.children.map((n) => {
        const pad = { paddingLeft: `${depth * 12 + 4}px` };
        if (n.kind === "dir") {
          const open = forceOpen || expanded.has(n.path);
          return (
            <li key={n.path} role="treeitem" aria-expanded={open} aria-selected={false}>
              <button
                type="button"
                onClick={() => onToggle(n.path)}
                className="flex w-full items-center gap-1 rounded px-1 py-1 text-left hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                style={pad}
              >
                {open ? <ChevronDown className="h-3 w-3 shrink-0" aria-hidden /> : <ChevronRight className="h-3 w-3 shrink-0" aria-hidden />}
                {open ? <FolderOpen className="h-3.5 w-3.5 shrink-0 text-muted-foreground" aria-hidden /> : <Folder className="h-3.5 w-3.5 shrink-0 text-muted-foreground" aria-hidden />}
                <span className="truncate">{n.name}</span>
                {n.changed ? <span className="ml-auto rounded-full bg-accent px-1.5 text-[10px] font-medium text-accent-foreground">{n.changed}</span> : null}
              </button>
              {open ? (
                <TreeLevel dir={n} depth={depth + 1} expanded={expanded} forceOpen={forceOpen} selected={selected} onToggle={onToggle} onSelect={onSelect} />
              ) : null}
            </li>
          );
        }
        const isSel = n.path === selected;
        const change = n.entry.changedInVersion;
        return (
          <li key={n.path} role="treeitem" aria-selected={isSel}>
            <button
              type="button"
              onClick={() => onSelect(n.path)}
              className={cn(
                "flex w-full items-center gap-1 rounded px-1 py-1 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                isSel ? "bg-secondary font-medium" : "hover:bg-muted",
              )}
              style={{ paddingLeft: `${depth * 12 + 20}px` }}
              title={n.path}
            >
              <File className="h-3.5 w-3.5 shrink-0 text-muted-foreground" aria-hidden />
              <span className="truncate">{n.name}</span>
              <span className="ml-auto flex items-center gap-1">
                {n.entry.protected ? <Lock className="h-3 w-3 text-muted-foreground" aria-label="protegido" /> : null}
                {change ? (
                  <span
                    className={cn("rounded px-1 text-[10px] font-semibold", change === "added" ? "bg-success/15 text-success" : "bg-warning/15 text-[hsl(38_92%_32%)]")}
                    title={change === "added" ? "Criado nesta versão" : "Alterado nesta versão"}
                  >
                    {change === "added" ? "novo" : "alterado"}
                  </span>
                ) : null}
              </span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}

function FileViewer({ projectId, versionId, entry }: { projectId: string; versionId: string; entry: FileEntry | null }) {
  const content = useFileContent(projectId, versionId, entry?.path ?? null);
  if (!entry) return <div className="rounded-md border p-4 text-sm text-muted-foreground">Escolha um arquivo para ver o conteúdo.</div>;
  const c = content.data;
  const lines = c && c.encoding === "utf-8" ? c.content.split("\n") : [];
  return (
    <div className="flex min-h-0 min-w-0 flex-col rounded-md border">
      <div className="flex flex-wrap items-center gap-2 border-b px-3 py-2 text-xs">
        <span className="truncate font-mono font-medium" title={entry.path}>
          {entry.path}
        </span>
        {entry.language ? <Badge variant="outline">{entry.language}</Badge> : null}
        <span className="text-muted-foreground">{formatBytes(entry.size)}</span>
        {entry.protected ? (
          <Badge variant="secondary" title="Arquivo de infraestrutura e segurança: só a equipe de tecnologia altera, por revisão.">
            <Lock className="h-3 w-3" aria-hidden /> Controlado pela tecnologia
          </Badge>
        ) : null}
      </div>
      {content.isLoading ? (
        <Skeleton className="m-3 h-40" />
      ) : content.error ? (
        <Alert variant="error" title="Não conseguimos abrir o arquivo" className="m-3">
          {errorMessage(content.error).detail}
        </Alert>
      ) : c && c.encoding !== "utf-8" ? (
        <p className="p-4 text-sm text-muted-foreground">Arquivo binário ({formatBytes(c.size)}) — não é possível exibir aqui.</p>
      ) : (
        <div className="max-h-[520px] min-h-0 flex-1 overflow-auto bg-[hsl(30_20%_99%)]">
          <pre className="text-xs leading-5" aria-label={`Conteúdo de ${entry.path}`}>
            <code className="grid grid-cols-[auto_1fr]">
              {lines.map((l, i) => (
                <span key={i} className="contents">
                  <span className="select-none border-r px-2 text-right text-muted-foreground/70" aria-hidden>
                    {i + 1}
                  </span>
                  <span className="whitespace-pre px-3">{l || " "}</span>
                </span>
              ))}
            </code>
          </pre>
        </div>
      )}
    </div>
  );
}

function VersionHistory({
  projectId,
  versions,
  loading,
  error,
  restoreAction,
  focusVersionId,
  onOpenFiles,
}: {
  projectId: string;
  versions?: AppVersion[];
  loading: boolean;
  error: unknown;
  restoreAction?: JourneyAction;
  focusVersionId?: string | null;
  onOpenFiles: (id: string) => void;
}) {
  const [openId, setOpenId] = useState<string | null>(focusVersionId ?? null);
  const [confirm, setConfirm] = useState<AppVersion | null>(null);
  const restore = useRestoreVersion(projectId);
  useEffect(() => {
    if (focusVersionId) setOpenId(focusVersionId);
  }, [focusVersionId]);

  if (loading) return <Skeleton className="h-60" />;
  if (error) return <Alert variant="error" title="Não conseguimos carregar o histórico">{errorMessage(error).detail}</Alert>;
  if (!versions?.length) return <EmptyState icon={<History className="h-8 w-8" />} title="Ainda não há versões" />;

  return (
    <div className="max-h-[600px] space-y-2 overflow-auto">
      {restore.error ? <Alert variant="error" title={errorMessage(restore.error).title}>{errorMessage(restore.error).detail}</Alert> : null}
      {restore.isSuccess ? (
        <Alert title={`Pronto! Criamos a versão ${restore.data.number} com o conteúdo restaurado`}>A prévia será atualizada em instantes.</Alert>
      ) : null}
      <ol className="space-y-2">
        {versions.map((v) => {
          const open = openId === v.id;
          return (
            <li key={v.id} className={cn("rounded-md border", v.isDraft && "border-primary/40")}>
              <div className="flex flex-wrap items-start gap-2 p-3">
                <div className="min-w-0 flex-1">
                  <p className="flex flex-wrap items-center gap-2 text-sm font-medium">
                    Versão {v.number}
                    {v.isDraft ? <Badge variant="accent">Atual</Badge> : null}
                    <span className="text-xs font-normal text-muted-foreground">{SOURCE_LABEL[v.source]}</span>
                  </p>
                  {v.summary ? <p className="mt-0.5 text-sm text-muted-foreground">{v.summary}</p> : null}
                  <p className="mt-1 text-xs text-muted-foreground" title={formatDateTime(v.createdAt)}>
                    {timeAgo(v.createdAt)}
                    {v.stats ? ` · ${statsText(v.stats)}` : ""}
                  </p>
                </div>
                <div className="flex flex-wrap gap-1">
                  <Button size="sm" variant="ghost" onClick={() => setOpenId(open ? null : v.id)} aria-expanded={open}>
                    {open ? "Ocultar mudanças" : "Ver mudanças"}
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => onOpenFiles(v.id)}>
                    Ver arquivos
                  </Button>
                  {restoreAction && !v.isDraft ? (
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={!restoreAction.enabled || restore.isPending}
                      title={restoreAction.disabledReason}
                      onClick={() => setConfirm(v)}
                    >
                      <RotateCcw /> Voltar para esta versão
                    </Button>
                  ) : null}
                </div>
              </div>
              {open ? <VersionChanges projectId={projectId} versionId={v.id} /> : null}
            </li>
          );
        })}
      </ol>
      <Dialog open={!!confirm} onOpenChange={(o) => !o && setConfirm(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Voltar para a versão {confirm?.number}?</DialogTitle>
            <DialogDescription>
              Criamos uma nova versão com o conteúdo da versão {confirm?.number}. Nada é apagado: as versões mais recentes continuam no
              histórico e você pode voltar para elas depois.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setConfirm(null)}>
              Cancelar
            </Button>
            <Button
              onClick={() => {
                if (confirm) restore.mutate(confirm.id);
                setConfirm(null);
              }}
            >
              {restore.isPending ? <Spinner /> : <RotateCcw />} Voltar para esta versão
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

function statsText(s: NonNullable<AppVersion["stats"]>) {
  const parts = [];
  if (s.filesAdded) parts.push(`${s.filesAdded} criado${s.filesAdded > 1 ? "s" : ""}`);
  if (s.filesModified) parts.push(`${s.filesModified} alterado${s.filesModified > 1 ? "s" : ""}`);
  if (s.filesDeleted) parts.push(`${s.filesDeleted} removido${s.filesDeleted > 1 ? "s" : ""}`);
  return parts.length ? parts.join(", ") : "sem mudanças em arquivos";
}

function VersionChanges({ projectId, versionId }: { projectId: string; versionId: string }) {
  const diff = useVersionDiff(projectId, versionId);
  const [openPath, setOpenPath] = useState<string | null>(null);
  if (diff.isLoading) return <Skeleton className="mx-3 mb-3 h-16" />;
  if (diff.error) return <Alert variant="error" title="Não conseguimos carregar as mudanças" className="mx-3 mb-3" />;
  const files = diff.data?.files ?? [];
  if (!files.length) return <p className="px-3 pb-3 text-xs text-muted-foreground">Nenhum arquivo mudou nesta versão.</p>;
  return (
    <ul className="space-y-1 border-t px-3 py-2">
      {files.map((f) => (
        <li key={f.path} className="text-xs">
          <button
            type="button"
            className="flex w-full items-center gap-2 rounded px-1 py-1 text-left hover:bg-muted"
            onClick={() => setOpenPath(openPath === f.path ? null : f.path)}
            aria-expanded={openPath === f.path}
          >
            <span
              className={cn(
                "w-16 shrink-0 rounded px-1 text-center text-[10px] font-semibold",
                f.change === "added" ? "bg-success/15 text-success" : f.change === "deleted" ? "bg-destructive/10 text-destructive" : "bg-warning/15 text-[hsl(38_92%_32%)]",
              )}
            >
              {f.change === "added" ? "novo" : f.change === "deleted" ? "removido" : "alterado"}
            </span>
            <span className="truncate font-mono">{f.path}</span>
          </button>
          {openPath === f.path ? (
            f.patch ? <DiffView patch={f.patch} /> : <p className="px-1 py-1 text-muted-foreground">Sem detalhes (arquivo binário).</p>
          ) : null}
        </li>
      ))}
    </ul>
  );
}

export function DiffView({ patch }: { patch: string }) {
  return (
    <pre className="mt-1 max-h-80 overflow-auto rounded border bg-[hsl(30_20%_99%)] text-[11px] leading-5" aria-label="Diferenças">
      {patch.split("\n").map((l, i) => (
        <div
          key={i}
          className={cn(
            "whitespace-pre px-2",
            l.startsWith("+") && !l.startsWith("+++") && "bg-success/10 text-[hsl(152_60%_24%)]",
            l.startsWith("-") && !l.startsWith("---") && "bg-destructive/10 text-[hsl(0_72%_36%)]",
            l.startsWith("@@") && "text-muted-foreground",
          )}
        >
          {l || " "}
        </div>
      ))}
    </pre>
  );
}
