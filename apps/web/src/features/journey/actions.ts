import type { ActionId, Journey, JourneyAction } from "@/api/types";

/** Ações que mudam a jornada (tratadas no painel "Agora"). */
export const JOURNEY_ACTIONS: ActionId[] = ["publish", "approve", "reject", "retry_setup", "retry_promotion", "retry_staging", "sync"];
/** Ações do espaço de construção (chat, dados, prévia, versões) — implementadas no workspace (T9). */
export const WORKSPACE_ACTIONS: ActionId[] = ["send_message", "select_data", "refresh_preview", "restore_version"];

const PRIMARY_PRIORITY: ActionId[] = ["approve", "publish", "retry_setup", "retry_promotion", "retry_staging", "send_message"];
/** Estados em que é preciso corrigir algo antes de reenviar: o destaque vai para a conversa. */
const FIX_FIRST = new Set(["changes_requested", "staging_failed"]);

/**
 * Escolhe a ação principal (destaque) do momento atual.
 * - Aprovar, quando habilitado para quem vê, é sempre o destaque.
 * - Quando a vez é de outra pessoa ou do sistema, nada fica em destaque (evita reenviar sem mudanças).
 * - Depois de ajuste pedido ou falha no teste, o destaque é conversar com o assistente.
 * - Exceção: falha no teste por credencial pendente (notice deploy_credentials_pending) depende da TI,
 *   não do código — o destaque é tentar instalar de novo.
 */
export function primaryAction(
  journey: Pick<Journey, "actions" | "waitingOn" | "state"> & Partial<Pick<Journey, "notices">>,
): JourneyAction | undefined {
  const { actions } = journey;
  const approve = actions.find((a) => a.id === "approve" && a.enabled);
  if (approve) return approve;
  if (journey.waitingOn !== "user") return undefined;
  if (journey.state === "staging_failed" && journey.notices?.some((n) => n.kind === "deploy_credentials_pending")) {
    const retry = actions.find((a) => a.id === "retry_staging");
    if (retry) return retry;
  }
  if (FIX_FIRST.has(journey.state)) {
    const chat = actions.find((a) => a.id === "send_message");
    if (chat) return chat;
  }
  for (const id of PRIMARY_PRIORITY) {
    const a = actions.find((x) => x.id === id);
    if (a) return a;
  }
  return undefined;
}

export const WAITING_LABEL: Record<Journey["waitingOn"], string> = {
  user: "É a sua vez",
  system: "Estamos trabalhando nisso",
  tech_reviewer: "Aguardando a equipe de tecnologia",
  business_approver: "Aguardando a validação do negócio",
  none: "Tudo certo",
};
