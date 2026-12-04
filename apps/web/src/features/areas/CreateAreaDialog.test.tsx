import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderApp } from "@/test/utils";
import { resetMock } from "@/mocks/server";
import { api } from "@/api/client";
import { hostError, isOtherWorkspace, normalizeHost, normalizeTeam, teamError, warehouseError } from "./CreateAreaDialog";

beforeEach(() => resetMock());

test("normalizeHost/hostError", () => {
  expect(normalizeHost("dbc-1.cloud.databricks.com/")).toBe("https://dbc-1.cloud.databricks.com");
  expect(normalizeHost(" https://x.cloud.databricks.com ")).toBe("https://x.cloud.databricks.com");
  expect(hostError("")).toBeUndefined();
  expect(hostError("dbc-1.cloud.databricks.com")).toBeUndefined();
  expect(hostError("http://dbc-1.cloud.databricks.com")).toMatch(/endereço/);
  expect(hostError("não é host")).toMatch(/endereço/);
  expect(normalizeTeam("minha-org/time-ti")).toBe("@minha-org/time-ti");
  expect(teamError("@minha-org/time-ti")).toBeUndefined();
  expect(teamError("@usuario")).toBeUndefined();
  expect(teamError("@org/time/extra")).toMatch(/formato/);
  expect(isOtherWorkspace("demo.cloud.databricks.com/", "https://demo.cloud.databricks.com")).toBe(false);
  expect(isOtherWorkspace("dbc-stg.cloud.databricks.com", "https://demo.cloud.databricks.com")).toBe(true);
  expect(isOtherWorkspace("", "https://demo.cloud.databricks.com")).toBe(false);
  expect(warehouseError("", true)).toMatch(/Obrigatório/);
  expect(warehouseError("", false)).toBeUndefined();
  expect(warehouseError("abc 123", false)).toMatch(/ID do SQL Warehouse/);
});

test("nova área envia workspaces de teste e oficial (opções avançadas)", async () => {
  const user = userEvent.setup();
  renderApp("/");
  await user.click(await screen.findByRole("button", { name: /Nova área/ }));
  const dialog = await screen.findByRole("dialog");
  await user.type(within(dialog).getByLabelText("Nome da área"), "Recursos Humanos");
  await user.type(within(dialog).getByLabelText("Organização no GitHub"), "empresa-rh");
  await user.click(within(dialog).getByText("Opções avançadas"));
  await user.type(within(dialog).getByLabelText("Workspace de teste"), "dbc-stg.cloud.databricks.com");
  await user.type(within(dialog).getByLabelText("Workspace oficial"), "http://inseguro");
  expect(within(dialog).getByText(/Informe o endereço do workspace/)).toBeInTheDocument();
  expect(within(dialog).getByRole("button", { name: /Criar área/ })).toBeDisabled();
  await user.clear(within(dialog).getByLabelText("Workspace oficial"));
  await user.type(within(dialog).getByLabelText("Workspace oficial"), "https://dbc-prd.cloud.databricks.com");
  await user.type(within(dialog).getByLabelText("Time de revisão técnica (GitHub)"), "empresa-rh/time-ti");
  // Workspaces diferentes do da plataforma: o warehouse de cada um passa a ser obrigatório.
  expect(within(dialog).getAllByText(/Obrigatório quando o workspace é diferente/)).toHaveLength(2);
  expect(within(dialog).getByRole("button", { name: /Criar área/ })).toBeDisabled();
  await user.type(within(dialog).getByLabelText("Warehouse do ambiente de teste"), "a1b2c3d4e5f6a7b8");
  await user.type(within(dialog).getByLabelText("Warehouse do ambiente oficial"), "f0e1d2c3b4a59687");
  await user.click(within(dialog).getByRole("button", { name: /Criar área/ }));

  expect(await screen.findByRole("heading", { name: "Recursos Humanos" })).toBeInTheDocument();
  const { data } = await api.GET("/areas");
  const area = data!.items.find((a) => a.slug === "recursos-humanos")!;
  expect(area.stagingWorkspaceHost).toBe("https://dbc-stg.cloud.databricks.com");
  expect(area.prodWorkspaceHost).toBe("https://dbc-prd.cloud.databricks.com");
  expect(area.techReviewTeam).toBe("@empresa-rh/time-ti");
  expect(area.stagingWarehouseId).toBe("a1b2c3d4e5f6a7b8");
  expect(area.prodWarehouseId).toBe("f0e1d2c3b4a59687");
});

