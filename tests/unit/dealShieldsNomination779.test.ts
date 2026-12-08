import { describe, it, expect } from "vitest";
import { playedGame, type PlayedGame } from "../support/playedGame";
import { PLAYER, type EntityId } from "../../src/domain/ids";
import type { PlanSource } from "../../src/engine/dealPlans";
import type { RelationshipModel } from "../../src/engine/relationships";
import type { DealRefusal } from "../../src/ports/GameSession";

/**
 * ORW-779 part 2 (Ryne 2026-11-26: persuasion and safety deals "must be able to genuinely move a nomination, for the player and NPCs alike"). In a PLAYED game, a promise the Head of
 * Household means to keep keeps its subject off the block: the player's own safety deal, and a promise about a named ally (`protect-third`), which the nomination read never looked at before.
 * The same game is played twice: once to see who goes up, once with the promise made first. The HOH's trust and secret plan are set by hand. Roles only.
 */
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Any = any;
const SEEDS = [1, 2, 3, 4, 5, 6];

const beforeNominations = (s: Any) => (): boolean => {
  const l = s.live;
  return !!l && l.beat === "nominations" && !l.nominees && !l.pending && !l.ceremony && !!l.hoh && l.hoh !== PLAYER && l.active.includes(PLAYER) && l.active.length > 4;
};

function moment(seed: number): { g: PlayedGame; s: Any; hoh: EntityId } {
  const g = playedGame({ seed, user: `shield779-${seed}` });
  const s: Any = g.s;
  g.playUntil(beforeNominations(s), 6000, "an NPC head of household about to nominate");
  return { g, s, hoh: s.live.hoh };
}

/** Play on until the nominees are named. */
function nominees({ g, s }: { g: PlayedGame; s: Any }): EntityId[] {
  g.playUntil(() => !!s.live.nominees, 600, "the nominations");
  return [...s.live.nominees];
}

const plan = (kind: "keep" | "break-at", week: number): PlanSource => ({ planOf: () => (kind === "keep" ? { kind } : { kind, moment: { week, at: "vote" } }) });

function trusting(s: Any, hoh: EntityId): void {
  const e = (s.rel as RelationshipModel).edge(hoh, PLAYER);
  e.trust = 0.8;
  e.affinity = 0.7;
}

describe("ORW-779: a promise the HOH means to keep keeps its subject off the block (played game)", () => {
  it("a protect-third promise keeps the named ally off the block", () => {
    let checked = 0; const walkedBack: number[] = [];
    for (const seed of SEEDS) {
      const base = moment(seed);
      trusting(base.s, base.hoh);
      const ally = nominees(base).find((n) => n !== PLAYER)!;

      const again = moment(seed);
      expect(again.hoh).toBe(base.hoh);
      trusting(again.s, again.hoh);
      again.s.setPlanSource(plan("keep", again.s.live.week));
      const made = again.s.makeDeal({ with: again.hoh, kind: "protect-third", third: ally, terms: "leave my ally off the block" }) as Any;
      if (!made || (made as DealRefusal).refused) continue; // this house's HOH would not promise it: nothing to test here
      expect(again.s.dealShields(ally, again.hoh)).toBe(true);
      expect(again.s.dealNomPushFor(ally, again.hoh), "and it weighs on the score too").toBeLessThan(0);
      // ORW-1115: the shield holds whenever the HOH still holds the promise at the nominations. Seed 3 of the 50-mechanic pool is not a shield failure: before the nominations the HOH's weekly weighing of
      // their open deals (`weighDealBreaks`, a seeded side roll that the injected "keep" plan above does not touch) quietly walked the promise back (a deliberate break, `sealedBallot`), so no promise was left to
      // shield the ally and the nomination read was right. Such a seed is counted apart; a promise that was still open and was not kept is a failure.
      const nn = nominees(again);
      const deal = (again.s.deals.serialize() as Any[]).find((d: Any) => d.kind === "protect-third");
      if (deal?.status === "broken" && deal.sealedBallot === true && deal.brokenBy === again.hoh) { walkedBack.push(seed); continue; }
      expect(nn, `seed ${seed}: the promise was still held at the nominations, so the ally stays off the block`).not.toContain(ally);
      checked++;
      if (checked === 3) break;
    }
    expect(checked, `the promise was made and the ally kept off the block (the HOH quietly walked the promise back first on seeds [${walkedBack}])`).toBeGreaterThanOrEqual(2);
  }, 600_000);

  it("the player's accepted safety deal keeps the player off the block; a HOH who plans to break it shields nobody", () => {
    let checked = 0;
    for (const seed of SEEDS) {
      const { s, g, hoh } = moment(seed);
      trusting(s, hoh);
      const made = s.makeDeal({ with: hoh, kind: "safety", terms: "we keep each other safe" }) as Any;
      if (!made || (made as DealRefusal).refused) continue;
      s.setPlanSource(plan("break-at", s.live.week));
      expect(s.dealShields(PLAYER, hoh), "a planned betrayal is no shield").toBe(false);
      s.setPlanSource(plan("keep", s.live.week));
      expect(s.dealShields(PLAYER, hoh)).toBe(true);
      expect(nominees({ g, s }), `seed ${seed}`).not.toContain(PLAYER);
      checked++;
      if (checked === 3) break;
    }
    expect(checked, "the deal was made and tested").toBeGreaterThanOrEqual(2);
  }, 600_000);

  it("a game nobody is playing is unchanged", () => {
    const { s, hoh } = moment(1);
    trusting(s, hoh);
    s.makeDeal({ with: hoh, kind: "safety", terms: "we keep each other safe" });
    s.setPlanSource(plan("keep", s.live.week));
    s.live.playedGame = false;
    expect(s.dealShields(PLAYER, hoh)).toBe(false);
  }, 600_000);
});
