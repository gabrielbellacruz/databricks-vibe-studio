import { useState } from "react";
import {
  ArrowRight,
  CheckCircle2,
  Clock,
  Database,
  Eye,
  History,
  MessageSquare,
  RefreshCw,
  RotateCcw,
  Send,
  ThumbsDown,
  ThumbsUp,
  Info,
  ShieldAlert,
  User,
} from "lucide-react";
import type { ActionId, Journey, JourneyAction, Operation } from "@/api/types";
import type { JourneyCommand } from "@/api/hooks";
import { errorMessage, type UiError } from "@/api/errors";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Alert, Progress, Spinner } from "@/components/ui/misc";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field } from "@/components/ui/label";
import { Textarea } from "@/components/ui/input";
import { cn, formatDateTime } from "@/lib/utils";
import { WAITING_LABEL, WORKSPACE_ACTIONS, primaryAction } from "./actions";

const ACTION_ICON: Partial<Record<ActionId, typeof Send>> = {
  publish: Send,
  approve: ThumbsUp,
  reject: ThumbsDown,
  retry_setup: RotateCcw,
  retry_promotion: RotateCcw,
  retry_staging: RotateCcw,
  sync: RefreshCw,
  send_message: MessageSquare,
  select_data: Database,
  refresh_preview: Eye,
  restore_version: History,
};

interface Props {
  journey: Journey;
  operation?: Operation | null;
  pendingAction?: ActionId | null;
  error?: unknown;
  onCommand: (cmd: JourneyCommand) => void;
  /** Ações do espaço de construção (chat, dados, prévia). */
  onWorkspaceAction?: (id: ActionId) => void;
  /** A pessoa é admin da área: pode fazer a aprovação excepcional (adminOverride) quando "Aprovar" está bloqueado. */
  isAreaAdmin?: boolean;
  /** Último comentário da revisão técnica (PR), exibido quando a tecnologia pede ajustes. */
  reviewComment?: string | null;
}

