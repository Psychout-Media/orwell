import { describe, it, expect } from "vitest";
import { PLAYER } from "../../src/domain/ids";
import type { DealRefusal, DealView } from "../../src/ports/GameSession";
import { playedGame } from "../support/playedGame";

/**
 * ORW-1401: a CONSTRUCTED-state test, so it lives in tests/unit (the real-path guard, ORW-758, keeps tests/realpath to played state); the played version of this claim was the 66 s seed scan this replaces.
 * ORW-930 (a playtest: a houseguest asked the player to put a promise in their own words, the player did, and the houseguest then refused to "sign for it"). Rebuilt on a CONSTRUCTED state
 * (ORW-1401; it scanned seeds 1 to 12 and played to the first standing offer, about 66 s): a season is played to its second week, then the engine's own standing offer (the shape `maybeCounterOffer`
 * and the NPC offers write) is put in the live state, from a houseguest whose read of the player is set cold, so on their own read they would refuse. The player takes it up the way a player says yes in
 * words, `makeDeal` to that houseguest with the offer's own kind. The houseguest asked for this deal, so the engine does not re-roll their consent on it: the deal is made, the offer is spent, and no refusal and no
 * cooling follow. The control is a second cold houseguest who made no offer: asked the same, they refuse, and the standing offer stays. Roles only.
 */
const isRefusal = (r: unknown): r is DealRefusal => !!r && (r as DealRefusal).refused === true;
type OpenOffer = { id: string; kind: string; from: { id: string } };
const COLD = { trust: 0, affinity: 0, threat: 1 };

function coldHouse() {
  const g = playedGame({ seed: 5, user: "ao930" });
  g.playUntil(() => (g.s.getGameState() as { week?: number }).week! >= 2 && !g.s.getGameState().pending, 5000, "week 2");
  const others = g.s.livingIds().filter((id) => id !== PLAYER);
  const [offerer, bystander] = [others[0]!, others[1]!];
  for (const n of [offerer, bystander]) Object.assign(g.sb.engine.relationships.edge(n, PLAYER), COLD); // each reads the player cold: on their own read, a refusal
  const live = (g.s as unknown as { live: { week: number; dealOffer?: unknown } }).live;
  live.dealOffer = { id: `offer:${offerer}:${live.week}`, from: offerer, kind: "safety", terms: "I will keep you safe if you keep me safe", madeWeek: live.week };
  return { g, offerer, bystander };
}
const standing = (g: ReturnType<typeof playedGame>): OpenOffer | undefined => (g.s.getGameState() as { openDealOffer?: OpenOffer }).openDealOffer;

describe("a makeDeal to the houseguest who made the offer accepts it (played)", () => {
  it("the deal is made, not refused; the offer is spent", () => {
    const { g, offerer } = coldHouse();
    const o = standing(g)!;
    expect(o, "the offer stands, from the houseguest who made it").toMatchObject({ kind: "safety", from: { id: offerer } });
    const before = g.s.getGameState().deals?.length ?? 0;
    const r = g.s.makeDeal({ with: o.from.id, kind: o.kind as never, terms: "said back in the player's own words" });
    expect(isRefusal(r), "the houseguest who offered it refused it").toBe(false);
    expect((r as DealView).kind).toBe(o.kind);
    expect(g.s.getGameState().deals?.length, "one deal was made").toBe(before + 1);
    // ORW-1079: the ANSWERED offer is spent (another houseguest's own offer may stand next; that is theirs, not this one)
    expect(standing(g)?.id, "the offer is spent").not.toBe(o.id);
    expect((r as DealView).parties.some((x) => x.id === o.from.id), "with the houseguest who offered").toBe(true);
  }, 300_000);

  it("a deal with a houseguest who made no offer is still decided by their own consent (unchanged)", () => {
    const { g, offerer, bystander } = coldHouse();
    const r = g.s.makeDeal({ with: bystander, kind: "safety", terms: "x" });
    expect(isRefusal(r), "a cold houseguest who made no offer refuses on their own read").toBe(true);
    expect(standing(g), "their offer still stands").toMatchObject({ from: { id: offerer } });
  }, 300_000);
});
