import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderApp } from "@/test/utils";
import { applyEvent, resetMock } from "@/mocks/server";
import { ActivityTimeline } from "./JourneySide";

beforeEach(() => resetMock());

function to(projectId: string, ...events: string[]) {
  for (const e of events) expect(applyEvent(projectId, e)).toBe(true);
}

test("revisão técnica: stepper e cartão mostram o status do pedido de revisão", async () => {
  renderApp("/projetos/prj-metas");
  expect(await screen.findByTestId("stage-detail-3")).toHaveTextContent("Verificações automáticas em andamento");
  const card = await screen.findByRole("region", { name: "Publicação da versão 1" });
  expect(within(card).getByTestId("release-step-1")).toHaveTextContent("Revisão técnica");
  expect(within(card).getByRole("link", { name: /Ver o pedido de revisão no GitHub/ })).toHaveAttribute("href", expect.stringContaining("/pull/"));
});

test("ajustes pedidos pela tecnologia: comentário no painel 'Agora' e no cartão", async () => {
  to("prj-metas", "review_changes_requested");
  renderApp("/projetos/prj-metas");
  expect(await screen.findByRole("heading", { name: "A tecnologia pediu ajustes" })).toBeInTheDocument();
  expect(await screen.findByTestId("now-review-comment")).toHaveTextContent("Ajuste o título da página");
  expect(screen.getByTestId("review-comment")).toBeInTheDocument();
  // Depois de ajuste pedido, o destaque é conversar com o assistente.
  const now = screen.getByRole("region", { name: "A tecnologia pediu ajustes" });
  expect(within(now).getByRole("button", { name: /Conversar com o assistente/ }).className).toContain("h-11");
});

test("da revisão ao teste: merge e staging no ar refletem no stepper", async () => {
  to("prj-metas", "feature_pr_merged");
  const { unmount } = renderApp("/projetos/prj-metas");
  expect(await screen.findByTestId("stage-detail-3")).toHaveTextContent("Aprovada pela tecnologia");
  unmount();
  to("prj-metas", "staging_deployed");
  renderApp("/projetos/prj-metas");
  expect(await screen.findByRole("heading", { name: "Aguardando validação do negócio" })).toBeInTheDocument();
  expect(await screen.findByTestId("stage-detail-4")).toHaveTextContent("No ambiente de teste · aguardando aprovação");
});

test("aprovação excepcional de admin: justificativa obrigatória e selo no histórico", async () => {
  // prj-vendas é da área Comercial (você é maker + admin) e foi publicado por você → 'Aprovar' bloqueado.
  to("prj-vendas", "publish_requested", "publish_succeeded", "feature_pr_merged", "staging_deployed");
  const user = userEvent.setup();
  renderApp("/projetos/prj-vendas");
  const now = await screen.findByRole("region", { name: "Aguardando validação do negócio" });
  expect(within(now).getByRole("button", { name: /^Aprovar e publicar/ })).toBeDisabled();
  expect(within(now).getByTestId("disabled-reason-approve")).toHaveTextContent(/aprovação excepcional/);

  await user.click(await within(now).findByRole("button", { name: /Aprovar como exceção/ }));
  const dialog = await screen.findByRole("dialog");
  const confirm = within(dialog).getByRole("button", { name: /Aprovar como exceção/ });
  expect(confirm).toBeDisabled();
  await user.type(within(dialog).getByLabelText(/Justificativa/), "Aprovador do negócio de férias; validado com a diretoria.");
  await user.click(confirm);

  const card = await screen.findByRole("region", { name: "Publicação da versão 1" });
  await waitFor(() => expect(within(card).getByText("Aprovado por admin (exceção)")).toBeInTheDocument());
  expect(within(card).getByText(/validado com a diretoria/)).toBeInTheDocument();
  expect(await screen.findByRole("heading", { name: /Aprovado! Preparando a publicação oficial/ })).toBeInTheDocument();
});

test("sem papel de admin não há aprovação excepcional", async () => {
  // Financeiro: você é maker + business_approver (sem admin). Projeto publicado por você.
  to("prj-despesas", "business_rejected", "publish_requested", "publish_succeeded", "feature_pr_merged", "staging_deployed");
  renderApp("/projetos/prj-despesas");
  const now = await screen.findByRole("region", { name: "Aguardando validação do negócio" });
  expect(within(now).getByRole("button", { name: /^Aprovar e publicar/ })).toBeDisabled();
  expect(within(now).queryByRole("button", { name: /Aprovar como exceção/ })).not.toBeInTheDocument();
});

test("aprovador do negócio aprova e a versão vai ao ar (no ar = etapa 5 concluída)", async () => {
  const user = userEvent.setup();
  renderApp("/projetos/prj-despesas");
  const now = await screen.findByRole("region", { name: "Aguardando validação do negócio" });
  await user.click(within(now).getByRole("button", { name: /Aprovar e publicar/ }));
  await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: /Aprovar e publicar/ }));
  expect(await screen.findByRole("heading", { name: /Aprovado! Preparando a publicação oficial/ })).toBeInTheDocument();
  const card = await screen.findByRole("region", { name: "Publicação da versão 1" });
  await waitFor(() => expect(within(card).getByTestId("release-step-3")).toHaveTextContent("Aprovada pelo negócio"));
});

test("versão no ar e ciclo seguinte: etapa 5 lembra a versão publicada", async () => {
  renderApp("/projetos/prj-caixa");
  expect(await screen.findByTestId("stage-detail-5")).toHaveTextContent("Versão 2 no ar");
  const card = await screen.findByRole("region", { name: "Publicação da versão 2" });
  expect(within(card).getAllByText("No ar").length).toBeGreaterThan(0);
  expect(within(card).getByText(/Publicações anteriores \(1\)/)).toBeInTheDocument();
});

test("alerta de governança na linha do tempo", () => {
  render(
    <ActivityTimeline
      items={[{ id: "1", at: new Date().toISOString(), kind: "governance_alert", title: "Alteração em produção sem aprovação do negócio", actor: "system" }]}
    />,
  );
  const item = screen.getByText("Alteração em produção sem aprovação do negócio").closest("li")!;
  expect(item).toHaveAttribute("data-kind", "governance_alert");
  expect(within(item).getByText(/Alerta de governança/)).toBeInTheDocument();
});

test("falha no ambiente de teste: 'Tentar instalar no teste de novo' volta a instalar", async () => {
  to("prj-metas", "feature_pr_merged", "staging_deploy_failed");
  const user = userEvent.setup();
  renderApp("/projetos/prj-metas");
  const now = await screen.findByRole("region", { name: "Falha ao instalar no ambiente de teste" });
  await user.click(within(now).getByRole("button", { name: /Tentar instalar no teste de novo/ }));
  expect(await screen.findByRole("heading", { name: "Colocando no ambiente de teste" })).toBeInTheDocument();
});

test("avisos não bloqueantes aparecem como faixa informativa, não como erro", async () => {
  renderApp("/projetos/prj-metas");
  const notices = await screen.findByRole("list", { name: "Avisos" });
  const item = within(notices).getByText(/Aguardando a equipe de tecnologia liberar a publicação/).closest("li")!;
  expect(item).toHaveAttribute("role", "status");
  expect(item).toHaveAttribute("data-notice", "deploy_credentials_pending");
  expect(within(screen.getByRole("region", { name: "Em revisão pela tecnologia" })).queryByRole("alert")).not.toBeInTheDocument();
});
