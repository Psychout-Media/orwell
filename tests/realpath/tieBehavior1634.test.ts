import { describe, it, expect } from "vitest";
import { playedGame, type PlayedGame } from "../support/playedGame";
import { firstSeedWhereSync, NotReached } from "../support/firstSeedWhere";
import { TIE_BEHAVIOR } from "../../src/engine/tieBehavior";

/**
 * ORW-1634: TIE_BEHAVIOR (ORW-37 half 2) reached through play. A season is played through the player's levers; the precondition is a cast that holds a pre-show FAMILY tie between two
 * houseguests (cast by the engine, never planted) and a week in which one of them holds the HOH with the relative still in the house. The claims: the houseguest's nomination push toward
 * the relative is the family shield (a decision term the HOH's nomination plan reads), and the HOH did not put their relative on the block. Nothing is set by hand; the switch stays at its
 * default (on). Run with ORWELL_TIE_BEHAVIOR=0 the push is 0 and this test fails. Roles only.
 */
type Live = { hoh?: string; nominees?: string[]; week?: number };
type Tie = { a: string; b: string; nature: string };

function reach(seed: number, sandbox: string): { g: PlayedGame; hoh: string; relative: string } {
  const g = playedGame({ seed, user: sandbox });
  const ties = (((g.s.snapshot() as unknown as { seededRelationships?: { ties: Tie[] } }).seededRelationships?.ties) ?? []).filter((t) => t.nature === "family");
  if (ties.length === 0) throw new NotReached(`seed ${seed}: no family tie in the cast`);
  const live = (): Live => (g.s.snapshot() as unknown as { live: Live }).live;
  let found: { hoh: string; relative: string } | undefined;
  g.playUntil(() => {
    const l = live();
    if (!l.hoh || (l.nominees ?? []).length < 2) return false;
    const t = ties.find((x) => x.a === l.hoh || x.b === l.hoh);
    if (!t) return false;
    const relative = t.a === l.hoh ? t.b : t.a;
    if (!g.s.livingIds().includes(relative as never)) return false;
    found = { hoh: l.hoh, relative };
    return true;
  }, 1500, "a week where a houseguest with a family tie holds the HOH and has named nominees");
  return { g, ...found! };
}

describe("a family tie shapes the HOH's nomination (played)", () => {
  it("the HOH's push toward their relative is the family shield, and the relative is not on the block", () => {
    const at = firstSeedWhereSync((seed, sandbox) => reach(seed, sandbox), { from: 1, to: 24, hint: 3, sandbox: (s) => `orw1634-tie-${s}`, what: "a played week with a family-tied houseguest holding the HOH",
      wide: { maxSeasons: 24, budgetMs: 1_200_000, reason: "ORW-1645: pre-show ties are rare by design (ORW-132), so most casts have no family tie; such a seed is refused at casting, before any play, so trying the whole range costs little" } });
    const { g, hoh, relative } = at.at;
    expect(g.s.tieNomPushFor(relative as never, hoh as never)).toBe(TIE_BEHAVIOR.family.nominationPush);
    expect(g.s.tieNomPushFor(relative as never, hoh as never)).toBeLessThan(0);
    expect((g.s.snapshot() as unknown as { live: Live }).live.nominees ?? [], "the HOH did not nominate their relative").not.toContain(relative);
  }, 1_500_000);
});
