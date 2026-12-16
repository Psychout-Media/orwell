import { describe, it, expect } from "vitest";
import { MEASURE_STEPS, playSeason } from "../support/whatFired/player";

/**
 * ORW-1664: the nightly measuring player confides one fixed sentence to a houseguest early in week 1 (once a season), so the phrase echo (ORW-52 slice 2) can come back second-hand and the report can show it across seeds.
 * Roles only. The echo itself is rare: this proves the step is taken, once, and that a measuring season keeps playing after it.
 */
describe("ORW-1664: the nightly player confides a fixed sentence", () => {
  it("is a named measuring step", () => {
    expect(MEASURE_STEPS).toContain("confide-sentence");
  });

  it("REAL PATH: a measuring season takes the step exactly once, early, and a plain season never does", async () => {
    const m = await playSeason({ user: "wf-3", seed: 3, maxMessages: 400, measureMore: true });
    expect(m.steps?.["confide-sentence"], "taken once").toBe(1);
    const plain = await playSeason({ user: "wf-3p", seed: 3, maxMessages: 400 });
    expect(plain.steps?.["confide-sentence"], "a run that is not measuring draws exactly what it did before").toBeUndefined();
  }, 600_000);
});
