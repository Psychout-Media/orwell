import { describe, it, expect } from "vitest";
import { PLAYER } from "../../src/domain/ids";
import type { DealRefusal, DealView } from "../../src/ports/GameSession";
import { resumeOf } from "../../src/engine/liveSeason";
import { playedGame } from "../support/playedGame";
import { firstSeedWhereSync } from "../support/firstSeedWhere";

/**
 * ORW-1696 (the L4 sweep of ORW-1694): the jury's game-respect resume counts a houseguest's KEPT deals, and here the deal is made and kept in PLAY. The player asks houseguests for a safety
 * deal through `makeDeal`; the engine's consent decides; the season is played until the ledger shows one KEPT. Then the context the jury vote is built from (`ctx().movesOf`, read by
 * `jurorLeanParts` through `resumeOf`) must credit exactly that deal to its parties, and a houseguest in no kept deal gets nothing. Deleting the `movesOf` provider fails this test.
 * Nothing is set by hand: no deal status, no resume. Roles only.
 */
type Played = ReturnType<typeof playedGame>;
const isRefusal = (r: DealView | DealRefusal | null): r is DealRefusal => !!r && (r as DealRefusal).refused === true;
const dealsOf = (g: Played): DealView[] => g.s.getGameState().deals ?? [];

function keptInPlay(seed: number, sandbox: string): { g: Played; kept: DealView } | undefined {
  const g = playedGame({ seed, user: sandbox });
  g.playUntil(() => (g.s.getGameState() as { week?: number }).week! >= 2 && !g.s.getGameState().pending, 5000, "week 2");
  let made = 0;
  for (const npc of g.s.livingIds().filter((id) => id !== PLAYER)) {
    const r = g.s.makeDeal({ with: npc, kind: "safety", terms: "we look out for each other" });
    if (r && !isRefusal(r)) made++;
  }
  if (made === 0) return undefined;
  g.playUntil(() => dealsOf(g).some((d) => d.status === "kept") || !!(g.s.getGameState() as { finished?: boolean }).finished, 5000, "a deal kept");
  const kept = dealsOf(g).find((d) => d.status === "kept");
  return kept ? { g, kept } : undefined;
}

describe("ORW-1696: the jury's moves come from deals kept in play", () => {
  it("a deal the player made and the house kept reaches the jury vote's resume; a houseguest in no kept deal gets none", () => {
    const f = firstSeedWhereSync((seed, sandbox) => keptInPlay(seed, sandbox), { from: 1, to: 12, hint: [5], sandbox: (s) => `jm1696-${s}`, what: "a played season where a deal the player made is kept" });
    const { g, kept } = f.at;
    const ctx = g.s.ctx();
    const live = (g.s as unknown as { live: Parameters<typeof resumeOf>[0] }).live;
    const ids = kept.parties.map((p) => p.id);
    expect(ids).toContain(PLAYER);
    expect(ctx.movesOf, "the jury context carries a moves provider").toBeTypeOf("function");
    const keptCount = (id: string): number => dealsOf(g).filter((d) => d.status === "kept" && d.parties.some((p) => p.id === id)).length;
    for (const id of ids) {
      expect(keptCount(id)).toBeGreaterThan(0);
      expect(ctx.movesOf!(id), "a kept deal is a move for each party").toBe(keptCount(id));
      expect(resumeOf(live, ctx, id), "and it lands on the resume the jury reads").toBeGreaterThan(live.resume?.[id] ?? 0);
    }
    const bystander = g.s.livingIds().find((id) => id !== PLAYER && keptCount(id) === 0);
    if (bystander) expect(ctx.movesOf!(bystander)).toBe(0);
  });
});
