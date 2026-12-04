import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderApp } from "@/test/utils";
import { resetMock } from "@/mocks/server";

beforeEach(() => resetMock());

test("início → área → novo projeto → página do projeto em 'Preparando'", async () => {
  const user = userEvent.setup();
  const { location } = renderApp("/");
  await user.click(await screen.findByRole("link", { name: "Abrir área Comercial" }));
  expect(await screen.findByRole("heading", { name: "Comercial" })).toBeInTheDocument();
  expect(await screen.findByRole("link", { name: "Abrir projeto Painel de Vendas" })).toBeInTheDocument();

  await user.click(screen.getAllByRole("link", { name: /Novo projeto/ })[0]);
  await user.type(await screen.findByLabelText("Nome do app"), "Análise de Clientes");
  await user.type(screen.getByLabelText("Qual é a ideia?"), "Ver clientes por segmento");
  await screen.findByRole("radio", { name: /App de dados padrão/ });
  await user.click(screen.getByRole("button", { name: /Criar projeto/ }));

  expect(await screen.findByRole("heading", { name: "Preparando seu projeto" })).toBeInTheDocument();
  expect(location.pathname).toMatch(/^\/projetos\/prj-/);
  const steps = screen.getAllByRole("listitem").filter((li) => li.dataset.status);
  expect(steps[0].dataset.status).toBe("current");
  expect(await screen.findByRole("progressbar")).toBeInTheDocument();
});

test("slug derivado do nome aparece nas opções avançadas", async () => {
  const user = userEvent.setup();
  renderApp("/areas/area-comercial/novo-projeto");
  await user.type(await screen.findByLabelText("Nome do app"), "Painel de Ações 2026");
  expect(screen.getByLabelText("Identificador do projeto")).toHaveValue("painel-de-acoes-2026");
});

test("construir → enviar para revisão muda para 'Enviando para revisão'", async () => {
  const user = userEvent.setup();
  renderApp("/projetos/prj-vendas");
  expect(await screen.findByRole("heading", { name: "Construa o seu app" })).toBeInTheDocument();
  expect(screen.getByText("Próximos passos")).toBeInTheDocument();
  const now = screen.getByRole("region", { name: "Construa o seu app" });
  await user.click(within(now).getByRole("button", { name: /Enviar para revisão/ }));
  const dialog = await screen.findByRole("dialog");
  await user.click(within(dialog).getByRole("button", { name: /Enviar para revisão/ }));
  expect(await screen.findByRole("heading", { name: "Enviando para revisão" })).toBeInTheDocument();
});

test("validação do negócio: aprovador vê Aprovar e publicar e pedir ajustes exige comentário", async () => {
  const user = userEvent.setup();
  renderApp("/projetos/prj-despesas");
  expect(await screen.findByRole("heading", { name: "Aguardando validação do negócio" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /Aprovar e publicar/ })).toBeEnabled();
  await user.click(screen.getByRole("button", { name: /Pedir ajustes/ }));
  const dialog = await screen.findByRole("dialog");
  const send = within(dialog).getByRole("button", { name: /Enviar pedido de ajustes/ });
  expect(send).toBeDisabled();
  await user.type(within(dialog).getByLabelText("O que precisa ser ajustado?"), "Faltou o filtro por centro de custo");
  await user.click(send);
  await waitFor(() => expect(screen.getByRole("heading", { name: "Construa o seu app" })).toBeInTheDocument());
});

test("falha na preparação mostra o erro e 'Tentar novamente'", async () => {
  renderApp("/projetos/prj-fornecedores");
  expect(await screen.findByRole("heading", { name: "Não conseguimos preparar o projeto" })).toBeInTheDocument();
  expect(screen.getByRole("alert")).toHaveTextContent("já existe um repositório");
  expect(screen.getByRole("button", { name: /Tentar novamente/ })).toBeEnabled();
});

test("rota desconhecida mostra página não encontrada", async () => {
  renderApp("/nao-existe");
  expect(await screen.findByText("Página não encontrada")).toBeInTheDocument();
});

test("plano Free: 422 de visibilidade abre as opções avançadas e mostra o erro no campo", async () => {
  const user = userEvent.setup();
  renderApp("/areas/area-financeiro/novo-projeto");
  await user.type(await screen.findByLabelText("Nome do app"), "Contas a Pagar");
  await screen.findByRole("radio", { name: /App de dados padrão/ });
  await user.click(screen.getByText("Opções avançadas"));
  await user.selectOptions(screen.getByLabelText("Visibilidade do repositório"), "private");
  await user.click(screen.getByText("Opções avançadas")); // fecha
  await user.click(screen.getByRole("button", { name: /Criar projeto/ }));
  expect(await screen.findByText(/Plano Free: escolha Público/)).toBeVisible();
});

test("identificador de projeto repetido (409 slug_taken, sem field) abre as opções avançadas e marca o campo", async () => {
  const user = userEvent.setup();
  renderApp("/areas/area-comercial/novo-projeto");
  await user.type(await screen.findByLabelText("Nome do app"), "Painel de Vendas"); // slug "painel-de-vendas"
  await screen.findByRole("radio", { name: /App de dados padrão/ });
  await user.click(screen.getByText("Opções avançadas"));
  await user.clear(screen.getByLabelText("Identificador do projeto"));
  await user.type(screen.getByLabelText("Identificador do projeto"), "painel-vendas"); // já existe no mock
  await user.click(screen.getByText("Opções avançadas")); // fecha a seção
  await user.click(screen.getByRole("button", { name: /Criar projeto/ }));
  expect(await screen.findByText(/Já existe um projeto com o identificador "painel-vendas"/, { selector: "p.text-xs" })).toBeVisible();
});
