import { PREVIEW_HEARTBEAT_MS, emptyTurnView, previewPollInterval, reduceTurnEvents, type TurnEvent } from "./build";

const ev = (seq: number, type: TurnEvent["type"], data: Record<string, unknown>): TurnEvent => ({ seq, type, data, at: "2026-12-03T00:00:00Z" });

test("reduz eventos do turn: deltas, passos, arquivos, versão e texto final", () => {
  let v = reduceTurnEvents(emptyTurnView, [
    ev(1, "status", { status: "running", label: "Trabalhando" }),
    ev(2, "assistant_delta", { text: "Vou criar" }),
    ev(3, "tool_call", { tool: "write_file", label: "Montando a página", status: "started" }),
  ]);
  expect(v.statusLabel).toBe("Trabalhando");
  expect(v.steps).toEqual([{ key: "write_file:Montando a página", label: "Montando a página", status: "started" }]);
  v = reduceTurnEvents(v, [
    ev(4, "file_changed", { path: "a.tsx", change: "modified" }),
    ev(5, "file_changed", { path: "a.tsx", change: "modified" }),
    ev(6, "tool_call", { tool: "write_file", label: "Montando a página", status: "finished" }),
    ev(7, "assistant_delta", { text: "Pronto." }),
    ev(8, "version_created", { versionId: "v3", number: 3, summary: "Resumo" }),
    ev(9, "assistant_message", { messageId: "m1", content: "Texto final" }),
    ev(10, "done", { status: "succeeded" }),
  ]);
  expect(v.steps[0].status).toBe("finished");
  expect(v.filesChanged).toEqual([{ path: "a.tsx", change: "modified" }]);
  expect(v.draftText).toBe("Vou criar\n\nPronto.");
  expect(v.finalText).toBe("Texto final");
  expect(v.version).toEqual({ versionId: "v3", number: 3, summary: "Resumo" });
  expect(v.done).toBe(true);
  expect(v.status).toBe("succeeded");
});

test("erro e cancelamento", () => {
  const v = reduceTurnEvents(emptyTurnView, [
    ev(1, "error", { title: "Falhou", detail: "x" }),
    ev(2, "done", { status: "cancelled" }),
  ]);
  expect(v.error).toEqual({ title: "Falhou", detail: "x" });
  expect(v.status).toBe("cancelled");
});

test("deltas seguidos são pedaços do mesmo texto (sem quebrar palavras); narrações separadas viram parágrafos", () => {
  // Caso real do E2E do T6: o agrupamento cortou "faturamento" em dois deltas.
  const v = reduceTurnEvents(emptyTurnView, [
    ev(1, "assistant_delta", { text: "Vou criar o resumo e o fa" }),
    ev(2, "assistant_delta", { text: "turamento por produto." }),
    ev(3, "tool_call", { tool: "add_query", label: "Preparando a consulta", status: "started" }),
    ev(4, "assistant_delta", { text: "Agora monto a página." }),
  ]);
  expect(v.draftText).toBe("Vou criar o resumo e o faturamento por produto.\n\nAgora monto a página.");
});

test("prévia: acompanha a implantação e mantém um batimento enquanto pronta (evita desligar por ociosidade)", () => {
  expect(previewPollInterval({ environment: "dev", status: "deploying" })).toBe(3_000);
  expect(previewPollInterval({ environment: "dev", status: "ready" })).toBe(PREVIEW_HEARTBEAT_MS);
  expect(PREVIEW_HEARTBEAT_MS).toBeLessThan(2 * 60 * 60_000); // menor que VS_PREVIEW_IDLE_HOURS (2 h)
  expect(previewPollInterval({ environment: "dev", status: "stopped" })).toBe(false);
  expect(previewPollInterval(null)).toBe(false);
});