test("422 do time de revisão abre as opções avançadas e mostra o erro no campo", async () => {
  const user = userEvent.setup();
  renderApp("/");
  await user.click(await screen.findByRole("button", { name: /Nova área/ }));
  const dialog = await screen.findByRole("dialog");
  await user.type(within(dialog).getByLabelText("Nome da área"), "Jurídico");
  await user.type(within(dialog).getByLabelText("Organização no GitHub"), "org-sem-time");
  await user.click(within(dialog).getByRole("button", { name: /Criar área/ }));
  expect(await within(dialog).findByText(/Informe o time de revisão técnica/)).toBeVisible();
  expect(within(dialog).getByLabelText("Time de revisão técnica (GitHub)")).toBeVisible();
});

test("workspace igual ao da plataforma não exige warehouse", async () => {
  const user = userEvent.setup();
  renderApp("/");
  await user.click(await screen.findByRole("button", { name: /Nova área/ }));
  const dialog = await screen.findByRole("dialog");
  await user.type(within(dialog).getByLabelText("Nome da área"), "Logística");
  await user.type(within(dialog).getByLabelText("Organização no GitHub"), "empresa-log");
  await user.click(within(dialog).getByText("Opções avançadas"));
  await user.type(within(dialog).getByLabelText("Workspace de teste"), "demo.cloud.databricks.com");
  expect(within(dialog).queryByText(/Obrigatório quando o workspace é diferente/)).not.toBeInTheDocument();
  expect(within(dialog).getByRole("button", { name: /Criar área/ })).toBeEnabled();
});

