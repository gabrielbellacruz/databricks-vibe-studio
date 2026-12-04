import { Link } from "react-router-dom";
import { ChevronRight, Rocket } from "lucide-react";
import type { Project } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { cn, timeAgo } from "@/lib/utils";
import { STAGE_LABELS } from "./stages";

const ERROR_STATES = new Set(["setup_failed", "staging_failed", "prod_failed"]);

export function ProjectCard({ project, areaName }: { project: Project; areaName?: string }) {
  const failed = ERROR_STATES.has(project.state);
  const live = project.state === "live";
  return (
    <Link to={`/projetos/${project.id}`} className="group block focus:outline-none" aria-label={`Abrir projeto ${project.name}`}>
      <Card className="flex h-full flex-col gap-3 p-4 transition-shadow group-hover:shadow-md group-focus-visible:ring-2 group-focus-visible:ring-ring">
        <div className="flex items-start gap-2">
          <div className="min-w-0 flex-1">
            <p className="truncate font-semibold">{project.name}</p>
            {areaName ? <p className="text-xs text-muted-foreground">{areaName}</p> : null}
          </div>
          <ChevronRight className="h-4 w-4 text-muted-foreground transition-transform group-hover:translate-x-0.5" aria-hidden />
        </div>
        {project.description ? <p className="line-clamp-2 text-sm text-muted-foreground">{project.description}</p> : null}
        <div className="mt-auto flex flex-col gap-2">
          <div className="flex gap-1" aria-hidden>
            {[1, 2, 3, 4, 5].map((n) => (
              <span
                key={n}
                className={cn(
                  "h-1.5 flex-1 rounded-full",
                  live || n < project.stage ? "bg-success" : n === project.stage ? (failed ? "bg-destructive" : "bg-primary") : "bg-border",
                )}
              />
            ))}
          </div>
          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            <Badge variant={failed ? "destructive" : live ? "success" : "accent"}>
              Etapa {project.stage} · {STAGE_LABELS[project.stage]}
              {failed ? " · precisa de atenção" : ""}
            </Badge>
            {project.liveVersionNumber ? (
              <Badge variant="success">
                <Rocket className="h-3 w-3" aria-hidden /> Versão {project.liveVersionNumber} no ar
              </Badge>
            ) : null}
            <span className="ml-auto text-muted-foreground">atualizado {timeAgo(project.updatedAt)}</span>
          </div>
        </div>
      </Card>
    </Link>
  );
}
