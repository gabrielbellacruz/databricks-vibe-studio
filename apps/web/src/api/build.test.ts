import { emptyTurnView, reduceTurnEvents, type TurnEvent } from "./build";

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
