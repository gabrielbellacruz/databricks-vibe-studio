// Cliente tipado gerado a partir de contracts/openapi.yaml (`npm run gen:api` gera schema.d.ts).
// Com VITE_API_MOCK=1 as chamadas são atendidas pelo mock em memória (src/mocks), sem backend.
// O mock é carregado por import dinâmico, então não entra no bundle de produção.
import createClient from "openapi-fetch";
import type { paths } from "./schema";

export const isMock = import.meta.env.VITE_API_MOCK === "1";

// URL absoluta: funciona no navegador e também no ambiente de testes (Request exige URL absoluta).
const baseUrl = typeof window !== "undefined" ? new URL("/api", window.location.origin).toString() : "/api";

export const api = createClient<paths>({
  baseUrl,
  ...(isMock
    ? { fetch: (req: Request) => import("@/mocks/server").then((m) => m.mockFetch(req)) }
    : {}),
});