/** Painel "Agora": título do momento, o que fazer, ações e progresso da operação em andamento. */
export function NowPanel({ journey, operation, pendingAction, error, onCommand, onWorkspaceAction, isAreaAdmin, reviewComment }: Props) {
  const [dialog, setDialog] = useState<null | "publish" | "approve" | "reject" | "override">(null);
  const approveAction = journey.actions.find((a) => a.id === "approve");
  // Exceção de admin: só quando o backend bloqueou "Aprovar" (ex.: segregação de funções) e a pessoa administra a área.
  const canOverride = !!approveAction && !approveAction.enabled && !!isAreaAdmin;
  const primary = primaryAction(journey);
  const others = journey.actions.filter((a) => a.id !== primary?.id && a.id !== "sync");
  const sync = journey.actions.find((a) => a.id === "sync");
  const running = operation && (operation.status === "running" || operation.status === "pending");
  const isError = journey.stages.some((s) => s.status === "error");
  // Falha de operação assíncrona (ex.: publicar com conflito) — o Problem vem em Operation.error.
  const operationFailure: UiError | null =
    operation?.status === "failed" && operation.error
      ? {
          title: operation.error.title,
          detail: operation.error.detail,
          code: operation.error.code,
          ...(operation.error.paths?.length ? { paths: operation.error.paths } : {}),
        }
      : null;
  const actionError = error ? errorMessage(error) : null;

  function trigger(a: JourneyAction) {
    if (!a.enabled) return;
    if (a.id === "publish" || a.id === "approve" || a.id === "reject") return setDialog(a.id);
    if (a.id === "retry_setup" || a.id === "retry_promotion" || a.id === "retry_staging" || a.id === "sync") return onCommand({ kind: a.id });
    onWorkspaceAction?.(a.id);
  }

  return (
    <Card
      className={cn("overflow-hidden", isError ? "border-destructive/40" : "border-primary/30")}
      aria-labelledby="now-title"
      role="region"
    >
      <div className={cn("h-1", isError ? "bg-destructive" : journey.waitingOn === "none" ? "bg-success" : "bg-primary")} />
      <div className="flex flex-col gap-4 p-5">
        <div className="flex flex-wrap items-center gap-2">
          <Badge variant="accent" className="uppercase tracking-wide">
            Agora · Etapa {journey.currentStage} de 5
          </Badge>
          <WaitingBadge waitingOn={journey.waitingOn} />
          {journey.releaseNumber && journey.state !== "live" ? <Badge variant="outline">Versão {journey.releaseNumber}</Badge> : null}
        </div>
        <div>
          <h2 id="now-title" className="text-xl font-semibold">
            {journey.title}
          </h2>
          <p className="mt-1 max-w-3xl text-muted-foreground">{journey.whatNow}</p>
        </div>

        {journey.notices?.length ? (
          <ul className="flex flex-col gap-2" aria-label="Avisos">
            {journey.notices.map((n, i) => (
              <li
                key={`${n.kind}-${i}`}
                role="status"
                data-notice={n.kind}
                className="flex gap-2 rounded-md border border-navy/15 bg-secondary/60 px-3 py-2 text-sm"
              >
                <Info className="mt-0.5 h-4 w-4 shrink-0 text-navy" aria-hidden />
                <div>
                  <p className="font-medium">{n.title}</p>
                  {n.detail ? <p className="text-foreground/80">{n.detail}</p> : null}
                </div>
              </li>
            ))}
          </ul>
        ) : null}

        {journey.lastError ? (
          <Alert variant="error" title={journey.lastError.title ?? "Algo deu errado"}>
            {journey.lastError.detail}
            {operationFailure?.code ? <ErrorHint code={operationFailure.code} /> : null}
            {operationFailure?.paths ? <PathList paths={operationFailure.paths} /> : null}
            {journey.lastError.at ? <span className="block text-xs opacity-70">{formatDateTime(journey.lastError.at)}</span> : null}
          </Alert>
        ) : operationFailure ? (
          <Alert variant="error" title={operationFailure.title}>
            {operationFailure.detail}
            {operationFailure.code ? <ErrorHint code={operationFailure.code} /> : null}
            {operationFailure.paths ? <PathList paths={operationFailure.paths} /> : null}
          </Alert>
        ) : null}

        {reviewComment && journey.state === "changes_requested" ? (
          <div className="rounded-md border border-warning/40 bg-warning/5 p-3 text-sm" data-testid="now-review-comment">
            <p className="font-medium">O que a tecnologia pediu</p>
            <p className="mt-1 whitespace-pre-wrap italic">“{reviewComment}”</p>
          </div>
        ) : null}

        {running ? (
          <div className="flex flex-col gap-2 rounded-md bg-muted/60 p-3" aria-live="polite">
            <div className="flex items-center gap-2 text-sm">
              <Spinner className="text-primary" />
              <span className="font-medium">{operation.step ?? "Processando…"}</span>
              <span className="ml-auto text-xs text-muted-foreground">{operation.progress}%</span>
            </div>
            <Progress value={operation.progress} label="Andamento" />
          </div>
        ) : null}

        {actionError ? (
          <Alert variant="error" title={actionError.title}>
            {actionError.detail}
            {actionError.code ? <ErrorHint code={actionError.code} /> : null}
            {actionError.paths ? <PathList paths={actionError.paths} /> : null}
          </Alert>
        ) : null}

        <div className="flex flex-wrap items-center gap-2">
          {primary ? (
            <ActionButton action={primary} primary pending={pendingAction === primary.id} onClick={() => trigger(primary)} />
          ) : null}
          {others.map((a) => (
            <ActionButton key={a.id} action={a} pending={pendingAction === a.id} onClick={() => trigger(a)} />
          ))}
          {canOverride ? (
            <Button variant="outline" onClick={() => setDialog("override")} disabled={pendingAction === "approve"} data-action="approve-override">
              <ShieldAlert /> Aprovar como exceção (admin)
            </Button>
          ) : null}
          {sync ? (
            <Button
              variant="ghost"
              size="sm"
              className="ml-auto"
              onClick={() => trigger(sync)}
              disabled={!sync.enabled || pendingAction === "sync"}
              title="Buscar o status mais recente da revisão e dos ambientes"
            >
              {pendingAction === "sync" ? <Spinner /> : <RefreshCw />}
              {sync.label}
            </Button>
          ) : null}
        </div>
        {journey.actions
          .filter((a) => !a.enabled && a.disabledReason && a.id !== "sync")
          .map((a) => (
            <p key={a.id} className="-mt-2 flex items-start gap-1.5 text-xs text-muted-foreground" data-testid={`disabled-reason-${a.id}`}>
              <Clock className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
              <span>
                <strong className="font-medium">{a.label}:</strong> {a.disabledReason}
              </span>
            </p>
          ))}
      </div>

      <PublishDialog
        open={dialog === "publish"}
        onOpenChange={(o) => !o && setDialog(null)}
        onConfirm={(summary) => {
          setDialog(null);
          onCommand({ kind: "publish", summary });
        }}
      />
      <ApprovalDialog
        decision={dialog === "reject" ? "rejected" : "approved"}
        open={dialog === "approve" || dialog === "reject"}
        releaseNumber={journey.releaseNumber}
        stagingUrl={journey.links?.stagingUrl ?? null}
        onOpenChange={(o) => !o && setDialog(null)}
        onConfirm={(comment) => {
          const decision = dialog === "reject" ? "rejected" : "approved";
          setDialog(null);
          onCommand({ kind: "approval", body: { decision, adminOverride: false, ...(comment ? { comment } : {}) } });
        }}
      />
      <AdminOverrideDialog
        open={dialog === "override"}
        releaseNumber={journey.releaseNumber}
        reason={approveAction?.disabledReason}
        onOpenChange={(o) => !o && setDialog(null)}
        onConfirm={(comment) => {
          setDialog(null);
          onCommand({ kind: "approval", body: { decision: "approved", adminOverride: true, comment } });
        }}
      />
    </Card>
  );
}

