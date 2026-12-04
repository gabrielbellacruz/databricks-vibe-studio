import { render, screen, within } from "@testing-library/react";
import { JourneyStepper } from "./JourneyStepper";
import { computeJourney } from "@/mocks/journey";

test("marca etapas concluídas, atual e próximas", () => {
  const j = computeJourney({ projectId: "p", state: "in_tech_review", roles: ["maker"], releaseNumber: 1, liveVersionNumber: null, publishedByMe: true });
  render(<JourneyStepper journey={j} />);
  const nav = screen.getByRole("navigation", { name: "Etapas da jornada" });
  const items = within(nav).getAllByRole("listitem");
  expect(items.map((li) => li.dataset.status)).toEqual(["done", "done", "current", "upcoming", "upcoming"]);
  expect(items[2]).toHaveAttribute("aria-current", "step");
  expect(within(items[2]).getByText("3. Revisão técnica")).toBeInTheDocument();
});

test("estado de erro aparece na etapa correta", () => {
  const j = computeJourney({ projectId: "p", state: "staging_failed", roles: ["maker"], releaseNumber: 1, liveVersionNumber: null, publishedByMe: true });
  render(<JourneyStepper journey={j} />);
  const items = screen.getAllByRole("listitem");
  expect(items[3].dataset.status).toBe("error");
  expect(within(items[3]).getAllByText("Precisa de atenção").length).toBeGreaterThan(0);
});