test("avisos da criação (warnings) aparecem em amarelo no campo, sem bloquear", async () => {
  const user = userEvent.setup();
  const { location } = renderApp("/");
  await user.click(await screen.findByRole("button", { name: /Nova área/ }));
  const dialog = await screen.findByRole("dialog");
  await user.type(within(dialog).getByLabelText("Nome da área"), "Marketing");
  await user.type(within(dialog).getByLabelText("Organização no GitHub"), "empresa-mkt");
  await user.click(within(dialog).getByText("Opções avançadas"));
  await user.type(within(dialog).getByLabelText("Workspace de teste"), "nao-verificado.cloud.databricks.com");
  await user.type(within(dialog).getByLabelText("Warehouse do ambiente de teste"), "a1b2c3d4e5f6a7b8");
  await user.click(within(dialog).getByRole("button", { name: /Criar área/ }));

  // A área foi criada: o diálogo continua aberto para mostrar o aviso no campo.
  expect(await within(dialog).findByText("Área criada")).toBeInTheDocument();
  const warn = dialog.querySelector('[data-warning-for="area-staging-host"]');
  expect(warn).toHaveTextContent("Não conseguimos verificar esse endereço");
  expect(within(dialog).getByLabelText("Workspace de teste")).toBeDisabled();
  expect(within(dialog).queryByRole("button", { name: /Criar área/ })).not.toBeInTheDocument();
  await user.click(within(dialog).getByRole("button", { name: "Ir para a área" }));
  expect(await screen.findByRole("heading", { name: "Marketing" })).toBeInTheDocument();
  expect(location.pathname).toMatch(/^\/areas\//);
});

test("buildAreaPatch: só o que mudou; vazio em opcional = null; host vazio volta ao da plataforma", async () => {
  const { buildAreaPatch } = await import("./CreateAreaDialog");
  const area = {
    id: "a", name: "Comercial", slug: "comercial", githubOwner: "org", createdAt: "2026-01-01T00:00:00Z",
    description: "Vendas", defaultCatalog: "main", stagingWorkspaceHost: "https://dbc-stg.cloud.databricks.com", stagingWarehouseId: "abcd1234",
  };
  const form = { name: "Comercial", description: "Vendas", catalog: "main", schema: "", stagingHost: "https://dbc-stg.cloud.databricks.com", prodHost: "", stagingWh: "abcd1234", prodWh: "", techTeam: "" };
  expect(buildAreaPatch(area, form, "https://demo.cloud.databricks.com").body).toEqual({});
  expect(buildAreaPatch(area, { ...form, catalog: "", techTeam: "org/ti" }).body).toEqual({ defaultCatalog: null, techReviewTeam: "@org/ti" });
  expect(buildAreaPatch(area, { ...form, stagingHost: "" }, "https://demo.cloud.databricks.com").body).toEqual({ stagingWorkspaceHost: "https://demo.cloud.databricks.com" });
  expect(buildAreaPatch(area, { ...form, stagingHost: "" }, undefined).error).toMatch(/workspace da plataforma/);
});

test("Configurações da área: admin edita, PATCH só com o que mudou, 422 e aviso no campo", async () => {
  const user = userEvent.setup();
  renderApp("/areas/area-comercial");
  await user.click(await screen.findByRole("button", { name: /Configurações da área/ }));
  const dialog = await screen.findByRole("dialog", { name: "Configurações da área" });
  expect(within(dialog).getByLabelText("Nome da área")).toHaveValue("Comercial");
  expect(within(dialog).getByLabelText("Identificador")).toHaveAttribute("readonly");
  expect(within(dialog).getByRole("button", { name: /Salvar alterações/ })).toBeDisabled(); // sem mudanças

  await user.click(within(dialog).getByText("Opções avançadas"));
  await user.type(within(dialog).getByLabelText("Workspace de teste"), "nao-verificado.cloud.databricks.com");
  await user.type(within(dialog).getByLabelText("Warehouse do ambiente de teste"), "a1b2c3d4e5f6a7b8");
  await user.click(within(dialog).getByRole("button", { name: /Salvar alterações/ }));
  expect(await within(dialog).findByText("Configurações salvas")).toBeInTheDocument();
  expect(dialog.querySelector('[data-warning-for="area-staging-host"]')).toHaveTextContent("Não conseguimos verificar");
  await user.click(within(dialog).getByRole("button", { name: "Concluir" }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

test("Configurações da área: só para admin", async () => {
  renderApp("/areas/area-financeiro");
  await screen.findByRole("heading", { name: "Financeiro" });
  expect(screen.queryByRole("button", { name: /Configurações da área/ })).not.toBeInTheDocument();
});

test("Zona de perigo: excluir exige digitar o identificador; área com projetos dá 409", async () => {
  const user = userEvent.setup();
  renderApp("/areas/area-comercial");
  await user.click(await screen.findByRole("button", { name: /Configurações da área/ }));
  const dialog = await screen.findByRole("dialog", { name: "Configurações da área" });
  await user.click(within(dialog).getByText("Zona de perigo"));
  const del = within(dialog).getByRole("button", { name: /Excluir área/ });
  expect(del).toBeDisabled();
  await user.type(within(dialog).getByLabelText(/digite o identificador/), "comercial");
  await user.click(del);
  expect(await within(dialog).findByText("A área ainda tem projetos ativos")).toBeInTheDocument();
});

test("Zona de perigo: área vazia é excluída e volta ao início", async () => {
  const user = userEvent.setup();
  renderApp("/");
  // cria uma área vazia
  await user.click(await screen.findByRole("button", { name: /Nova área/ }));
  const d1 = await screen.findByRole("dialog");
  await user.type(within(d1).getByLabelText("Nome da área"), "Temporária");
  await user.type(within(d1).getByLabelText("Organização no GitHub"), "empresa-tmp");
  await user.click(within(d1).getByRole("button", { name: /Criar área/ }));
  await screen.findByRole("heading", { name: "Temporária" });
  await user.click(await screen.findByRole("button", { name: /Configurações da área/ }));
  const d2 = await screen.findByRole("dialog", { name: "Configurações da área" });
  await user.click(within(d2).getByText("Zona de perigo"));
  await user.type(within(d2).getByLabelText(/digite o identificador/), "temporaria");
  await user.click(within(d2).getByRole("button", { name: /Excluir área/ }));
  expect(await screen.findByRole("heading", { name: /O que vamos construir hoje/ })).toBeInTheDocument();
  await waitFor(() => expect(screen.queryByRole("link", { name: "Abrir área Temporária" })).not.toBeInTheDocument());
});
