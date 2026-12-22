import { describe, it, expect } from "vitest";
import { PLAYER } from "../../src/domain/ids";
import { beatShare } from "../../src/engine/endgameTrust";
import { resumeOfWins, keptDealCount } from "../../src/engine/jury";
import { playedGame } from "../support/playedGame";
import { firstSeedWhereSync } from "../support/firstSeedWhere";

/**
 * ORW-1709, reached by PLAYING (no state set by hand): a houseguest's own estimate of who they could beat at a final two (`beatShareOf`) reads the jury's resume, kept deals included. The player asks the
 * house for safety deals in week 2 (the engine's consent decides) and the season is played until a deal is KEPT. Then, for a houseguest who is a party to a kept deal and a rival who is not, the engine's
 * estimate must equal `beatShare` over the jurors, the bonds the engine reads and the resume `resumeOfWins(comp wins, kept deals)`, and it must differ from the wins-only estimate: the deal-maker is harder to beat.
 * Reverting the estimate to wins only fails the last check. Roles only.
 */
type Any = any; // eslint-disable-line @typescript-eslint/no-explicit-any
const isRefusal = (r: unknown): boolean => !!r && (r as { refused?: boolean }).refused === true;

function keptInPlay(seed: number, sandbox: string) {
  const g = playedGame({ seed, user: sandbox });
  g.playUntil(() => (g.s.getGameState() as { week?: number }).week! >= 2 && !g.s.getGameState().pending, 5000, "week 2");
  let made = 0;
  for (const npc of g.s.livingIds().filter((id) => id !== PLAYER)) if (!isRefusal(g.s.makeDeal({ with: npc, kind: "safety", terms: "we look out for each other" }))) made++;
  if (made === 0) return undefined;
  // a deal KEPT with a houseguest still in the house (the estimate is theirs to make)
  const keptWithLiving = (): boolean => (g.s as Any).deals.all.some((d: Any) => d.status === "kept" && d.parties.some((p: string) => p !== PLAYER && g.s.livingIds().includes(p)));
  g.playUntil(() => keptWithLiving() || !!(g.s.getGameState() as { finished?: boolean }).finished, 5000, "a deal kept with a living houseguest");
  return keptWithLiving() ? g : undefined;
}

describe("ORW-1709 - the NPC final-two estimate reads the jury's resume, in a played season", () => {
  it("the estimate is beatShare over the engine's jurors and bonds with the resume that counts kept deals, and a deal-maker is harder to beat than on wins alone", () => {
    const f = firstSeedWhereSync((seed, sandbox) => keptInPlay(seed, sandbox), { from: 1, to: 12, hint: [5], sandbox: (s) => `fe1709-${s}`, what: "a played season where a deal the player made is kept" });
    const g = f.at;
    const s = g.s as Any;
    const live = s.live;
    const all = s.deals.all as Array<{ status: string; parties: string[] }>;
    const kept = (id: string): number => keptDealCount(all, id);
    const dealMakers = (g.s.livingIds() as string[]).filter((id) => id !== PLAYER && kept(id) > 0);
    expect(dealMakers.length, "a living houseguest is in a kept deal").toBeGreaterThan(0);
    const maker = dealMakers[0]!;
    const rivals = (g.s.livingIds() as string[]).filter((id) => id !== PLAYER && id !== maker);
    const jurors = s.jurorsNow() as string[];
    const bond = (me: string) => (j: string, x: string): number => (s.perceivedBondsEnabled ? s.perceivedBond(me, j, x) : s.rel.bondStrength(j, x));
    let differed = false;
    for (const rival of rivals) {
      // the rival's own estimate of beating the deal-maker: the maker's resume carries their kept deals
      const est = s.beatShareOf(rival, maker) as number;
      const withDeals = beatShare(rival, maker, jurors, bond(rival), (id) => resumeOfWins(live.resume?.[id] ?? 0, kept(id)));
      const winsOnly = beatShare(rival, maker, jurors, bond(rival), (id) => live.resume?.[id] ?? 0);
      expect(est, "the engine's estimate is the one over the jury's resume").toBeCloseTo(withDeals, 10);
      if (kept(rival) === 0 && Math.abs(withDeals - winsOnly) > 1e-9) { differed = true; expect(est, "harder to beat than on wins alone").toBeLessThan(winsOnly); }
    }
    expect(differed, "at least one rival's estimate moved because of the kept deals").toBe(true);
  }, 1_800_000);
});
