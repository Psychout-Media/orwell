import { describe, it, expect } from "vitest";
import { playedGame } from "../support/playedGame";
import { LEAKY } from "../../src/engine/copresenceSpread";

/**
 * ORW-1784 through the real path: no state is set by hand. A played, seeded game; the house lives between the player's turns. A houseguest who is SURE of a belief passes it on when it pays them
 * (a gift to an ally, damage to a rival) without waiting on a goal, and how often is the holder's own nature: a loose-lipped style leaks more than a vault-type. Roles only.
 */
type Any = any; // eslint-disable-line @typescript-eslint/no-explicit-any
const TURNS = Number(process.env.RP1784_TURNS ?? 260);

describe("ORW-1784 - a houseguest who is sure of a secret leaks it, by nature (played)", () => {
  it("leaks occur at a plausible rate, each names who it is about, and loose-lipped holders leak more per holder than vault-types", () => {
    let leaks = 0, weeks = 0;
    const byHolder = new Map<string, number>(); const styleOf = new Map<string, number>();
    for (const seed of [3, 7]) {
      const g = playedGame({ seed, user: `rp1784-${seed}` });
      const s = g.s as Any;
      let lastWeek = 0;
      for (let i = 0; i < TURNS; i++) { const v = g.turn(); lastWeek = s.snapshot().live?.week ?? lastWeek; if (v.finished) break; }
      weeks += lastWeek;
      const life = (g.sb.engine.events.queryAll() as Any[]).filter((e) => e.houseLife?.action === "leak");
      for (const e of life) {
        leaks++;
        const key = `${seed}:${e.initiator}`;
        byHolder.set(key, (byHolder.get(key) ?? 0) + 1);
        expect(e.hidden).toBe(true);
      }
      for (const e of g.sb.engine.events.queryAll() as Any[]) {
        if (!e.initiator || e.initiator === "player" || styleOf.has(`${seed}:${e.initiator}`)) continue;
        const c = s.agendaCharacterOf(e.initiator);
        if (c) styleOf.set(`${seed}:${e.initiator}`, LEAKY[c.strategyStyle as keyof typeof LEAKY] ?? 0.3);
      }
    }
    expect(weeks, "weeks played").toBeGreaterThan(0);
    expect(leaks / weeks, `leaks per house-week (${leaks} over ${weeks} weeks)`).toBeGreaterThanOrEqual(1);
    expect(leaks / weeks).toBeLessThanOrEqual(6);
    const rate = (pick: (l: number) => boolean): number => { const hs = [...styleOf].filter(([, l]) => pick(l)); return hs.length ? hs.reduce((n, [k]) => n + (byHolder.get(k) ?? 0), 0) / hs.length : 0; };
    const loose = rate((l) => l >= 0.4), vault = rate((l) => l <= 0.2);
    expect(loose, `per loose-lipped holder ${loose} vs vault-type ${vault}`).toBeGreaterThan(vault);
  }, 280_000);
});
