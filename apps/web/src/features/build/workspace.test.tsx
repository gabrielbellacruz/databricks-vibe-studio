import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderApp } from "@/test/utils";
import { resetMock } from "@/mocks/server";

// O espaço de construção é carregado sob demanda (React.lazy). Carregamos o módulo antes dos testes
// para que nenhum teste dependa do tempo de import do chunk (em runners lentos isso passava de 1 s).
beforeAll(async () => {
  await import("./BuildWorkspace");
});
beforeEach(() => resetMock());

async function openWorkspace() {
  const user = userEvent.setup();
  renderApp("/projetos/prj-vendas");
  const ws = await screen.findByRole("region", { name: "Espaço de construção" }, { timeout: 10_000 });
  return { user, ws };
}

test("chat: histórico, envio com Enter, passos ao vivo e resposta final com versão", async () => {
  const { user, ws } = await openWorkspace();
  const chat = within(ws).getByRole("region", { name: "Conversa com o assistente" });
  await waitFor(() => expect(within(chat).getByText(/página inicial/)).toBeInTheDocument());

  await user.type(within(chat).getByLabelText("Mensagem para o assistente"), "Adicione um gráfico por região{Enter}");
  await waitFor(() => expect(within(chat).getByText("Adicione um gráfico por região")).toBeInTheDocument(), { timeout: 5000 });
  const live = await within(chat).findByTestId("live-turn");
  expect(within(live).getByRole("button", { name: /Parar/ })).toBeInTheDocument();
  await waitFor(() => expect(within(live).getByText("Montando a página Início")).toBeInTheDocument(), { timeout: 3000 });

  // Ao final, a bolha ao vivo some e a resposta oficial (GET /messages) aparece com o link da versão.
  await waitFor(() => expect(within(chat).queryByTestId("live-turn")).not.toBeInTheDocument(), { timeout: 5000 });
  await waitFor(() => expect(within(chat).getByText(/vendas_por_regiao/)).toBeInTheDocument(), { timeout: 5000 });
  expect(within(chat).getByRole("button", { name: /Versão 3 · ver mudanças/ })).toBeInTheDocument();
}, 15000);

test("chat: assistente indisponível (503) não bloqueia o resto", async () => {
  const { user, ws } = await openWorkspace();
  const chat = within(ws).getByRole("region", { name: "Conversa com o assistente" });
  await within(chat).findByText(/página inicial/);
  await user.type(within(chat).getByLabelText("Mensagem para o assistente"), "teste #indisponivel{Enter}");
  await waitFor(() => expect(within(chat).getByText("Assistente indisponível no momento")).toBeInTheDocument(), { timeout: 5000 });
  // Prévia, arquivos e publicar continuam disponíveis.
  expect(within(ws).getByRole("tab", { name: /Arquivos/ })).toBeEnabled();
  expect(within(ws).getByRole("button", { name: /Enviar para revisão/ })).toBeEnabled();
});

test("prévia pronta mostra iframe e 'Abrir em nova aba'", async () => {
  const { ws } = await openWorkspace();
  await waitFor(() => expect(within(ws).getByTitle("Prévia do app")).toBeInTheDocument(), { timeout: 5000 });
  expect(within(ws).getByRole("link", { name: /Abrir em nova aba/ })).toHaveAttribute("target", "_blank");
  expect(within(ws).getByTestId("preview-status")).toHaveTextContent("Prévia pronta");
});

test("arquivos: árvore, conteúdo, protegido e filtro de alterados", async () => {
  const { user, ws } = await openWorkspace();
  await user.click(within(ws).getByRole("tab", { name: /Arquivos/ }));
  const tree = await within(ws).findByRole("tree", { name: "Arquivos do app" });
  // O arquivo alterado na versão atual abre sozinho.
  expect(await within(ws).findByLabelText("Conteúdo de client/src/pages/Inicio.tsx")).toHaveTextContent("indicadores");
  await user.click(within(tree).getByRole("button", { name: /databricks\.yml/ }));
  await waitFor(() => expect(within(ws).getByText("Controlado pela tecnologia")).toBeInTheDocument(), { timeout: 5000 });
  await user.click(within(ws).getByLabelText(/Só o que mudou/));
  expect(within(tree).queryByRole("button", { name: /databricks\.yml/ })).not.toBeInTheDocument();
  expect(within(tree).getByRole("button", { name: /Inicio\.tsx/ })).toBeInTheDocument();
});

