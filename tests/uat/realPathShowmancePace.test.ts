import { describe, it, expect, beforeAll } from "vitest";
import { SHOWMANCE_PACE } from "../../src/engine/attractionLife";
import { playedGame } from "../support/playedGame";
import { PLAYER } from "../../src/domain/ids";
import { firstSeedWhereSync } from "../support/firstSeedWhere";

/**
 * ORW-736: the showmance slow build, REAL PATH. A whole season is played through the player's levers only, so every romance and every step of its pace is the
 * house's own, played until some pair has climbed two levels. Each turn the test only READS the stage of every seeded showmance. Checked: every pace record
 * belongs to a romance the house started or a seeded one; its steps move one level at a time,
 * up or down; a step up never comes before the level it leaves has had its minimum days; the noticing step names who caught it;
 * no showmance is public before the earliest public day. With pacing off, the same seed played to the moment the first romance began keeps no pace record.
 * The seed is scanned (ORW-880) over 1..24, trying the hints 4, 12 and 8 first (re-hinted ORW-1677: the HOH letter held until the visit moved the seasons, so 7 and 9 stopped qualifying and the scan spent 15 minutes; re-hinted ORW-1620: the ask-around change moved the seasons and the old hints 3 and 21 stopped qualifying, so CI spent about nine minutes finding these in its seed rescue). The first seed whose season has a pair climb two levels wins; seed 21 still plays in its old sandbox "ps21". If the hints stop qualifying the scan is slow, not wrong.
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
    }, { from: 1, to: 24, hint: [4, 12, 8], sandbox: (s) => (s === 21 ? "ps21" : `ps-${s}`), what: "a pair climbing two levels before the crown" });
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

  // ORW-842 / ORW-1401: "a strong pair reaches the public couple stage within about five weeks" is rebuilt on a constructed pair: tests/unit/showmancePacePublic842.test.ts (the played scan found no seed on any gameplay change).
});

describe("ORW-842 REAL PATH: the player's own romance runs the same pace", () => {
  it("courting a houseguest through the player's own tools builds it level by level, never faster than the minimums", async () => {
    type Me = { live: Priv["live"] & { chemistry?: Record<string, number> }; house: { npcs: Array<{ id: string }> } };
    let got: { rec: Pace; since: number; seed: number } | undefined;
    // the scan goes hinted seeds first (ORW-1677: seeds 1..11 each played a whole season to no climb and the test timed out; 12 climbs in about a thousand turns, 2 and 4 on main)
    for (const seed of [12, 2, 4, 1, 3, 5, 6, 7, 8, 9, 10, 11]) {
      if (got) break;
      const g = playedGame({ seed, user: `me-${seed}`, genderPresentation: seed % 2 ? "woman" : "man" });
      const p = g.s as unknown as Me;
      let courting: string | undefined, finished = false;
      for (let i = 0; i < 4000 && !finished && !got; i++) {
        finished = g.turn().finished === true;
        if (i % 6 !== 3) continue;
        // the houseguest drawn most to the player (read only, to choose whom to court: the player's own choice)
        const living = (g.s as unknown as { livingIds(): string[] }).livingIds();
        if (living.length && !living.includes(PLAYER)) break;
        if (!courting || !living.includes(courting)) courting = living.filter((id) => id !== PLAYER).sort((a, b) => (p.live.chemistry?.[`chem:${b}>${PLAYER}`] ?? 0) - (p.live.chemistry?.[`chem:${a}>${PLAYER}`] ?? 0))[0];
        const room = (g.s as unknown as { presence?: Map<string, string> }).presence?.get(courting!);
        if (room) await g.sb.mcp.player.callTool("moveTo", { room }).catch(() => null);
        await g.sb.mcp.player.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, courting], content: "a slow, flirtatious talk, close together", kind: "showmance" }).catch(() => null);
        const pk = Object.keys(p.live.showmancePace ?? {}).find((k) => k.split("|").includes(PLAYER) && (p.live.showmancePace![k]!.steps.length ?? 0) >= 2);
        if (pk) got = { rec: p.live.showmancePace![pk]!, since: p.live.romances![pk]!, seed };
      }
    }
    expect(got, "a player romance climbed two steps in one of the seeds").toBeDefined();
    process.stdout.write(`PLAYER-ROMANCE seed=${got!.seed} since=${got!.since} steps=${JSON.stringify(got!.rec.steps.map((x) => [x.day, x.from, x.to]))}\n`);
    const min = SHOWMANCE_PACE.minDays.map((m) => m * (1 - SHOWMANCE_PACE.jitter));
    got!.rec.steps.forEach((step, i) => {
      expect(Math.abs(step.to - step.from)).toBe(1);
      if (step.to < step.from) return;
      const entered = i === 0 ? got!.since : got!.rec.steps[i - 1]!.day;
      expect(step.day - entered, "a step up waits that level's minimum").toBeGreaterThanOrEqual(min[step.from]! - 1);
      if (step.to === 4) expect(step.day).toBeGreaterThanOrEqual(SHOWMANCE_PACE.publicNotBeforeDay);
    });
  }, 900_000);
});
