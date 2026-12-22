import { describe, it, expect } from "vitest";
import { PLAYER } from "../../src/domain/ids";
import type { DealView, DealRefusal, MakeDealReq } from "../../src/ports/GameSession";
import { playedGame } from "../support/playedGame";
import { firstSeedWhereSync } from "../support/firstSeedWhere";

/**
 * Engine-side NPC deal consent (`ORWELL_NPC_DEAL_CONSENT`, default ON), REAL PATH. A season is played to its second week through the player's levers only, so each
 * houseguest's read of the player is the one the house formed. The player then asks every houseguest for a safety deal. The ENGINE decides each answer from that
 * houseguest's own read: some agree, some refuse; the warmer the read, the likelier yes. A refusal records no deal and folds nothing (the whole snapshot is unchanged but for
 * the played game's own record of the decision and its stated reason, kept for the post-crown reveal; a
 * replay returns the same refusal); it reaches the tool caller as `{ refused, reason }` with only the stated reason (ORW-608), never the real one. An expensive ASK
 * (the houseguest throws a comp) of someone who would agree to a safety deal is refused for its cost while the player's own OFFER to throw is not. With the flag off,
 * the same seed, the same moment and a houseguest who refused now agrees.
 * The seed is scanned from 5 (ORW-880): each test takes the first seed whose week-2 house holds what it needs (both answers; a houseguest who refuses an ask for its
 * cost; a refuser), then asserts on it. Roles only.
 */
const isRefusal = (r: DealView | DealRefusal | null): r is DealRefusal => !!r && (r as DealRefusal).refused === true;
const req = (npc: string, kind: MakeDealReq["kind"] = "safety"): MakeDealReq => ({ with: npc, kind, terms: "we look out for each other" });
const realOf = (s: unknown, r: unknown): string | undefined => (s as { refusalReal: WeakMap<object, string> }).refusalReal.get(r as object);
// ORW-305 / ORW-656: the decision-why and stated-reason records are metadata about a decision (a refusal is one; a played game keeps it for the post-crown reveal), not game state.
const snapNoWhy = (s: { snapshot(): unknown }): string => JSON.stringify(s.snapshot(), (k, v) => (k === "decisionWhy" || k === "statedReasons" ? undefined : v));

function weekTwo(seed: number, user: string, consent = true) {
  const g = playedGame({ seed, user: user, before: (s) => (s as unknown as { setNpcDealConsentEnabled(on: boolean): void }).setNpcDealConsentEnabled(consent) });
  g.playUntil(() => (g.s.getGameState() as { week?: number }).week! >= 2 && !g.s.getGameState().pending, 5000, "week 2");
  return g;
}
/** The first seed from 5 whose week-2 house satisfies `has` (read with the asks the test itself makes; each asks a fresh game). */
function houseWhere<T>(prefix: string, has: (g: ReturnType<typeof weekTwo>) => T | undefined, what: string, consent = true, hint: number[] = [5] /* ORW-995: hint was [2, 1, 5]; the census-hometown cast moves the seeded draws, seed 5 holds every assertion */): { g: ReturnType<typeof weekTwo>; seed: number; got: T } {
  const f = firstSeedWhereSync((seed, sandbox) => { const g = weekTwo(seed, sandbox, consent); if ((g.s as unknown as { live: { evictionOrder?: string[] } }).live.evictionOrder?.includes(PLAYER)) return undefined; /* ORW-1104: a season that voted the player out by week 2 has no deals to ask */ const got = has(g); return got === undefined ? undefined : { g, got }; },
    { from: 1, to: 12, hint, sandbox: (s) => `${prefix}-${s}`, what });
  return { g: f.at.g, seed: f.seed, got: f.at.got };
}
type Refused = { npc: string; real: string; r: DealRefusal; before: string; after: string; dealsBefore: number; dealsAfter: number; replay: unknown; afterReplay: string };
/** The player asks every houseguest for a safety deal, recording what each ask did (the test asserts on the record). */
function askEveryone(g: ReturnType<typeof weekTwo>): { yes: string[]; kinds: string[]; no: Refused[] } {
  const yes: string[] = [], kinds: string[] = [], no: Refused[] = [];
  for (const npc of g.s.livingIds().filter((id) => id !== PLAYER)) {
    // ORW-1095: read the state FIRST. `getGameState` (like every read of the player's tracked beliefs, `trackedNow`) lazily drops tracked sightings that have decayed past their
    // horizon or been disproven (documented: "Mutates the persisted map lazily"), so the first read after a tick changes the snapshot with no deal involved. The refusal itself
    // writes nothing (seeds 1, 2 and 6 diffed: the only change across the whole ask was that read). Settle the lazy prune, then snapshot.
    const dealsBefore = g.s.getGameState().deals?.length ?? 0;
    const before = snapNoWhy(g.s);
    const k = { ...req(npc), idempotencyKey: `ask-${npc}` };
    const r = g.s.makeDeal(k);
    if (!isRefusal(r)) { yes.push(npc); kinds.push((r as DealView).kind); continue; }
    if (r.illegal) continue;
    const after = snapNoWhy(g.s), dealsAfter = g.s.getGameState().deals?.length ?? 0;
    const replay = g.s.makeDeal(k);
    no.push({ npc, real: realOf(g.s, r) ?? "", r, before, after, dealsBefore, dealsAfter, replay, afterReplay: snapNoWhy(g.s) });
  }
  return { yes, kinds, no };
}
const warmth = (g: ReturnType<typeof weekTwo>, npc: string): number => { const e = g.sb.engine.relationships.edge(npc, PLAYER); return e.trust + e.affinity - e.threat; };

