import sm from "../../../../../contracts/state-machine.json";
import { STAGE_LABELS } from "./stages";

test("rótulos das etapas seguem contracts/state-machine.json", () => {
  for (const s of sm.stages) expect(STAGE_LABELS[s.number]).toBe(s.label);
  expect(Object.keys(STAGE_LABELS)).toHaveLength(sm.stages.length);
});
