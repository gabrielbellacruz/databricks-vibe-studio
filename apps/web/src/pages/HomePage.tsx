import { Link } from "react-router-dom";
import { Building2, FolderKanban, Users } from "lucide-react";
import { useAreas, useMe, useProjects } from "@/api/hooks";
import type { Role } from "@/api/types";
import { errorMessage } from "@/api/errors";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Alert, EmptyState, Skeleton } from "@/components/ui/misc";
import { ProjectCard } from "@/features/projects/ProjectCard";
import { CreateAreaDialog } from "@/features/areas/CreateAreaDialog";

export const ROLE_LABEL: Record<Role, string> = {
  maker: "Cria apps",
  tech_reviewer: "Revisa (tecnologia)",
  business_approver: "Aprova (negócio)",
  admin: "Administra",
};

export function HomePage() {
  const me = useMe();
  const areas = useAreas();
  const projects = useProjects();
  const areaName = (id: string) => areas.data?.find((a) => a.id === id)?.name;
  const firstName = me.data?.displayName?.split(" ")[0];

  return (
    <div className="flex flex-col gap-8">
      <section>
        <h1 className="text-2xl font-semibold">{firstName ? `Olá, ${firstName}!` : "Olá!"} O que vamos construir hoje?</h1>
        <p className="mt-1 text-muted-foreground">
          Descreva a sua ideia, escolha os dados e acompanhe o app em cada etapa — da construção até estar no ar.
        </p>
      </section>

      <section aria-labelledby="areas-title" className="flex flex-col gap-3">
        <div className="flex items-center gap-2">
          <h2 id="areas-title" className="flex items-center gap-2 text-lg font-semibold">
            <Building2 className="h-5 w-5 text-muted-foreground" aria-hidden /> Áreas
          </h2>
          <div className="ml-auto">{me.data?.isPlatformAdmin ? <CreateAreaDialog /> : null}</div>
        </div>
        {areas.isLoading ? (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <Skeleton className="h-28" />
            <Skeleton className="h-28" />
          </div>
        ) : areas.error ? (
          <Alert variant="error" title={errorMessage(areas.error).title} />
        ) : !areas.data?.length ? (
          <EmptyState
            icon={<Building2 className="h-8 w-8" />}
            title={me.data?.isPlatformAdmin ? "Nenhuma área criada ainda" : "Você ainda não participa de nenhuma área"}
            description={
              me.data?.isPlatformAdmin
                ? "Crie a primeira área (ex.: Comercial) para que os times possam começar a criar apps."
                : "Peça para a pessoa que administra o Vibe Studio incluir você em uma área para começar a criar apps."
            }
            action={me.data?.isPlatformAdmin ? <CreateAreaDialog /> : undefined}
          />
        ) : (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {areas.data.map((a) => (
              <Link key={a.id} to={`/areas/${a.id}`} className="group focus:outline-none" aria-label={`Abrir área ${a.name}`}>
                <Card className="flex h-full flex-col gap-2 p-4 transition-shadow group-hover:shadow-md group-focus-visible:ring-2 group-focus-visible:ring-ring">
                  <p className="font-semibold">{a.name}</p>
                  {a.description ? <p className="line-clamp-2 text-sm text-muted-foreground">{a.description}</p> : null}
                  <div className="mt-auto flex flex-wrap items-center gap-1.5 pt-1">
                    <Badge variant="secondary">
                      <FolderKanban className="h-3 w-3" aria-hidden /> {a.projectCount ?? 0} projeto{a.projectCount === 1 ? "" : "s"}
                    </Badge>
                    {(a.myRoles ?? []).map((r) => (
                      <Badge key={r} variant="outline">
                        <Users className="h-3 w-3" aria-hidden /> {ROLE_LABEL[r]}
                      </Badge>
                    ))}
                  </div>
                </Card>
              </Link>
            ))}
          </div>
        )}
      </section>

      <section aria-labelledby="projects-title" className="flex flex-col gap-3">
        <h2 id="projects-title" className="flex items-center gap-2 text-lg font-semibold">
          <FolderKanban className="h-5 w-5 text-muted-foreground" aria-hidden /> Projetos recentes
        </h2>
        {projects.isLoading ? (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <Skeleton className="h-36" />
            <Skeleton className="h-36" />
            <Skeleton className="h-36" />
          </div>
        ) : projects.error ? (
          <Alert variant="error" title={errorMessage(projects.error).title} />
        ) : !projects.data?.length ? (
          <EmptyState
            icon={<FolderKanban className="h-8 w-8" />}
            title="Nenhum projeto ainda"
            description="Entre em uma área e clique em “Novo projeto” para criar o seu primeiro app."
          />
        ) : (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {projects.data.map((p) => (
              <ProjectCard key={p.id} project={p} areaName={areaName(p.areaId)} />
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
