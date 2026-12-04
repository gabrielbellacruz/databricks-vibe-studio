import { forwardRef, useImperativeHandle, useMemo, useRef, useState } from "react";
import { Database, Eye, FileCode2, Send } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { isDeploying, usePreview, useRefreshPreview, useVersions } from "@/api/build";
import type { ActionId, Journey } from "@/api/types";
import type { JourneyCommand } from "@/api/hooks";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Alert, Spinner } from "@/components/ui/misc";
import { errorMessage } from "@/api/errors";
import { TabPanel, Tabs } from "@/components/ui/tabs";
import { PublishDialog } from "@/features/journey/NowPanel";
import { Chat, type ChatHandle } from "./Chat";
import { DataPanel } from "./DataPanel";
import { FilesPanel } from "./FilesPanel";
import { PreviewPanel } from "./PreviewPanel";

export type WorkspaceTab = "preview" | "files" | "data";

export interface BuildWorkspaceHandle {
  /** Executa uma ação de construção vinda do painel "Agora". */
  run: (id: ActionId) => void;
}

interface Props {
  projectId: string;
  journey: Journey;
  activeTurnId: string | null | undefined;
  onCommand: (cmd: JourneyCommand) => void;
  publishPending?: boolean;
  /** Erro da última tentativa de publicar (também exibido aqui, perto do botão). */
  publishError?: unknown;
}

/** Espaço de construção (etapa 2): conversa à esquerda; prévia, arquivos e dados à direita. */
export const BuildWorkspace = forwardRef<BuildWorkspaceHandle, Props>(function BuildWorkspace(
  { projectId, journey, activeTurnId, onCommand, publishPending, publishError },
  ref,
) {
  const qc = useQueryClient();
  const [tab, setTab] = useState<WorkspaceTab>("preview");
  const [filesView, setFilesView] = useState<"files" | "history">("files");
  const [focusVersionId, setFocusVersionId] = useState<string | null>(null);
  const [focusPath, setFocusPath] = useState<string | null>(null);
  const [publishOpen, setPublishOpen] = useState(false);
  const chatRef = useRef<ChatHandle>(null);
  const rootRef = useRef<HTMLDivElement>(null);
  const versions = useVersions(projectId);
  const preview = usePreview(projectId);
  const refresh = useRefreshPreview(projectId);

  const action = (id: ActionId) => journey.actions.find((a) => a.id === id);
  const publish = action("publish");
  const versionNumbers = useMemo(
    () => Object.fromEntries((versions.data ?? []).map((v) => [v.id, v.number])),
    [versions.data],
  );

  function scrollIntoView() {
    rootRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  useImperativeHandle(
    ref,
    () => ({
      run: (id) => {
        scrollIntoView();
        if (id === "send_message") setTimeout(() => chatRef.current?.focus(), 250);
        else if (id === "select_data") setTab("data");
        else if (id === "restore_version") {
          setTab("files");
          setFilesView("history");
        } else if (id === "refresh_preview") {
          setTab("preview");
          if (action("refresh_preview")?.enabled && !isDeploying(preview.data)) refresh.mutate();
        }
      },
    }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [journey.actions, preview.data],
  );

  const previewBusy = isDeploying(preview.data);

  return (
    <Card ref={rootRef} id="construir" className="scroll-mt-20 overflow-hidden" aria-label="Espaço de construção" role="region">
      <div className="flex flex-wrap items-center gap-3 border-b px-4 py-3">
        <div className="min-w-0">
          <h2 className="font-semibold">Espaço de construção</h2>
          <p className="text-xs text-muted-foreground">Converse com o assistente, acompanhe a prévia, veja os arquivos e escolha os dados.</p>
        </div>
        {publish ? (
          <Button
            className="ml-auto"
            size="sm"
            variant="outline"
            disabled={!publish.enabled || publishPending}
            title={publish.disabledReason}
            onClick={() => setPublishOpen(true)}
            data-action="publish-workspace"
          >
            {publishPending ? <Spinner /> : <Send />} {publish.label}
          </Button>
        ) : null}
      </div>
      {publishError ? (
        <Alert variant="error" title={`Não foi possível enviar para revisão: ${errorMessage(publishError).title}`} className="m-3 mb-0">
          {errorMessage(publishError).detail}
          {errorMessage(publishError).paths ? (
            <ul className="mt-1 list-disc pl-5 font-mono text-xs">
              {errorMessage(publishError).paths!.map((p) => (
                <li key={p}>{p}</li>
              ))}
            </ul>
          ) : null}
        </Alert>
      ) : null}
      <div className="grid min-h-0 lg:h-[720px] lg:grid-cols-[minmax(340px,2fr)_3fr]">
        <div className="flex min-h-[520px] flex-col border-b lg:min-h-0 lg:border-b-0 lg:border-r">
          <Chat
            ref={chatRef}
            projectId={projectId}
            activeTurnId={activeTurnId}
            sendAction={action("send_message")}
            versionNumbers={versionNumbers}
            onOpenVersion={(vid) => {
              setFocusVersionId(vid);
              setTab("files");
              setFilesView("history");
            }}
            onOpenFile={(p) => {
              setFocusPath(p);
              setTab("files");
              setFilesView("files");
            }}
          />
        </div>
        <div className="flex min-h-0 flex-col">
          <Tabs<WorkspaceTab>
            idPrefix="ws"
            label="Visualizações do app"
            value={tab}
            onChange={(t) => {
              setTab(t);
              if (t === "files") qc.invalidateQueries({ queryKey: ["project", projectId, "files", "draft"] });
            }}
            className="px-3 pt-1"
            items={[
              {
                id: "preview",
                label: (
                  <>
                    <Eye className="h-4 w-4" aria-hidden /> Prévia
                  </>
                ),
                badge: previewBusy ? <Spinner className="h-3 w-3 text-primary" /> : undefined,
              },
              {
                id: "files",
                label: (
                  <>
                    <FileCode2 className="h-4 w-4" aria-hidden /> Arquivos
                  </>
                ),
              },
              {
                id: "data",
                label: (
                  <>
                    <Database className="h-4 w-4" aria-hidden /> Dados
                  </>
                ),
              },
            ]}
          />
          <div className="min-h-0 flex-1 overflow-auto p-3">
            <TabPanel idPrefix="ws" id="preview" active={tab === "preview"} className="h-full">
              <PreviewPanel projectId={projectId} refreshAction={action("refresh_preview")} />
            </TabPanel>
            <TabPanel idPrefix="ws" id="files" active={tab === "files"} className="h-full">
              <FilesPanel
                projectId={projectId}
                restoreAction={action("restore_version")}
                focusVersionId={focusVersionId}
                focusPath={focusPath}
                view={filesView}
                onViewChange={setFilesView}
              />
            </TabPanel>
            <TabPanel idPrefix="ws" id="data" active={tab === "data"}>
              <DataPanel projectId={projectId} selectAction={action("select_data")} />
            </TabPanel>
          </div>
        </div>
      </div>
      <PublishDialog
        open={publishOpen}
        onOpenChange={setPublishOpen}
        onConfirm={(summary) => {
          setPublishOpen(false);
          onCommand({ kind: "publish", summary });
        }}
      />
    </Card>
  );
});
