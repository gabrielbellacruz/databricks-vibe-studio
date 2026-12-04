// Somente no modo demonstração (VITE_API_MOCK=1): simula acontecimentos externos
// (revisão no GitHub, CI, deploys) para percorrer as 13 situações da jornada sem backend.
import { useQueryClient } from "@tanstack/react-query";
import { FlaskConical } from "lucide-react";
import type { ProjectState } from "@/api/types";
import { Button } from "@/components/ui/button";
import { applyEvent } from "@/mocks/server";
import { transitionsFrom } from "@/mocks/journey";

const EVENT_LABEL: Record<string, string> = {
  repo_ready: "Repositório pronto",
  repo_failed: "Falha ao criar repositório",
  publish_succeeded: "Publicação concluída",
  publish_failed: "Falha ao publicar",
  review_changes_requested: "TI pede ajustes",
  feature_pr_merged: "TI aprova (merge em release/)",
  feature_pr_closed: "TI fecha o PR sem merge",
  staging_deployed: "Staging no ar",
  staging_deploy_failed: "CI de staging falhou",
  release_pr_merged: "PR release→main mergeado",
  promotion_failed: "Falha ao promover",
  prod_deployed: "Prod no ar",
  prod_deploy_failed: "CI de prod falhou",
};

export function DemoSimulator({ projectId, state }: { projectId: string; state: ProjectState }) {
  const qc = useQueryClient();
  const external = transitionsFrom(state).filter((t) => t.by !== "user");
  return (
    <div className="rounded-lg border border-dashed border-warning/60 bg-warning/5 p-3">
      <p className="flex items-center gap-1.5 text-xs font-medium text-[hsl(38_92%_32%)]">
        <FlaskConical className="h-3.5 w-3.5" aria-hidden /> Demonstração: simular acontecimentos externos (GitHub, CI, Databricks)
      </p>
      <div className="mt-2 flex flex-wrap gap-2">
        {external.length === 0 ? (
          <span className="text-xs text-muted-foreground">Nenhum evento externo neste estado — use as ações acima.</span>
        ) : (
          external.map((t) => (
            <Button
              key={t.event}
              size="sm"
              variant="outline"
              data-event={t.event}
              onClick={() => {
                applyEvent(projectId, t.event);
                qc.invalidateQueries({ queryKey: ["project", projectId] });
              }}
            >
              {EVENT_LABEL[t.event] ?? t.event}
            </Button>
          ))
        )}
      </div>
    </div>
  );
}