function AdminOverrideDialog({
  open,
  releaseNumber,
  reason,
  onOpenChange,
  onConfirm,
}: {
  open: boolean;
  releaseNumber?: number;
  reason?: string;
  onOpenChange: (o: boolean) => void;
  onConfirm: (comment: string) => void;
}) {
  const [comment, setComment] = useState("");
  const valid = comment.trim().length >= 10;
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Aprovação excepcional da versão {releaseNumber ?? ""}</DialogTitle>
          <DialogDescription>
            Normalmente outra pessoa do negócio aprova (segregação de funções). Como admin da área, você pode aprovar mesmo assim —
            a decisão fica registrada com a sua justificativa no histórico e no pedido de publicação, para auditoria.
          </DialogDescription>
        </DialogHeader>
        {reason ? <Alert title="Por que a aprovação normal está bloqueada">{reason}</Alert> : null}
        <Field
          label="Justificativa (obrigatória)"
          htmlFor="override-comment"
          hint="Ex.: aprovador do negócio de férias; versão validada com a diretoria em reunião."
          error={comment.length > 0 && !valid ? "Escreva pelo menos 10 caracteres." : undefined}
        >
          <Textarea id="override-comment" value={comment} maxLength={2000} onChange={(e) => setComment(e.target.value)} />
        </Field>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancelar
          </Button>
          <Button variant="success" disabled={!valid} onClick={() => onConfirm(comment.trim())}>
            <ShieldAlert /> Aprovar como exceção
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function WaitingBadge({ waitingOn }: { waitingOn: Journey["waitingOn"] }) {
  const Icon = waitingOn === "user" ? User : waitingOn === "none" ? CheckCircle2 : Clock;
  return (
    <Badge variant={waitingOn === "user" ? "default" : waitingOn === "none" ? "success" : "secondary"}>
      {waitingOn === "system" ? <Spinner className="h-3 w-3" /> : <Icon className="h-3 w-3" aria-hidden />}
      {WAITING_LABEL[waitingOn]}
    </Badge>
  );
}

function ActionButton({
  action,
  primary,
  pending,
  onClick,
}: {
  action: JourneyAction;
  primary?: boolean;
  pending?: boolean;
  onClick: () => void;
}) {
  const Icon = ACTION_ICON[action.id] ?? ArrowRight;
  const workspace = WORKSPACE_ACTIONS.includes(action.id);
  return (
    <Button
      variant={primary ? (action.id === "approve" ? "success" : "default") : action.id === "reject" ? "outline" : workspace ? "secondary" : "outline"}
      size={primary ? "lg" : "default"}
      disabled={!action.enabled || pending}
      title={action.disabledReason}
      onClick={onClick}
      data-action={action.id}
    >
      {pending ? <Spinner /> : <Icon />}
      {action.label}
    </Button>
  );
}

export function PublishDialog({
  open,
  onOpenChange,
  onConfirm,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  onConfirm: (summary?: string) => void;
}) {
  const [summary, setSummary] = useState("");
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Enviar para revisão técnica</DialogTitle>
          <DialogDescription>
            Vamos salvar a versão atual e pedir à equipe de tecnologia que revise. Depois da aprovação, ela vai para o
            ambiente de teste para o negócio validar.
          </DialogDescription>
        </DialogHeader>
        <Field label="O que mudou nesta versão? (opcional)" htmlFor="publish-summary" hint="Se deixar em branco, o assistente escreve um resumo.">
          <Textarea
            id="publish-summary"
            value={summary}
            maxLength={2000}
            onChange={(e) => setSummary(e.target.value)}
            placeholder="Ex.: Adicionei o gráfico de vendas por região e o filtro por mês."
          />
        </Field>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancelar
          </Button>
          <Button onClick={() => onConfirm(summary.trim() || undefined)}>
            <Send /> Enviar para revisão
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function ApprovalDialog({
  decision,
  open,
  releaseNumber,
  stagingUrl,
  onOpenChange,
  onConfirm,
}: {
  decision: "approved" | "rejected";
  open: boolean;
  releaseNumber?: number;
  stagingUrl: string | null;
  onOpenChange: (o: boolean) => void;
  onConfirm: (comment?: string) => void;
}) {
  const [comment, setComment] = useState("");
  const rejecting = decision === "rejected";
  const invalid = rejecting && !comment.trim();
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{rejecting ? "Pedir ajustes" : `Aprovar a versão ${releaseNumber ?? ""} e publicar`}</DialogTitle>
          <DialogDescription>
            {rejecting
              ? "Conte o que precisa mudar. O pedido aparece no chat e uma nova versão começa a partir da atual — nada se perde."
              : "Ao aprovar, a versão que está no ambiente de teste será publicada no ambiente oficial para todos usarem."}
          </DialogDescription>
        </DialogHeader>
        {stagingUrl && !rejecting ? (
          <a className="text-sm text-primary underline-offset-4 hover:underline" href={stagingUrl} target="_blank" rel="noreferrer">
            Conferir o app no ambiente de teste antes de aprovar
          </a>
        ) : null}
        <Field
          label={rejecting ? "O que precisa ser ajustado?" : "Comentário (opcional)"}
          htmlFor="approval-comment"
          error={invalid && comment.length > 0 ? "Descreva o ajuste." : undefined}
        >
          <Textarea id="approval-comment" value={comment} maxLength={2000} onChange={(e) => setComment(e.target.value)} />
        </Field>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancelar
          </Button>
          <Button
            variant={rejecting ? "default" : "success"}
            disabled={invalid}
            onClick={() => onConfirm(comment.trim() || undefined)}
          >
            {rejecting ? <ThumbsDown /> : <ThumbsUp />}
            {rejecting ? "Enviar pedido de ajustes" : "Aprovar e publicar"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

const HINTS: Record<string, string> = {
  github_plan:
    "A conta do GitHub desta \u00e1rea n\u00e3o permite proteger reposit\u00f3rios privados (plano Free). Pe\u00e7a \u00e0 tecnologia um plano Team/Enterprise ou crie o projeto como p\u00fablico em \u201cOp\u00e7\u00f5es avan\u00e7adas\u201d.",
  protected_path_changed:
    "Esses arquivos s\u00e3o controlados pela tecnologia (seguran\u00e7a e publica\u00e7\u00e3o). Pe\u00e7a ao assistente para desfazer a mudan\u00e7a neles ou fale com a tecnologia.",
  git_conflict:
    "Algu\u00e9m da tecnologia mudou os mesmos arquivos direto no reposit\u00f3rio. Fale com a tecnologia para combinar qual vers\u00e3o fica.",
};

function ErrorHint({ code }: { code: string }) {
  const hint = HINTS[code];
  return hint ? <p className="mt-1 text-foreground/80">{hint}</p> : null;
}

function PathList({ paths }: { paths: string[] }) {
  return (
    <ul className="mt-1 list-disc pl-5 font-mono text-xs" aria-label="Arquivos envolvidos">
      {paths.slice(0, 10).map((p) => (
        <li key={p}>{p}</li>
      ))}
      {paths.length > 10 ? <li>e mais {paths.length - 10}</li> : null}
    </ul>
  );
}
