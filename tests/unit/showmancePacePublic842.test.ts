import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER } from "../../src/domain/ids";
import type { GameEvent } from "../../src/domain/event";
import { chemistryKey } from "../../src/engine/attraction";
import { ATTRACTION_LIFE, SHOWMANCE_PACE } from "../../src/engine/attractionLife";
import { romancePairKey } from "../../src/engine/heartAgainstGame";

/**
 * ORW-842, rebuilt on a CONSTRUCTED state (ORW-1401: the played scan for a season where a pair reaches the public couple stage found none on any of the seeds it tried, after every gameplay change, and cost
 * about 10 minutes). A strong seeded pair (chemistry 0.8, at least the seeded floor) spends the time together a pair measured at: about a quarter of a day per day (the `bars` note in `SHOWMANCE_PACE`), with the room
 * catching on as the weeks go. The engine's own `advanceShowmances` runs each day; the claim: the pair climbs one level at a time to the public couple, never before the earliest public day, within about five weeks,
 * and the house has caught it. The days and the time together are set by hand; the stepping is the engine's. Roles only.
 */
type Live = Record<string, any> & { playedGame?: boolean; active: string[]; dayNumber?: number }; // eslint-disable-line @typescript-eslint/no-explicit-any
type Seam = {
  live: Live;
  seededRels: { showmances: Array<{ a: string; b: string; stage: string }> };
  rel: { edge(a: string, b: string): { affinity: number } };
  advanceShowmances(): unknown[];
  setRecordProviders(p: { events: () => GameEvent[]; hidden: () => [] }): void;
  setShowmancePacingEnabled(on: boolean): void;
};

describe("a strong pair reaches the public couple stage within about five weeks (constructed)", () => {
  it("one level at a time, never before the earliest public day, within 35 days, and the house has caught it", () => {
    const sb = new GameSessionRegistry().sandboxFor("pace-public-842");
    sb.session.createCharacter({ playerName: "The Player", seed: 7 } as never);
    const s = sb.session as unknown as Seam;
    s.live.playedGame = true;
    s.setShowmancePacingEnabled(true);
    const events: GameEvent[] = [];
    s.setRecordProviders({ events: () => events, hidden: () => [] });
    const ids = s.live.active.filter((i) => i !== PLAYER);
    const [a, b, ...others] = ids as [string, string, ...string[]];
    s.seededRels.showmances = [{ a, b, stage: "spark" }];
    s.live.chemistry = { [chemistryKey(a, b)]: 0.8, [chemistryKey(b, a)]: 0.8 };
    s.live.together = {};
    for (const x of s.live.active) for (const y of s.live.active) if (x !== y && x !== PLAYER && y !== PLAYER && s.live.chemistry[chemistryKey(x, y)] === undefined) s.live.chemistry[chemistryKey(x, y)] = 0;
    const watched = (by: string): void => { events.push({ id: `r${events.length}`, ts: events.length, type: "showmance", initiator: a, witnessSet: [a, b], hidden: true, content: "x", baseContent: "x", houseLife: { action: "flirt", seenBy: [by] } } as never); };
    s.live.dayNumber = 1;
    s.advanceShowmances();
    for (let d = 2; d <= 40; d++) {
      if (d === 8) watched(others[0]!); // the first to catch on
      if (d === 14) for (const o of others.slice(0, Math.ceil(others.length * 0.7))) watched(o); // then most of the room
      s.rel.edge(others[0]!, a).affinity = 0.9; // a close ally of one of the pair
      s.live.dayNumber = d;
      const tg = (s.live.together ??= {});
      for (const k of [chemistryKey(a, b), chemistryKey(b, a)]) tg[k] = (tg[k] ?? 0) + 0.25 * ATTRACTION_LIFE.stretchesPerDay; // about a quarter of a day together per day
      s.advanceShowmances();
    }
    const rec = s.live.showmancePace![romancePairKey(a, b)];
    const at = rec.steps.findIndex((x: { to: number }) => x.to === 4);
    expect(at, "the pair reached the public couple").toBeGreaterThanOrEqual(0);
    expect(rec.steps.slice(0, at + 1).map((x: { to: number }) => x.to), "it climbed one level at a time up to the public couple").toEqual([1, 2, 3, 4]);
    expect(rec.steps[at].day, "never before the earliest public day").toBeGreaterThanOrEqual(SHOWMANCE_PACE.publicNotBeforeDay);
    expect(rec.steps[at].day, "within about five weeks").toBeLessThanOrEqual(35);
    expect(rec.steps[at].seenBy.length, "the house has caught it").toBeGreaterThan(0);
  });
});
