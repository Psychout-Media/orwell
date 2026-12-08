import { describe, it, expect, beforeAll } from "vitest";
import { SHOWMANCE_PACE } from "../../src/engine/attractionLife";
import { playedGame } from "../support/playedGame";
import { firstSeedWhereSync } from "../support/firstSeedWhere";

/**
 * ORW-736: the showmance slow build, REAL PATH. A whole season is played through the player's levers only, so every romance and every step of its pace is the
 * house's own, played until some pair has climbed two levels. Each turn the test only READS the stage of every seeded showmance. Checked: every pace record
 * belongs to a romance the house started or a seeded one; its steps move one level at a time,
 * up or down; a step up never comes before the level it leaves has had its minimum days; the noticing step names who caught it;
 * no showmance is public before the earliest public day. With pacing off, the same seed played to the moment the first romance began keeps no pace record.
 * The seed is scanned from 21 (ORW-880; seed 21 plays in its old sandbox "ps21"): the first whose season has a pair climb two levels (of seeds 3, 7, 13, 21 measured
 * once, only 21 did, so the scan is slow if 21 ever stops).
 * HEAVY LANE (tests/uat/realPath*, the `real-path` leg): most of a played season, twice up to the first romance. Roles only.
 */
type Pace = { level: number; since: number; steps: Array<{ day: number; from: number; to: number; seenBy: string[] }> };
type Priv = { live: { romances?: Record<string, number>; showmancePace?: Record<string, Pace>; dayNumber?: number }; seededRels: { showmances: Array<{ a: string; b: string; stage: string }> } };

describe("ORW-736 REAL PATH: a showmance builds slowly in a played season", () => {
  let pace: Record<string, Pace> = {};
  let romances: Record<string, number> = {};
  let publicBefore: Array<{ day: number; pair: string }> = [];
  let firstRomanceTurn = -1;
  let seed = 0, user = "";
  let seededPairs: string[] = [];
  beforeAll(() => {
    const found = firstSeedWhereSync((seed, sandbox) => {
      const g = playedGame({ seed, user: sandbox });
      const p = g.s as unknown as Priv;
      const climbedTwo = (): boolean => Object.values(p.live.showmancePace ?? {}).some((r) => r.steps.some((x) => x.to >= 2));
      const early: Array<{ day: number; pair: string }> = [];
      let finished = false, first = -1;
      for (let i = 0; i < 20_000 && !finished && !climbedTwo(); i++) {
        finished = g.turn().finished === true;
        if (first < 0 && Object.keys(p.live.romances ?? {}).length > 0) first = i + 1;
        const day = p.live.dayNumber ?? 1;
        for (const sm of p.seededRels.showmances ?? []) if (sm.stage === "visible" && day < SHOWMANCE_PACE.publicNotBeforeDay) early.push({ day, pair: `${sm.a}|${sm.b}` });
      }
      return climbedTwo() ? { p, early, first } : undefined;
    }, { from: 1, to: 24, hint: [3, 21], sandbox: (s) => (s === 21 ? "ps21" : `ps-${s}`), what: "a pair climbing two levels before the crown" });
    seed = found.seed; user = found.sandbox;
    publicBefore = found.at.early;
    seededPairs = (found.at.p.seededRels.showmances ?? []).map((x) => [x.a, x.b].sort().join("|"));
    firstRomanceTurn = found.at.first;
    pace = found.at.p.live.showmancePace ?? {};
    romances = found.at.p.live.romances ?? {};
  }, 900_000);

  it("pace records belong to romances the house started; steps keep the minimum days; noticing names who caught it; nothing is public early", () => {
    expect(Object.keys(pace).length).toBeGreaterThan(0);
    // a pre-show seeded showmance (0059) runs the same machine whether or not the house record reads it as a romance yet
    for (const pk of Object.keys(pace)) expect(romances[pk] !== undefined || seededPairs.includes(pk.split("|").sort().join("|")), `${pk} is a romance the house started, or a seeded one`).toBe(true);
    const min = SHOWMANCE_PACE.minDays.map((m) => m * (1 - SHOWMANCE_PACE.jitter));
    let climbed = 0;
    for (const [pk, rec] of Object.entries(pace)) {
      rec.steps.forEach((step, i) => {
        // one level at a time, up or down (a pair that cools falls back one step)
        expect(step.from).toBe(i === 0 ? 0 : rec.steps[i - 1]!.to);
        expect(Math.abs(step.to - step.from)).toBe(1);
        if (step.to < step.from) return;
        // a seeded couple's pace starts before the house record reads it as a romance, so only a house-started pair is timed from that day
        const seededPair = seededPairs.includes(pk.split("|").sort().join("|"));
        const entered = i === 0 ? (seededPair ? undefined : romances[pk]) : rec.steps[i - 1]!.day;
        if (entered !== undefined) expect(step.day - entered, "a step up waits that level's minimum").toBeGreaterThanOrEqual(min[step.from]! - 1);
        if (step.to === 2) expect(step.seenBy.length, "the noticing step names who caught it").toBeGreaterThan(0);
        if (step.to === 4) expect(step.day).toBeGreaterThanOrEqual(SHOWMANCE_PACE.publicNotBeforeDay);
      });
      if (rec.steps.some((x) => x.to >= 2)) climbed++;
    }
    expect(climbed, "a pair climbed at least two levels").toBeGreaterThan(0);
    expect(publicBefore).toEqual([]);
  });

  it("pacing off: the same seed, played to the moment the first romance began, keeps no pace record", () => {
    expect(firstRomanceTurn).toBeGreaterThan(0);
    // not as shipped: the control arm, the same seed with this feature off, proves the feature is what makes the difference
    const off = playedGame({ seed, user: user, before: (s) => (s as unknown as { setShowmancePacingEnabled(on: boolean): void }).setShowmancePacingEnabled(false) });
    for (let i = 0; i < firstRomanceTurn + 20; i++) off.turn();
    expect((off.s as unknown as Priv).live.showmancePace).toBeUndefined();
  }, 900_000);

  // ORW-842 / ORW-1401: "a strong pair reaches the public couple stage within about five weeks, never before the earliest public day" is rebuilt on a constructed pair: tests/unit/showmancePacePublic842.test.ts (the played scan found no seed on any gameplay change).
  it.todo("real path: the player's own romance runs the same pace, not attempted: it needs the player's gender facet set in casting and a houseguest drawn to them, which the played driver does not reach (ORW-736)");
});
