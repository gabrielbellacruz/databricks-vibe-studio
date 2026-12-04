import { render } from "@testing-library/react";
import { QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, useLocation, useRoutes } from "react-router-dom";
import { makeQueryClient, routes } from "@/App";

// Nos testes usamos MemoryRouter + useRoutes (o data router do RR6 cria Request com AbortSignal do jsdom,
// incompatível com o Request nativo do Node). As rotas são as mesmas do app.
const location = { pathname: "" };

function Routes() {
  location.pathname = useLocation().pathname;
  return useRoutes(routes);
}

export function renderApp(path: string) {
  const qc = makeQueryClient();
  qc.setDefaultOptions({ queries: { retry: false, refetchInterval: false, refetchOnWindowFocus: false } });
  const utils = render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <Routes />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { ...utils, location, qc };
}
