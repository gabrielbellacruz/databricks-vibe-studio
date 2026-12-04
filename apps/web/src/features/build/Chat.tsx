import { forwardRef, useEffect, useImperativeHandle, useMemo, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Bot, Check, CircleSlash, FileCode2, Info, Loader2, Send, Sparkles, Square, X } from "lucide-react";
import {
  invalidateAfterTurn,
  useCancelTurn,
  useMessages,
  useSendMessage,
  useTurnStream,
  type Message,
  type TurnView,
} from "@/api/build";
import { ApiError, errorMessage } from "@/api/errors";
import { useConfig } from "@/api/hooks";
import type { JourneyAction } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/input";
import { Alert, Skeleton, Spinner } from "@/components/ui/misc";
import { cn, timeAgo } from "@/lib/utils";
import { Markdown } from "./Markdown";

export interface ChatHandle {
  focus: () => void;
}

interface Props {
  projectId: string;
  /** Turn ativo informado pelo projeto (ex.: turn automático criado a partir da ideia inicial). */
  activeTurnId: string | null | undefined;
  /** Ação send_message da jornada (habilitação + motivo). Ausente = conversa indisponível neste momento. */
  sendAction?: JourneyAction;
  versionNumbers: Record<string, number>;
  onOpenVersion?: (versionId: string) => void;
  onOpenFile?: (path: string) => void;
}

const SUGGESTIONS = [
  "Crie uma página com os principais números do mês",
  "Adicione um gráfico de barras por região",
  "Coloque um filtro de data no topo",
  "Mostre uma tabela com os 10 maiores clientes",
];