test("histórico: ver mudanças (diff) e voltar para uma versão", async () => {
  const { user, ws } = await openWorkspace();
  await user.click(within(ws).getByRole("tab", { name: /Arquivos/ }));
  await user.click(await within(ws).findByRole("button", { name: /Histórico de versões/ }));
  const v1 = (await within(ws).findByText("Versão 1")).closest("li")!;
  await user.click(within(v1).getByRole("button", { name: "Ver mudanças" }));
  expect(await within(v1).findAllByText("novo")).not.toHaveLength(0);

  const v2 = within(ws).getByText("Versão 2").closest("li")!;
  await user.click(within(v2).getByRole("button", { name: "Ver mudanças" }));
  await user.click(await within(v2).findByRole("button", { name: /client\/src\/pages\/Inicio\.tsx/ }));
  expect(within(v2).getByLabelText("Diferenças")).toHaveTextContent("indicadores");

  await user.click(within(v1).getByRole("button", { name: /Voltar para esta versão/ }));
  const dialog = await screen.findByRole("dialog");
  await user.click(within(dialog).getByRole("button", { name: /Voltar para esta versão/ }));
  await waitFor(() => expect(within(ws).getByText(/Criamos a versão 3 com o conteúdo restaurado/)).toBeInTheDocument(), { timeout: 5000 });
  await waitFor(() => expect(within(ws).getByText("Restaurada a partir da versão 1")).toBeInTheDocument(), { timeout: 5000 });
});

test("dados: escolher tabela no catálogo, ver amostra e salvar (nova versão)", async () => {
  const { user, ws } = await openWorkspace();
  await user.click(within(ws).getByRole("tab", { name: /Dados/ }));
  await user.click(await within(ws).findByRole("button", { name: /Escolher tabelas/ }));
  await user.click(await within(ws).findByRole("button", { name: "main" }));
  await user.click(await within(ws).findByRole("button", { name: "vendas" }));
  await user.click(await within(ws).findByLabelText("pedidos"));
  const chosen = within(ws).getByRole("list", { name: "Tabelas escolhidas" });
  expect(within(chosen).getByText("main.vendas.pedidos")).toBeInTheDocument();

  await user.click(within(chosen).getByRole("button", { name: /Ver detalhes de main.vendas.pedidos/ }));
  await user.click(await within(ws).findByRole("button", { name: /Ver amostra/ }));
  await waitFor(() => expect(within(ws).getByText("Notebook")).toBeInTheDocument(), { timeout: 5000 });

  await user.click(within(ws).getByRole("button", { name: /Salvar dados do app/ }));
  await waitFor(() => expect(within(ws).getByText("Dados salvos")).toBeInTheDocument(), { timeout: 5000 });
});

test("dados: tabela sem permissão mostra o motivo (403 forbidden_data)", async () => {
  const { user, ws } = await openWorkspace();
  await user.click(within(ws).getByRole("tab", { name: /Dados/ }));
  await user.click(await within(ws).findByRole("button", { name: /Escolher tabelas/ }));
  await user.click(await within(ws).findByRole("button", { name: "main" }));
  await user.click(await within(ws).findByRole("button", { name: "rh" }));
  await user.click(await within(ws).findByRole("button", { name: /Ver detalhes de salarios/ }));
  await waitFor(() => expect(within(ws).getByText("Você não tem acesso a esta tabela")).toBeInTheDocument(), { timeout: 5000 });
});

test("painel 'Agora' leva às ações do espaço de construção", async () => {
  const { user, ws } = await openWorkspace();
  const now = screen.getByRole("region", { name: "Construa o seu app" });
  await user.click(within(now).getByRole("button", { name: /Escolher dados/ }));
  expect(within(ws).getByRole("tab", { name: /Dados/ })).toHaveAttribute("aria-selected", "true");
  await user.click(within(now).getByRole("button", { name: /Voltar para uma versão/ }));
  expect(await within(ws).findByRole("button", { name: /Histórico de versões/ })).toHaveAttribute("aria-pressed", "true");
});

test("dados: warehouse sugerido não conta como alteração", async () => {
  const { user, ws } = await openWorkspace();
  await user.click(within(ws).getByRole("tab", { name: /Dados/ }));
  expect(await within(ws).findByLabelText(/SQL Warehouse/)).toHaveValue("wh-001");
  expect(within(ws).getByRole("button", { name: /Salvar dados do app/ })).toBeDisabled();
  expect(within(ws).queryByRole("button", { name: /Desfazer/ })).not.toBeInTheDocument();
});

test("chat: segredo digitado some da conversa e aparece o aviso de sistema", async () => {
  const { user, ws } = await openWorkspace();
  const chat = within(ws).getByRole("region", { name: "Conversa com o assistente" });
  await waitFor(() => expect(within(chat).getByText(/página inicial/)).toBeInTheDocument());
  // Valor montado em tempo de execução para não parecer um segredo real aos scanners do repositório.
  const fakeToken = "da" + "pi" + "0123456789abcdef".repeat(2);
  await user.type(within(chat).getByLabelText("Mensagem para o assistente"), `use o token ${fakeToken}{Enter}`);
  await waitFor(() => expect(within(chat).getByText(/\[segredo removido\]/)).toBeInTheDocument(), { timeout: 5000 });
  await waitFor(() => expect(within(chat).getByText(/Removemos algo que parecia uma senha ou token/)).toBeInTheDocument(), { timeout: 5000 });
  expect(within(chat).queryByText(new RegExp(fakeToken))).not.toBeInTheDocument();
  expect(within(chat).getByLabelText("Mensagem para o assistente")).toHaveValue("");
});
