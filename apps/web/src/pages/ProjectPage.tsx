import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { useParams } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { Rocket } from "lucide-react";
import { journeyPollInterval, useActivity, useArea, useJourney, useJourneyCommand, useOperation, useProject } from "@/api/hooks";
import { errorMessage } from "@/api/errors";
import { isMock } from "@/api/client";
import type { ActionId } from "@/api/types";
import { Breadcrumbs } from "@/components/Breadcrumbs";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { Alert, Skeleton } from "@/components/ui/misc";
import { JourneyStepper } from "@/features/journey/JourneyStepper";
import { NowPanel } from "@/features/journey/NowPanel";
import { ActivityTimeline, EnvironmentLinks, NextSteps } from "@/features/journey/JourneySide";
import type { BuildWorkspaceHandle } from "@/features/build/BuildWorkspace";
import { useEnvironments } from "@/api/build";
import { useApprovals, usePullRequests, useReleases } from "@/api/publishing";
import { ReleaseProgress } from "@/features/journey/ReleaseProgress";
import { featurePr, stageDetails } from "@/features/journey/releaseStatus";

// Espaço de construção (chat, prévia, arquivos, dados) carregado sob demanda: reduz o bundle inicial.
const BuildWorkspace = lazy(() => import("@/features/build/BuildWorkspace").then((m) => ({ default: m.BuildWorkspace })));
const DemoSimulator = isMock ? lazy(() => import("@/features/journey/DemoSimulator").then((m) => ({ default: m.DemoSimulator }))) : null;

export function ProjectPage() {
  const { projectId = "" } = useParams();
  const qc = useQueryClient();
  const journey = useJourney(projectId);
  const interval = journeyPollInterval(journey.data);
  const project = useProject(projectId, interval);
  const activity = useActivity(projectId, interval);
  const area = useArea(project.data?.areaId ?? "");
  // Guarda o id da operação mesmo depois que o projeto deixa de apontá-la (activeOperationId=null),
  // para ver o desfecho (concluída/falhou) e atualizar a tela.
  const [opId, setOpId] = useState<string | null>(null);
  const activeOpId = project.data?.activeOperationId ?? null;
  useEffect(() => {
    if (activeOpId) setOpId(activeOpId);
  }, [activeOpId]);
  const operation = useOperation(opId);
  const command = useJourneyCommand(projectId);
  const environments = useEnvironments(projectId, interval);
  const releases = useReleases(projectId, interval);
  const pullRequests = usePullRequests(projectId, interval);
  const approvals = useApprovals(projectId, interval);
  const workspace = useRef<BuildWorkspaceHandle>(null);

  // Mudou o momento da jornada → recarrega projeto e linha do tempo.
  const state = journey.data?.state;
  useEffect(() => {
    if (state) qc.invalidateQueries({ queryKey: ["project", projectId, "activity"] });
  }, [state, projectId, qc]);

  // Ao terminar uma operação (criar repositório, publicar, promover), atualiza projeto e jornada.
  const lastOpStatus = useRef<string | undefined>();
  useEffect(() => {
    const s = operation.data?.status;
    if (s && s !== lastOpStatus.current && (s === "succeeded" || s === "failed")) {
      qc.invalidateQueries({ queryKey: ["project", projectId] });
    }
    lastOpStatus.current = s;
  }, [operation.data?.status, projectId, qc]);

  const pendingAction: ActionId | null = command.isPending
    ? command.variables?.kind === "approval"
      ? command.variables.body.decision === "rejected"
        ? "reject"
        : "approve"
      : (command.variables?.kind ?? null)
    : null;

  if (journey.error || project.error) {
    return <Alert variant="error" title={errorMessage(journey.error ?? project.error).title}>{errorMessage(journey.error ?? project.error).detail}</Alert>;
  }
  if (!journey.data || !project.data) {
    return (
      <div className="flex flex-col gap-4">
        <Skeleton className="h-8 w-64" />
        <Skeleton className="h-28" />
        <Skeleton className="h-48" />
      </div>
    );
  }

  const j = journey.data;
  const p = project.data;
  // O espaço de construção aparece quando já existe uma versão (etapa 2 em diante). Fora da construção
  // ele fica em modo leitura: as ações vêm desabilitadas/ausentes de journey.actions.
  const showWorkspace = !!p.draftVersionId && j.state !== "creating_repo" && j.state !== "setup_failed";
  const publishing = {
    releases: releases.data,
    pullRequests: pullRequests.data,
    approvals: approvals.data,
    environments: environments.data,
  };
  const details = stageDetails(j, publishing);
  const reviewComment = featurePr(publishing, j.releaseNumber)?.lastReviewComment ?? null;
  const isAreaAdmin = !!area.data?.myRoles?.includes("admin");
  const runCommand = (cmd: Parameters<typeof command.mutate>[0]) => command.mutate(cmd, { onSuccess: (op) => op && setOpId(op.id) });

  return (
    <div className="flex flex-col gap-5">
      <div>
        <Breadcrumbs
          items={[{ label: "Início", to: "/" }, { label: area.data?.name ?? "Área", to: `/areas/${p.areaId}` }, { label: p.name }]}
        />
        <div className="flex flex-wrap items-center gap-2">
          <h1 className="text-2xl font-semibold">{p.name}</h1>
          {j.liveVersionNumber ? (
            <Badge variant="success">
              <Rocket className="h-3 w-3" aria-hidden /> Versão {j.liveVersionNumber} no ar
            </Badge>
          ) : null}
        </div>
        {p.description ? <p className="mt-1 max-w-3xl text-muted-foreground">{p.description}</p> : null}
      </div>

      <Card className="px-2 py-5 sm:px-4">
        <JourneyStepper journey={j} details={details} />
      </Card>

      <div className="grid gap-5 lg:grid-cols-3">
        <div className="flex flex-col gap-5 lg:col-span-2">
          <NowPanel
            journey={j}
            operation={operation.data}
            pendingAction={pendingAction}
            error={command.error}
            onCommand={runCommand}
            onWorkspaceAction={(id) => workspace.current?.run(id)}
            isAreaAdmin={isAreaAdmin}
            reviewComment={reviewComment}
          />
          {DemoSimulator ? (
            <Suspense fallback={null}>
              <DemoSimulator projectId={p.id} state={j.state} />
            </Suspense>
          ) : null}
        </div>
        <aside className="flex flex-col gap-5">
          <NextSteps steps={j.nextSteps} />
          {releases.data?.length ? <ReleaseProgress journey={j} data={publishing} /> : null}
        </aside>
      </div>

      {showWorkspace ? (
        <Suspense fallback={<Skeleton className="h-[720px]" />}>
        <BuildWorkspace
          ref={workspace}
          projectId={p.id}
          journey={j}
          activeTurnId={p.activeTurnId}
          onCommand={runCommand}
          publishPending={pendingAction === "publish"}
          publishError={command.variables?.kind === "publish" ? command.error : null}
        />
        </Suspense>
      ) : null}

      <div className="grid gap-5 lg:grid-cols-2">
        <EnvironmentLinks journey={j} project={p} environments={environments.data} />
        <ActivityTimeline items={activity.data} loading={activity.isLoading} />
      </div>
    </div>
  );
}