export const Chat = forwardRef<ChatHandle, Props>(function Chat(
  { projectId, activeTurnId, sendAction, versionNumbers, onOpenVersion, onOpenFile },
  ref,
) {
  const qc = useQueryClient();
  const config = useConfig();
  const messages = useMessages(projectId);
  const send = useSendMessage(projectId);
  const cancel = useCancelTurn(projectId);
  const [text, setText] = useState("");
  const [localTurnId, setLocalTurnId] = useState<string | null>(null);
  const [llmDown, setLlmDown] = useState(false);
  // Turns já concluídos nesta tela: evita reacompanhar o mesmo turn enquanto o projeto ainda o aponta como ativo.
  const finished = useRef(new Set<string>());
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const listRef = useRef<HTMLDivElement>(null);

  useImperativeHandle(ref, () => ({ focus: () => inputRef.current?.focus() }), []);

  const turnId = localTurnId ?? (activeTurnId && !finished.current.has(activeTurnId) ? activeTurnId : null);
  const currentTurn = useRef<string | null>(null);
  currentTurn.current = turnId;
  const turn = useTurnStream(projectId, turnId, {
    intervalMs: config.data?.limits?.turnPollIntervalMs ?? 1000,
    onDone: () => {
      if (currentTurn.current) finished.current.add(currentTurn.current);
      setLocalTurnId(null);
      invalidateAfterTurn(qc, projectId);
    },
  });
  const turnRunning = !!turnId && !turn.done;

  const maxChars = config.data?.limits?.maxMessageChars ?? 8000;
  const llmUnavailable = config.data?.llmAvailable === false || llmDown;
  const canSend = !!sendAction?.enabled && !turnRunning && !llmUnavailable && !send.isPending;
  const disabledReason = !sendAction
    ? "Neste momento da jornada não é possível pedir mudanças ao assistente."
    : !sendAction.enabled
      ? sendAction.disabledReason ?? "Você não pode conversar com o assistente neste projeto."
      : turnRunning
        ? "Aguarde o assistente terminar o pedido atual."
        : undefined;

  // Mantém a conversa rolada para o fim quando chega conteúdo novo.
  const items = messages.data ?? [];
  useEffect(() => {
    const el = listRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [items.length, turn.draftText, turn.finalText, turn.steps.length, turnRunning]);

  function submit() {
    const t = text.trim();
    if (!t || !canSend) return;
    send.mutate(t, {
      onSuccess: (res) => {
        setText("");
        setLlmDown(false);
        setLocalTurnId(res.turn.id);
      },
      onError: (err) => {
        if (err instanceof ApiError && err.code === "llm_unavailable") setLlmDown(true);
      },
    });
  }

  const sendError =
    send.error && !(send.error instanceof ApiError && (send.error.code === "llm_unavailable" || send.error.code === "turn_in_progress"))
      ? errorMessage(send.error)
      : null;

  // Enquanto o turn roda, a mensagem final do assistente ainda não está em GET /messages (contrato T6).
  const showLive = turnRunning;

  return (
    <section aria-label="Conversa com o assistente" className="flex h-full min-h-0 flex-col">
      <div ref={listRef} className="min-h-0 flex-1 space-y-4 overflow-y-auto p-4" aria-live="polite" aria-relevant="additions">
        {messages.isLoading ? (
          <div className="space-y-3">
            <Skeleton className="ml-auto h-10 w-2/3" />
            <Skeleton className="h-16 w-3/4" />
          </div>
        ) : messages.error ? (
          <Alert variant="error" title="Não conseguimos carregar a conversa">
            {errorMessage(messages.error).detail}
          </Alert>
        ) : items.length === 0 && !showLive ? (
          <EmptyChat
            disabled={!canSend}
            onPick={(s) => {
              setText(s);
              inputRef.current?.focus();
            }}
          />
        ) : (
          items.map((m) => (
            <MessageBubble
              key={m.id}
              m={m}
              versionNumber={m.versionId ? versionNumbers[m.versionId] : undefined}
              onOpenVersion={onOpenVersion}
            />
          ))
        )}
        {showLive ? (
          <LiveTurn
            view={turn}
            canceling={cancel.isPending}
            onCancel={() => turnId && cancel.mutate(turnId)}
            onOpenFile={onOpenFile}
          />
        ) : null}
      </div>

      <div className="border-t bg-card p-3">
        {llmUnavailable ? (
          <Alert title="Assistente indisponível no momento" className="mb-2">
            O restante do projeto continua funcionando: você pode ver a prévia, os arquivos, escolher dados e enviar para revisão.
            Tente conversar de novo mais tarde.
          </Alert>
        ) : null}
        {sendError ? (
          <Alert variant="error" title={sendError.title} className="mb-2">
            {sendError.detail}
          </Alert>
        ) : null}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            submit();
          }}
          className="flex items-end gap-2"
        >
          <label htmlFor="chat-input" className="sr-only">
            Mensagem para o assistente
          </label>
          <Textarea
            id="chat-input"
            ref={inputRef}
            value={text}
            maxLength={maxChars}
            rows={2}
            disabled={!sendAction?.enabled || llmUnavailable}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                submit();
              }
            }}
            placeholder={
              canSend || turnRunning ? "Descreva o que o app deve fazer ou o que mudar…" : "A conversa está indisponível agora"
            }
            className="min-h-[64px] resize-none"
            aria-describedby="chat-hint"
          />
          <Button type="submit" size="icon" className="h-11 w-11 shrink-0" disabled={!canSend || !text.trim()} aria-label="Enviar mensagem">
            {send.isPending ? <Spinner /> : <Send />}
          </Button>
        </form>
        <p id="chat-hint" className="mt-1.5 flex justify-between gap-2 text-xs text-muted-foreground">
          <span>{disabledReason ?? "Enter envia · Shift+Enter quebra a linha"}</span>
          {text.length > maxChars * 0.8 ? (
            <span>
              {text.length}/{maxChars}
            </span>
          ) : null}
        </p>
      </div>
    </section>
  );
});