describe("NPC deal consent REAL PATH: the engine decides from each houseguest's own read of the player", () => {
  it("some agree and some refuse; refusals fold nothing, replay the same, and cross the tool boundary as a stated reason only", async () => {
    // the precondition: a week-2 house where some agree and some refuse
    const { g, seed, got: { yes, kinds, no } } = houseWhere("dcl-on", (g) => { const a = askEveryone(g); return a.yes.length > 0 && a.no.length > 0 ? a : undefined; }, "a week-2 house where some agree and some refuse");
    for (const k of kinds) expect(k).toBe("safety");
    for (const { r, before, after, dealsBefore, dealsAfter, replay, afterReplay } of no) {
      expect(after, "a refusal folds nothing").toBe(before);
      expect(dealsAfter).toBe(dealsBefore);
      expect(replay, "an at-most-once replay returns the same refusal").toEqual(r);
      expect(afterReplay).toBe(before);
      expect(Object.keys(r).sort()).toEqual(["reason", "refused"]);
      expect(["didnt-trust-you", "nothing-personal", "house-wants-it", "biggest-threat", "came-after-me"]).toContain(r.reason);
      expect(JSON.stringify(r)).not.toMatch(/\d\.\d/);
    }
    for (const n of no) expect(["distrust", "threat", "grudge", "targeted", "opposed", "cost"]).toContain(n.real);
    // the tool boundary: a refusal, asked the way the front end asks. ORW-1757: asked in a FRESH game of the same seed, walking the houseguests in the same order, before any
    // deal is struck. The houseguests who agreed above changed the house (their deals fold into it), so asking the earlier refuser again in THIS game can find a read that has
    // moved across the line; the first refusal of a fresh walk is the same ask in the same house as the one recorded above, whichever seed the scan lands on.
    // ORW-1757: the sandbox name is part of what the house is built from (the same seed under two names plays two different houses, since #4833 moved the draws), so the fresh game reuses the scanned game's own name
    const fresh = weekTwo(seed, `dcl-on-${seed}`);
    let viaTool: DealRefusal | undefined;
    for (const npc of fresh.s.livingIds().filter((id) => id !== PLAYER)) {
      const r = (await fresh.sb.mcp.player.callTool("makeDeal", { with: npc, kind: "safety", terms: "t" })) as DealRefusal | DealView;
      if (isRefusal(r) && !r.illegal) { viaTool = r; break; }
    }
    expect(viaTool, "the tool path refuses the houseguest the direct path refused").toBeDefined();
    expect(viaTool!.refused).toBe(true);
    expect(viaTool!.reason).not.toMatch(/^(distrust|threat|targeted|grudge|opposed|cost)$/);
    expect(g.s.makeDeal(req("nobody-here"))).toBeNull();
    expect(g.s.makeDeal(req(PLAYER))).toBeNull();
  }, 300_000);

  it("the warmer the read, the likelier yes: houseguests who read the player warm all agree and ones who read them cold all refuse (constructed reads, ORW-1428)", () => {
    // A played week-2 house, then each houseguest's read of the player is SET to the extremes (the edge the engine itself writes), so no seed has to land a house with both answers.
    const g = weekTwo(5, "dcl-warm-cold");
    const npcs = g.s.livingIds().filter((id) => id !== PLAYER);
    const warm = npcs.filter((_, i) => i % 2 === 0), cold = npcs.filter((_, i) => i % 2 === 1);
    for (const n of warm) { const e = g.sb.engine.relationships.edge(n, PLAYER); e.trust = 1; e.affinity = 1; e.threat = 0; }
    for (const n of cold) { const e = g.sb.engine.relationships.edge(n, PLAYER); e.trust = 0; e.affinity = 0; e.threat = 1; }
    const { yes } = askEveryone(g);
    expect(warm.length).toBeGreaterThan(0); expect(cold.length).toBeGreaterThan(0);
    expect(yes.filter((n) => warm.includes(n)).length, "warm houseguests agree").toBe(warm.length);
    expect(yes.filter((n) => cold.includes(n)).length, "cold houseguests refuse").toBe(0);
  }, 300_000);

  it("ORW-1095 regression seeds 1, 2 and 6: a refusal folds nothing even where a tracked sighting is about to decay (the read, not the refusal, prunes it)", () => {
    for (const seed of [1, 2, 6]) {
      const g = weekTwo(seed, `dcl-on-${seed}`);
      const { no } = askEveryone(g);
      expect(no.length, `seed ${seed}: someone refuses`).toBeGreaterThan(0);
      for (const n of no) { expect(n.after, `seed ${seed}: a refusal folds nothing`).toBe(n.before); expect(n.afterReplay).toBe(n.before); }
    }
  }, 300_000);

  it("an expensive ask (the houseguest throws the comp) is refused for its cost; the player's own offer to throw is not", () => {
    // the precondition: someone in the week-2 house turns the ask down for its cost alone
    const { g, got: costly } = houseWhere("dcl-cost", (g) => {
      (g.s as unknown as { setDealDepthEnabled(on: boolean): void }).setDealDepthEnabled(true);
      const costly = g.s.livingIds().filter((id) => id !== PLAYER).filter((npc) => { const r = g.s.makeDeal({ ...req(npc, "comp-throw"), direction: "ask" }); return isRefusal(r) && realOf(g.s, r) === "cost"; });
      return costly.length > 0 ? costly : undefined;
    }, "a houseguest who refuses an expensive ask for its cost");
    const taken = costly.find((npc) => !isRefusal(g.s.makeDeal(req(npc, "comp-throw"))));
    expect(taken, "one of them takes the player's own offer to throw, which costs them nothing").toBeDefined();
  }, 300_000);

  it("flag off: at the same seed and moment, a houseguest who refused now agrees", () => {
    // the precondition: a houseguest who refuses with the flag on
    const { seed, got: refuser } = houseWhere("dcl-a", (on) => on.s.livingIds().filter((id) => id !== PLAYER).find((npc) => { const r = on.s.makeDeal(req(npc)); return isRefusal(r) && !r.illegal; }), "a houseguest who refuses", true, [5]); // seed 5: its control arm (consent off) agrees there
    // not as shipped: the control arm, the same seed with consent off, proves consent is what refused
    const off = weekTwo(seed, `dcl-b-${seed}`, false);
    const r = off.s.makeDeal(req(refuser));
    expect(isRefusal(r)).toBe(false);
    expect((r as DealView).kind).toBe("safety");
  }, 300_000);
});
