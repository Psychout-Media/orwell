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

/** A living deal-maker (in a kept deal), a rival with none, jurors seated, and an estimate the kept deals actually move. */
function estimateMoved(g: ReturnType<typeof playedGame>): { maker: string; rival: string } | undefined {
  const s = g.s as Any;
  const all = s.deals.all as Array<{ status: string; parties: string[] }>;
  const kept = (id: string): number => keptDealCount(all, id);
  const jurors = s.jurorsNow() as string[];
  if (jurors.length === 0) return undefined;
  const living = g.s.livingIds() as string[];
  for (const maker of living.filter((id) => id !== PLAYER && kept(id) > 0)) {
    for (const rival of living.filter((id) => id !== PLAYER && id !== maker && kept(id) === 0)) {
      const bond = (j: string, x: string): number => (s.perceivedBondsEnabled ? s.perceivedBond(rival, j, x) : s.rel.bondStrength(j, x));
      const a = beatShare(rival, maker, jurors, bond, (id) => resumeOfWins(s.live.resume?.[id] ?? 0, kept(id)));
      const w = beatShare(rival, maker, jurors, bond, (id) => s.live.resume?.[id] ?? 0);
      if (Math.abs(a - w) > 1e-9) return { maker, rival };
    }
  }
  return undefined;
}

function keptInPlay(seed: number, sandbox: string) {
  const g = playedGame({ seed, user: sandbox });
  g.playUntil(() => (g.s.getGameState() as { week?: number }).week! >= 2 && !g.s.getGameState().pending, 5000, "week 2");
  let made = 0;
  for (const npc of g.s.livingIds().filter((id) => id !== PLAYER)) if (!isRefusal(g.s.makeDeal({ with: npc, kind: "safety", terms: "we look out for each other" }))) made++;
  if (made === 0) return undefined;
  // play on until a living deal-maker's kept deals move a rival's estimate over a seated jury (not merely until a deal is kept)
  try { g.playUntil(() => estimateMoved(g) !== undefined, 8000, "a seated jury and a kept deal that moves an estimate"); } catch { return undefined; }
  return g;
}

describe("ORW-1709 - the NPC final-two estimate reads the jury's resume, in a played season", () => {
  it("the estimate is beatShare over the engine's jurors and bonds with the resume that counts kept deals, and a deal-maker is harder to beat than on wins alone", () => {
    const f = firstSeedWhereSync((seed, sandbox) => keptInPlay(seed, sandbox), { from: 1, to: 12, hint: [5], sandbox: (s) => `fe1709-${s}`, what: "a played season with jurors seated and a kept deal that moves a rival's estimate" });
    const g = f.at;
    const s = g.s as Any;
    const live = s.live;
    const all = s.deals.all as Array<{ status: string; parties: string[] }>;
    const kept = (id: string): number => keptDealCount(all, id);
    const { maker, rival } = estimateMoved(g)!;
    const jurors = s.jurorsNow() as string[];
    expect(jurors.length, "jurors are seated").toBeGreaterThan(0);
    const bond = (j: string, x: string): number => (s.perceivedBondsEnabled ? s.perceivedBond(rival, j, x) : s.rel.bondStrength(j, x));
    // the rival's own estimate of beating the deal-maker: the maker's resume carries their kept deals
    const est = s.beatShareOf(rival, maker) as number;
    const withDeals = beatShare(rival, maker, jurors, bond, (id) => resumeOfWins(live.resume?.[id] ?? 0, kept(id)));
    const winsOnly = beatShare(rival, maker, jurors, bond, (id) => live.resume?.[id] ?? 0);
    expect(est, "the engine's estimate is the one over the jury's resume").toBeCloseTo(withDeals, 10);
    expect(Math.abs(est - winsOnly), "and it differs from the wins-only estimate").toBeGreaterThan(1e-9);
    // direction: the rival has no kept deals and the maker's resume only gains credit (resumePerWin > 0), so the rival's share can only fall
    expect(est, "harder to beat than on wins alone").toBeLessThan(winsOnly);
  }, 1_800_000);
});
