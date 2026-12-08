import { readdirSync, readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { resolvePending } from "../../features/support/answerPending";
import type { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { GameSessionRegistry } from "../../src/composition/registry";
import { advancePremiere } from "../support/premiereAdvance";

/** ORW-1262 (TC-0.3) and ORW-1266 (TC-0.7): the written private-talk rule and premiere order, held to the build. */
const read = (p: string): string => readFileSync(p, "utf8");

describe("the private-talk rule is written down", () => {
  const record = read("docs/decisions/0023-turn-contract-propose-dispose-tell.md");
  it("no longer waits on a confirmation, and says there is no lock", () => {
    expect(record).not.toMatch(/for the second product owner to confirm/i);
    expect(record).toContain("**No lock on private talks.**");
  });
  it("is cited by the code that runs the talk", () => {
    expect(read("src/adapters/engine/GameSessionAdapter.ts")).toMatch(/a private talk has no lock \(decision record 0023/);
  });
});

describe("one premiere order", () => {
  it("is written in exactly one decision record", () => {
    const holders = readdirSync("docs/decisions").filter((f) => /^#+ Premiere order$/m.test(read(`docs/decisions/${f}`)));
    expect(holders).toEqual(["0025-the-premiere-order.md"]);
  });

  it("is the order a played premiere takes: entrances, toast, close, beds", () => {
    const s = new GameSessionRegistry().sandboxFor("order1266").session as GameSessionAdapter;
    s.setPremiereEntrancesEnabled(true);
    s.setBedRushEnabled(true);
    s.createCharacter({ playerName: "The Player", seed: 7 });
    s.noteMessage({ messageId: "m1" });
    const live = (s as unknown as { live: { premiereEntrance: { stage: string }; beds?: { owner: Record<string, string> } } }).live;
    const log: string[] = [];
    const note = (): void => {
      for (const step of [live.premiereEntrance.stage, ...(Object.keys(live.beds?.owner ?? {}).length ? ["beds"] : [])]) if (!log.includes(step)) log.push(step);
    };
    for (let i = 0; i < 90 && !log.includes("beds"); i++) {
      note();
      const v = advancePremiere(s);
      if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req));
      note();
    }
    expect(log).toEqual(["entrances", "toast", "done", "beds"]);
  });
});
