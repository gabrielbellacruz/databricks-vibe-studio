import { Link, useParams } from "react-router-dom";
import { FolderKanban, Plus, Users } from "lucide-react";
import { useArea, useProjects } from "@/api/hooks";
import { errorMessage } from "@/api/errors";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Alert, EmptyState, Skeleton } from "@/components/ui/misc";
import { Breadcrumbs } from "@/components/Breadcrumbs";
import { ProjectCard } from "@/features/projects/ProjectCard";
import { ROLE_LABEL } from "./HomePage";
import { AreaSettingsDialog } from "@/features/areas/CreateAreaDialog";

export function AreaPage() {
  const { areaId = "" } = useParams();
  const area = useArea(areaId);
  const projects = useProjects(areaId);
  const canCreate = area.data?.myRoles?.some((r) => r === "maker" || r === "admin");

  if (area.error) return <Alert variant="error" title={errorMessage(area.error).title} />;

  return (
    <div className="flex flex-col gap-6">
      <div>
        <Breadcrumbs items={[{ label: "Início", to: "/" }, { label: area.data?.name ?? "Área" }]} />
        <div className="flex flex-wrap items-start gap-3">
          <div className="min-w-0 flex-1">
            {area.isLoading ? <Skeleton className="h-8 w-48" /> : <h1 className="text-2xl font-semibold">{area.data?.name}</h1>}
            {area.data?.description ? <p className="mt-1 text-muted-foreground">{area.data.description}</p> : null}
            <div className="mt-2 flex flex-wrap gap-1.5">
              {(area.data?.myRoles ?? []).map((r) => (
                <Badge key={r} variant="outline">
                  {ROLE_LABEL[r]}
                </Badge>
              ))}
            </div>
          </div>
          {area.data?.myRoles?.includes("admin") ? <AreaSettingsDialog area={area.data} /> : null}
          {area.data?.myRoles?.includes("admin") ? (
            <Button asChild variant="outline" size="lg">
              <Link to={`/areas/${areaId}/pessoas`}>
                <Users /> Pessoas da área
              </Link>
            </Button>
          ) : null}
          {canCreate ? (
            <Button asChild size="lg">
              <Link to={`/areas/${areaId}/novo-projeto`}>
                <Plus /> Novo projeto
              </Link>
            </Button>
          ) : null}
        </div>
      </div>

      {projects.isLoading ? (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          <Skeleton className="h-36" />
          <Skeleton className="h-36" />
        </div>
      ) : projects.error ? (
        <Alert variant="error" title={errorMessage(projects.error).title} />
      ) : !projects.data?.length ? (
        <EmptyState
          icon={<FolderKanban className="h-8 w-8" />}
          title="Nenhum projeto nesta área"
          description="Crie o primeiro: dê um nome, descreva a ideia e nós preparamos tudo para você começar."
          action={
            canCreate ? (
              <Button asChild>
                <Link to={`/areas/${areaId}/novo-projeto`}>
                  <Plus /> Novo projeto
                </Link>
              </Button>
            ) : undefined
          }
        />
      ) : (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {projects.data.map((p) => (
            <ProjectCard key={p.id} project={p} />
          ))}
        </div>
      )}
    </div>
  );
}
