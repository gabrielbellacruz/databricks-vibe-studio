// Rótulos das 5 etapas para listas/cartões (o detalhe vem sempre do GET /journey).
// Mantido igual a contracts/state-machine.json#stages (teste em stages.test.ts garante).
export const STAGE_LABELS: Record<number, string> = {
  1: "Começar",
  2: "Construir",
  3: "Revisão técnica",
  4: "Validação do negócio",
  5: "No ar",
};
