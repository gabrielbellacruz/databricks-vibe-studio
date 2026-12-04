import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderApp } from "@/test/utils";
import { resetMock } from "@/mocks/server";
import { ApiError } from "@/api/errors";
import { mapMemberErrors, validateMembers } from "./AreaMembersPage";

beforeEach(() => resetMock());

test("validações locais e mapeamento de 422", () => {
  expect(validateMembers([{ email: "a@b.com", roles: ["maker"] }]).general).toMatch(/pelo menos uma pessoa que administra/);
  const v = validateMembers([
    { email: "a@b.com", roles: ["admin"] },
    { email: "A@b.com", roles: ["maker"] },
    { email: "x@y.com", roles: [] },
    { email: "ruim", roles: ["maker"] },
  ]);
  expect(v.general).toBeUndefined();
  expect(v.rows).toEqual({ 1: "Esta pessoa já está na lista.", 2: "Marque pelo menos um papel.", 3: "E-mail inválido." });
  const err = new ApiError(422, { title: "Dados inválidos", code: "validation_error", status: 422, errors: [{ field: "items.2.email", message: "value is not a valid email address" }] });
  expect(mapMemberErrors(err).rows).toEqual({ 2: "E-mail inválido." });
  const general = new ApiError(422, { title: "Dados inválidos", code: "validation_error", status: 422, errors: [{ field: "items", message: "A área precisa de pelo menos um administrador." }] });
  expect(mapMemberErrors(general).general).toMatch(/administrador/);
});

test("admin vê o link, adiciona aprovador do negócio e salva a lista inteira", async () => {
  const user = userEvent.setup();
  renderApp("/areas/area-comercial");
  await user.click(await screen.findByRole("link", { name: /Pessoas da área/ }));
  expect(await screen.findByRole("heading", { name: /Pessoas da área/ })).toBeInTheDocument();
  await screen.findByTestId("member-carla.mendes@empresa.com");

  const add = screen.getByRole("form", { name: "Adicionar pessoa" });
  await user.type(within(add).getByLabelText("E-mail"), "Bruno.Lima@empresa.com");
  await user.type(within(add).getByLabelText("Nome (opcional)"), "Bruno Lima");
  await user.click(within(add).getByLabelText("Cria apps")); // desmarca o padrão
  await user.click(within(add).getByLabelText("Aprova (negócio)"));
  await user.click(within(add).getByRole("button", { name: /Adicionar à lista/ }));

  const row = await screen.findByTestId("member-bruno.lima@empresa.com");
  expect(within(row).getByLabelText("Aprova (negócio): bruno.lima@empresa.com")).toBeChecked();
  await user.click(screen.getByRole("button", { name: /Salvar alterações/ }));
  expect(await screen.findByText("Pessoas atualizadas")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /Salvar alterações/ })).toBeDisabled();
});

test("não deixa salvar sem ninguém administrando e avisa ao tirar o próprio admin", async () => {
  const user = userEvent.setup();
  renderApp("/areas/area-comercial/pessoas");
  const row = await screen.findByTestId("member-carla.mendes@empresa.com");
  await user.click(within(row).getByLabelText("Administra: carla.mendes@empresa.com"));
  expect(screen.getByText(/precisa de pelo menos uma pessoa que administra/)).toBeInTheDocument();
  expect(screen.getByText(/Você vai deixar de administrar esta área/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /Salvar alterações/ })).toBeDisabled();
  await user.click(screen.getByRole("button", { name: /Desfazer/ }));
  expect(within(screen.getByTestId("member-carla.mendes@empresa.com")).getByLabelText("Administra: carla.mendes@empresa.com")).toBeChecked();
});

test("quem não administra a área não gerencia pessoas", async () => {
  renderApp("/areas/area-financeiro");
  await screen.findByRole("heading", { name: "Financeiro" });
  expect(screen.queryByRole("link", { name: /Pessoas da área/ })).not.toBeInTheDocument();
});

test("acesso direto sem ser admin mostra o aviso", async () => {
  renderApp("/areas/area-financeiro/pessoas");
  expect(await screen.findByText(/Somente quem administra a área pode gerenciar as pessoas/)).toBeInTheDocument();
});