function EmptyChat({ onPick, disabled }: { onPick: (s: string) => void; disabled: boolean }) {
  return (
    <div className="flex flex-col items-center gap-3 py-6 text-center">
      <span className="flex h-10 w-10 items-center justify-center rounded-full bg-accent text-accent-foreground">
        <Sparkles className="h-5 w-5" aria-hidden />
      </span>
      <div>
        <p className="font-medium">Conte o que o app deve fazer</p>
        <p className="text-sm text-muted-foreground">O assistente cria as telas e as consultas e atualiza a prévia a cada pedido.</p>
      </div>
      {!disabled ? (
        <div className="flex flex-wrap justify-center gap-2">
          {SUGGESTIONS.map((s) => (
            <button
              key={s}
              type="button"
              onClick={() => onPick(s)}
              className="rounded-full border bg-card px-3 py-1.5 text-xs hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              {s}
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}

function MessageBubble({
  m,
  versionNumber,
  onOpenVersion,
}: {
  m: Message;
  versionNumber?: number;
  onOpenVersion?: (versionId: string) => void;
}) {
  if (m.role === "system") {
    return (
      <div className="flex justify-center" data-role="system">
        <div className="flex max-w-[90%] gap-2 rounded-md border border-warning/40 bg-warning/5 px-3 py-2 text-sm">
          <Info className="mt-0.5 h-4 w-4 shrink-0 text-[hsl(38_92%_32%)]" aria-hidden />
          <div>
            <Markdown>{m.content}</Markdown>
            <p className="mt-1 text-xs text-muted-foreground">{timeAgo(m.createdAt)}</p>
          </div>
        </div>
      </div>
    );
  }
  const mine = m.role === "user";
  return (
    <div className={cn("flex gap-2", mine ? "justify-end" : "justify-start")} data-role={m.role}>
      {!mine ? (
        <span className="mt-1 flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-navy text-white" aria-hidden>
          <Bot className="h-4 w-4" />
        </span>
      ) : null}
      <div
        className={cn(
          "max-w-[85%] rounded-lg px-3 py-2",
          mine ? "bg-secondary text-secondary-foreground" : "border bg-card",
        )}
      >
        <span className="sr-only">{mine ? "Você disse:" : "Assistente:"}</span>
        {mine ? <p className="whitespace-pre-wrap text-sm">{m.content}</p> : <Markdown>{m.content}</Markdown>}
        <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
          <span title={m.createdAt}>{timeAgo(m.createdAt)}</span>
          {m.versionId && versionNumber ? (
            <button
              type="button"
              className="inline-flex items-center gap-1 rounded-full bg-accent px-2 py-0.5 font-medium text-accent-foreground hover:underline"
              onClick={() => onOpenVersion?.(m.versionId!)}
            >
              <FileCode2 className="h-3 w-3" aria-hidden /> Versão {versionNumber} · ver mudanças
            </button>
          ) : null}
        </div>
      </div>
    </div>
  );
}

function LiveTurn({
  view,
  onCancel,
  canceling,
  onOpenFile,
}: {
  view: TurnView;
  onCancel: () => void;
  canceling: boolean;
  onOpenFile?: (path: string) => void;
}) {
  const text = view.finalText ?? view.draftText;
  const changed = useMemo(() => view.filesChanged.slice(-6), [view.filesChanged]);
  return (
    <div className="flex gap-2" data-testid="live-turn">
      <span className="mt-1 flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-navy text-white" aria-hidden>
        <Bot className="h-4 w-4" />
      </span>
      <div className="max-w-[85%] flex-1 rounded-lg border border-primary/30 bg-card px-3 py-2">
        <div className="flex items-center gap-2 text-sm font-medium" role="status">
          <Loader2 className="h-4 w-4 animate-spin text-primary" aria-hidden />
          <span>{view.statusLabel ?? "O assistente está começando…"}</span>
          <Button size="sm" variant="ghost" className="ml-auto h-7" onClick={onCancel} disabled={canceling}>
            {canceling ? <Spinner /> : <Square />} Parar
          </Button>
        </div>
        {view.steps.length ? (
          <ul className="mt-2 space-y-1" aria-label="Passos do assistente">
            {view.steps.map((s, i) => (
              <li key={`${s.key}-${i}`} className="flex items-center gap-2 text-xs text-muted-foreground">
                {s.status === "finished" ? (
                  <Check className="h-3.5 w-3.5 text-success" aria-label="concluído" />
                ) : s.status === "failed" ? (
                  <X className="h-3.5 w-3.5 text-destructive" aria-label="falhou" />
                ) : (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" aria-label="em andamento" />
                )}
                <span className={cn(s.status === "started" && "text-foreground")}>{s.label}</span>
              </li>
            ))}
          </ul>
        ) : null}
        {text ? <Markdown className="mt-2">{text}</Markdown> : null}
        {changed.length ? (
          <div className="mt-2 flex flex-wrap gap-1">
            {changed.map((f) => (
              <button
                key={f.path}
                type="button"
                onClick={() => onOpenFile?.(f.path)}
                className="inline-flex items-center gap-1 rounded bg-muted px-1.5 py-0.5 font-mono text-[11px] hover:underline"
                title={f.change === "deleted" ? "Removido" : f.change === "added" ? "Criado" : "Alterado"}
              >
                {f.change === "deleted" ? <CircleSlash className="h-3 w-3" aria-hidden /> : <FileCode2 className="h-3 w-3" aria-hidden />}
                {f.path.split("/").pop()}
              </button>
            ))}
          </div>
        ) : null}
        {view.error ? (
          <p className="mt-2 flex items-start gap-1.5 text-xs text-destructive">
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
            <span>
              <strong>{view.error.title}</strong>
              {view.error.detail ? ` — ${view.error.detail}` : ""}
            </span>
          </p>
        ) : null}
      </div>
    </div>
  );
}
