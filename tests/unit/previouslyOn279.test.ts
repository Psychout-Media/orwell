import { describe, it, expect, afterEach } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { resolvePending } from "../../features/support/answerPending";
import { previouslyOnBlock, previouslyOnEnabled, PREVIOUSLY_ON_MAX_CHARS, PREVIOUSLY_ON_WEEKS } from "../../src/engine/previouslyOn";
import type { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";

/**
 * ORW-279 slice 2 (the previously-on recap, ships OFF): at re-entry the narrator is handed the public result of each recent completed week, only when the flag is on. Roles only.
 */
const wk = (week: number) => ({ week, hoh: "Role A", nominees: ["Role B", "Role C"], vetoHolder: "Role B", vetoUsed: true, evicted: "Role C" });

describe("ORW-279: the previously-on block", () => {
  afterEach(() => { delete process.env.ORWELL_PREVIOUSLY_ON; });

  it("is a plain line per recent week, bounded, and absent with no completed week", () => {
    expect(previouslyOnBlock([])).toBeUndefined();
    const b = previouslyOnBlock([1, 2, 3, 4, 5, 6].map(wk))!;
    expect(b).toContain("Week 6:");
    expect(b).not.toContain("Week 2:"); // only the most recent weeks
    expect(b.match(/- Week/g)!.length).toBe(PREVIOUSLY_ON_WEEKS);
    expect(b.length).toBeLessThanOrEqual(PREVIOUSLY_ON_MAX_CHARS);
    expect(b).toContain("Role C went home");
  });
  it("ships off", () => {
    expect(previouslyOnEnabled({})).toBe(false);
    expect(previouslyOnEnabled({ ORWELL_PREVIOUSLY_ON: "1" })).toBe(true);
  });

  function played(): GameSessionAdapter {
    const s = new GameSessionRegistry().sandboxFor(`prev-${Math.random()}`).session as GameSessionAdapter;
    s.createCharacter({ playerName: "P", seed: 5 });
    for (let i = 0; i < 400 && !((s as unknown as { live: { weekDigests?: unknown[] } }).live.weekDigests?.length); i++) { const v = s.advanceGame(); if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req)); }
    expect((s as unknown as { live: { weekDigests?: unknown[] } }).live.weekDigests?.length, "positive control: a week completed").toBeGreaterThan(0);
    return s;
  }
  it("re-entry carries it only when the flag is on, and no other moment does", () => {
    const s = played();
    expect(s.getMomentPrompt({ moment: "re-entry" }).systemPrompt).not.toContain("PREVIOUSLY");
    process.env.ORWELL_PREVIOUSLY_ON = "1";
    const on = s.getMomentPrompt({ moment: "re-entry" }).systemPrompt;
    expect(on).toContain("PREVIOUSLY");
    expect(on).toContain("Week 1:");
    expect(s.getMomentPrompt({}).systemPrompt).not.toContain("PREVIOUSLY (the public result");
  });
});
