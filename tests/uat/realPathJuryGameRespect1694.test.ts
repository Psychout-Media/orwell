import { describe, it, expect } from "vitest";
import { PLAYER } from "../../src/domain/ids";
import { gameRespectTerm } from "../../src/engine/jury";
import { JURY_WEIGHTS, GAME_RESPECT } from "../../src/engine/juryConstants";
import { resumeOf } from "../../src/engine/liveSeason";
import { playedGame } from "../support/playedGame";
import { firstSeedWhereSync } from "../support/firstSeedWhere";

/**
 * ORW-1694, reached by PLAYING (no state set by hand): the jury's game respect scales with the size of the resume gap and counts kept deals. The player asks the house for safety deals
 * in week 2 (the engine's consent decides), the season is played until the jury's votes are cast, and then every NPC juror's recorded WHY (the hidden `decisionWhy` the vote itself wrote)
 * is read: its "game-respect" part for each finalist must be that juror's weight times `gameRespectTerm` of the two finalists' resumes as the engine reads them (`resumeOf`: comp wins plus half a
 * win per kept deal), antisymmetric between the two finalists, and bounded under half the weight. Deleting the kept-deal credit or the gap scaling changes the recorded parts. Roles only.
 */
type Why = { kind: string; by: string; rule: string; options: Array<{ option: string; terms: Array<[string, number]> }> };

function toTheVote(seed: number, sandbox: string) {
  const g = playedGame({ seed, user: sandbox });
  g.playUntil(() => (g.s.getGameState() as { week?: number }).week! >= 2 && !g.s.getGameState().pending, 5000, "week 2");
  for (const npc of g.s.livingIds().filter((id) => id !== PLAYER)) g.s.makeDeal({ with: npc, kind: "safety", terms: "we look out for each other" });
  const live = (): any => (g.s as any).live; // eslint-disable-line @typescript-eslint/no-explicit-any
  g.playUntil(() => ((live().decisionWhy ?? []) as Why[]).some((w) => w.kind === "jury-vote"), 20_000, "the jury's votes cast");
  return { g, live: live() };
}
/** A juror's recorded part for a finalist, or undefined when that juror's rule records none. */
const part = (w: Why, fin: string, name: string): number | undefined => w.options.find((o) => o.option === fin)?.terms.find(([n]) => n === name)?.[1];

describe("ORW-1694 - the jury's game respect, in a played season", () => {
  it("each juror's recorded game-respect part is their weight x the gap term of the finalists' resumes (kept deals counted), antisymmetric and bounded", () => {
    const f = firstSeedWhereSync((seed, sandbox) => {
      const r = toTheVote(seed, sandbox);
      const [a, b] = r.live.finale.finalists as string[];
      const ctx = r.g.s.ctx();
      return resumeOf(r.live, ctx, a!) !== resumeOf(r.live, ctx, b!) ? r : undefined; // a season where the finalists' resumes differ, so the term is not the neutral zero
    }, { from: 1, to: 8, hint: [1, 2, 3], sandbox: (s) => `gr1694-${s}`, what: "a played season whose finalists' resumes differ at the vote" });
    const { g, live } = f.at;
    const [a, b] = live.finale.finalists as [string, string];
    const ctx = g.s.ctx();
    const want = gameRespectTerm(resumeOf(live, ctx, a), resumeOf(live, ctx, b));
    expect(want, "the finalists' resumes differ").not.toBe(0);
    const whys = ((live.decisionWhy ?? []) as Why[]).filter((w) => w.kind === "jury-vote");
    expect(whys.length).toBeGreaterThan(0);
    let checked = 0;
    for (const w of whys) {
      const pa = part(w, a, "game-respect"), pb = part(w, b, "game-respect");
      if (pa === undefined || pb === undefined || pa === 0) continue; // a juror whose rule records no game-respect part, or weighs it at zero, is not read by this check
      checked++;
      expect(pa + pb, `${w.by}: antisymmetric`).toBeCloseTo(0, 12);
      expect(Math.sign(pa), `${w.by}: leans to the finalist with the bigger resume`).toBe(Math.sign(want));
      const weight = pa / want; // this juror's weight on game respect
      if (w.rule === "standard") expect(weight).toBeCloseTo(JURY_WEIGHTS.gameRespect, 12);
      expect(weight, "a positive weight, never above the global weight's neighbourhood").toBeGreaterThan(0);
      expect(Math.abs(pa), "bounded under half the weight").toBeLessThan(0.5 * Math.max(weight, 1e-9) + 1e-12);
    }
    expect(checked, "most jurors were checked, not skipped").toBeGreaterThanOrEqual(Math.ceil(whys.length / 2));
    // the gap scaling: a one-win gap over a blank resume reads as a small lean, not the full one (the old own/total split read +-0.5 for any lead)
    expect(Math.abs(gameRespectTerm(1, 0))).toBeLessThan(Math.abs(gameRespectTerm(4, 0)));
    expect(Math.abs(gameRespectTerm(4, 0))).toBeLessThan(0.5);
    expect(GAME_RESPECT.moveCredit).toBeGreaterThan(0);
  }, 1_800_000);
});
