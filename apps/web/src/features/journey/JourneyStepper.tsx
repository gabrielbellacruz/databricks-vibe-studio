import { Check, Hammer, Rocket, Search, Sparkles, ThumbsUp, X } from "lucide-react";
import type { Journey, JourneyStage } from "@/api/types";
import type { Detail, Tone } from "./releaseStatus";
import { cn, formatDateTime } from "@/lib/utils";

const ICONS: Record<JourneyStage["id"], typeof Sparkles> = {
  start: Sparkles,
  build: Hammer,
  tech_review: Search,
  business_review: ThumbsUp,
  live: Rocket,
};

const STATUS_TEXT: Record<JourneyStage["status"], string> = {
  done: "Concluída",
  current: "Etapa atual",
  error: "Precisa de atenção",
  upcoming: "Próxima",
};

/** Stepper das 5 etapas. Renderiza exatamente o que vem de GET /journey (sem recalcular regras). */
const TONE_CLASS: Record<Tone, string> = {
  neutral: "text-muted-foreground",
  progress: "text-[hsl(38_92%_32%)]",
  success: "text-success",
  warning: "text-[hsl(38_92%_32%)]",
  error: "text-destructive",
};

export function JourneyStepper({
  journey,
  compact = false,
  details,
}: {
  journey: Pick<Journey, "stages">;
  compact?: boolean;
  /** Andamento técnico traduzido (PR, ambientes, aprovação) por número da etapa. */
  details?: Partial<Record<number, Detail>>;
}) {
  return (
    <nav aria-label="Etapas da jornada">
      <ol className="grid grid-cols-5 gap-0">
        {journey.stages.map((s, i) => {
          const Icon = ICONS[s.id] ?? Sparkles;
          const isLast = i === journey.stages.length - 1;
          const next = journey.stages[i + 1];
          return (
            <li
              key={s.id}
              className="relative flex flex-col items-center text-center"
              aria-current={s.status === "current" || s.status === "error" ? "step" : undefined}
              data-status={s.status}
            >
              {!isLast ? (
                <span
                  aria-hidden
                  className={cn(
                    "absolute left-1/2 h-0.5 w-full",
                    compact ? "top-3.5" : "top-5",
                    s.status === "done" && next && next.status !== "upcoming" ? "bg-success" : "bg-border",
                  )}
                />
              ) : null}
              <span
                className={cn(
                  "relative z-10 flex items-center justify-center rounded-full border-2 bg-card transition-colors",
                  compact ? "h-7 w-7" : "h-10 w-10",
                  s.status === "done" && "border-success bg-success text-success-foreground",
                  s.status === "current" && "border-primary text-primary ring-4 ring-primary/15",
                  s.status === "error" && "border-destructive bg-destructive text-destructive-foreground ring-4 ring-destructive/15",
                  s.status === "upcoming" && "border-border text-muted-foreground",
                )}
              >
                {s.status === "done" ? (
                  <Check className={compact ? "h-3.5 w-3.5" : "h-5 w-5"} aria-hidden />
                ) : s.status === "error" ? (
                  <X className={compact ? "h-3.5 w-3.5" : "h-5 w-5"} aria-hidden />
                ) : (
                  <Icon className={compact ? "h-3.5 w-3.5" : "h-5 w-5"} aria-hidden />
                )}
              </span>
              <span
                className={cn(
                  "mt-2 px-1 font-medium leading-tight",
                  compact ? "text-[11px]" : "text-sm",
                  s.status === "upcoming" ? "text-muted-foreground" : "text-foreground",
                  s.status === "error" && "text-destructive",
                )}
              >
                {s.number}. {s.label}
              </span>
              <span className="sr-only">{STATUS_TEXT[s.status]}</span>
              {!compact ? (
                <>
                  <span
                    className={cn(
                      "mt-1 text-xs font-medium",
                      s.status === "current" && "text-primary",
                      s.status === "error" && "text-destructive",
                      s.status === "done" && "text-success",
                      s.status === "upcoming" && "text-muted-foreground",
                    )}
                    aria-hidden
                  >
                    {s.status === "done" && s.completedAt ? `Concluída em ${formatDateTime(s.completedAt)}` : STATUS_TEXT[s.status]}
                  </span>
                  {details?.[s.number] ? (
                    <span
                      className={cn("mt-1 max-w-[16rem] px-1 text-xs font-medium", TONE_CLASS[details[s.number]!.tone])}
                      data-testid={`stage-detail-${s.number}`}
                    >
                      {details[s.number]!.text}
                    </span>
                  ) : null}
                  <span className="mt-1 hidden max-w-[16rem] px-2 text-xs text-muted-foreground lg:block">{s.description}</span>
                </>
              ) : null}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
