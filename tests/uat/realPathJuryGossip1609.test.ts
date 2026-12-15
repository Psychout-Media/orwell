import { describe, it, expect } from "vitest";
import { PLAYER } from "../../src/domain/ids";
import type { KnowledgeFact } from "../../src/domain/knowledge";
import * as juryHouse from "../../src/engine/juryHouseConstants";
import { firstStop, type Stop } from "../realpath/playedSeason";
import { tellerHoldsItSealed } from "../support/juryGossipChecks";

/**
 * ORW-1609 (0129 jury gossip), reached by PLAYING: the scripted talking player plays the season on the production runtime (one message per turn, advanceGame, every pending answered;
 * the real orchestrator runs the jury house between turns), nothing hidden written by hand, deploy defaults. When a newcomer joins the jury: (1) each juror already seated is told the
 * public results they missed, through the newcomer; (2) the newcomer's own house reads spread juror to juror, retold (one hop on at least, less sure); (3) the player is never a node.
 * The scan stops at the first season where a seated juror has been told the news AND a newcomer's read has been retold (both behaviours, so one season shows them). A season that reaches
 * a full jury without both is simply not that season: the scan goes on to the next seed, whichever seed the catalog (or the hint) tries first, because which seasons show a retelling moves with
 * every change to the season's path (ORW-1628's queued tick took seed 1 from "both" to "six jurors, no retold read", and the catalog's seeds are those of an older main). If NO seed in
 * the range shows both, the scan fails as "never reached", which is the old failure: with no gossip a juror's knowledge stops at their eviction. HEAVY LANE (real-path leg). Roles only.
 */
/** The lineage of a public result one juror told another (the contract the engine writes; spelled here so the test reads the same on any code). */
const JURY_NEWS_PREFIX = "jury-news:";
/** The NPC jurors seated so far, from the public jury record. */
const npcJurors = (s: Stop): string[] => ((s.sess.live?.jurorIds ?? []) as string[]).filter((id) => id !== PLAYER);
const seatsOf = (s: Stop): Record<string, number> => s.sess.live?.juryGossip?.seatedAt ?? {};
const tellerOf = (f: KnowledgeFact): string | undefined => /^told-by:(.+)$/.exec(f.pathway)?.[1];
const at = (s: Stop, id: string | undefined): number => (id ? s.engine.events.queryAll().findIndex((e) => e.id === id) : -1);

/** The public results a juror was told by a later juror. */
const news = (s: Stop): Array<{ holder: string; fact: KnowledgeFact }> =>
  npcJurors(s).flatMap((holder) => s.engine.knowledge.knownTo(holder).filter((f) => f.factId?.startsWith(JURY_NEWS_PREFIX)).map((fact) => ({ holder, fact })));
/**
 * A newcomer's own house read retold in the jury house: a juror told it by ANOTHER seated juror after the listener's own seat, other than the news and the traitors-fury blame, whose
 * lineage the teller themselves held from the house (not from a juror) from before THEIR seat (review of #4323: unrelated jury-house gossip cannot satisfy it).
 */
const spread = (s: Stop): Array<{ holder: string; fact: KnowledgeFact }> => {
  const seats = seatsOf(s);
  const heldBeforeSeat = (teller: string, factId: string): boolean => s.engine.knowledge.knownTo(teller).some((g) => {
    if (g.factId !== factId) return false;
    const by = tellerOf(g);
    if (by && seats[by] !== undefined) return false;
    const i = at(s, g.sourceEventId);
    return i >= 0 && i < seats[teller]!;
  });
  return Object.keys(seats).flatMap((holder) => s.engine.knowledge.knownTo(holder)
    .filter((f) => {
      const t = tellerOf(f);
      // (no traitors-fury exclusion here (review of #4335): a sealed blame is written in the jury house, so it is never held from the house before the seat, and if one ever were, the
      // sealed-attribution check below must see it)
      return !!t && t !== holder && seats[t] !== undefined && !!f.factId && !f.factId.startsWith("jury-") && at(s, f.sourceEventId) >= seats[holder]! && heldBeforeSeat(t, f.factId);
    })
    .map((fact) => ({ holder, fact })));
};

describe("ORW-1609 - jury gossip, played", () => {
  it("a newcomer tells the seated jurors the public results they missed, their own reads spread juror to juror, and the player is never a node", async () => {
    const s = await firstStop((x) => !x.sess.getGameState().pending && news(x).length > 0 && spread(x).length > 0,
      { from: 1, to: 12, hint: [1, 2, 3], sandbox: (n) => `wf-${n}`, what: "a jury house where a seated juror was told the news and a newcomer's read has been retold" },
      { maxMessages: 8000 });
    expect(npcJurors(s).length, "precondition: at least two NPC jurors are seated").toBeGreaterThanOrEqual(2);
    // The behaviour: a juror already seated has been told, by a later juror, the public results they missed. (On main: none, a juror's knowledge stops at their eviction.)
    expect(news(s).length, "a seated juror was told the public results they missed by a newcomer").toBeGreaterThan(0);
    expect(spread(s).length, "a newcomer's own read was retold juror to juror").toBeGreaterThan(0);
    const seats = seatsOf(s);
    const log = s.engine.events.queryAll();
    // (1) the news: a public season line recorded between the listener's seat and the teller's, told by a juror seated later, at most newsLines per pair.
    const perPair = new Map<string, number>();
    { const L = s.sess.live as { juryReturns?: number; evictionOrder?: string[]; twistPlan?: unknown }; const evs = s.engine.events.queryAll(); console.log("DBG1648 juryReturns", L.juryReturns, "evictionOrder", JSON.stringify(L.evictionOrder), "battle", JSON.stringify(evs.map((e, i) => ({ i, id: e.id, type: e.type, w: (e as { witnesses?: unknown }).witnesses })).filter((x) => /battle|return|re-?enter/i.test(`${x.id} ${x.type}`)).slice(0, 12))); }
    console.log("DBG1609 seed", (s as unknown as { seed?: number }).seed, "seats", JSON.stringify(seats), "news", JSON.stringify(news(s).map(({ holder, fact }) => ({ holder, teller: tellerOf(fact), factId: fact.factId, src: fact.sourceEventId, at: at(s, fact.sourceEventId), hops: fact.hops }))));
    for (const { holder, fact } of news(s)) {
      const teller = tellerOf(fact)!;
      expect(seats[teller], "the teller is a juror").toBeDefined();
      expect(seats[teller]!, "a later juror brings the news").toBeGreaterThan(seats[holder]!);
      const i = log.findIndex((e) => `${JURY_NEWS_PREFIX}${e.id}` === fact.factId);
      expect(i, "after the listener left").toBeGreaterThanOrEqual(seats[holder]!);
      expect(i, "before the teller left").toBeLessThan(seats[teller]!);
      const e = log[i]!;
      expect(e.hidden, "public record only").toBe(false);
      expect(e.id.startsWith("season:") && e.type === "house-event" && !e.compRound, "a broadcast line, not a knock-out round").toBe(true);
      expect(fact.content).toBe(String(e.content).trim().slice(0, 240));
      const k = `${holder}>${teller}`; perPair.set(k, (perPair.get(k) ?? 0) + 1);
    }
    for (const n of perPair.values()) expect(n).toBeLessThanOrEqual(juryHouse.JURY_GOSSIP.newsLines);
    // (2) the spread: retold, so at least one hop on and less sure than a firsthand read; never the Diary Room class.
    for (const { fact } of spread(s)) {
      expect(fact.hops ?? 0).toBeGreaterThanOrEqual(1);
      expect(fact.confidence ?? 1).toBeLessThan(1);
      // the lineage is never one of the excluded classes: no juror holds it as Diary Room content, and it is never a sealed ballot attribution
      // (each excluded class is checked directly on the engine's pass in tests/unit/juryGossipArrivals1609.test.ts)
      expect(npcJurors(s).some((j) => s.engine.knowledge.knownTo(j).some((g) => g.factId === fact.factId && g.pathway === "diary-room")), "never the Diary Room class").toBe(false);
      expect(tellerHoldsItSealed(s.engine.knowledge.knownTo(tellerOf(fact)!), fact.factId!), "never a sealed attribution (read on the teller's own copy, where it would sit)").toBe(false);
    }
    // (3) the player is never a node: every jury-house telling is hidden and out of the player's sight, and none of the news is the player's knowledge.
    for (const x of [...news(s), ...spread(s)]) {
      const ev = log.find((e) => e.id === x.fact.sourceEventId)!;
      expect(ev.witnessSet).not.toContain(PLAYER);
      expect(ev.hidden).toBe(true);
    }
    expect(s.engine.knowledge.knownTo(PLAYER).some((f) => f.factId?.startsWith(JURY_NEWS_PREFIX))).toBe(false);
    // The jury house's record survives a save.
    const before = JSON.stringify(s.sess.live.juryGossip);
    s.sess.restore(JSON.parse(JSON.stringify(s.sess.snapshot())));
    expect(JSON.stringify(s.sess.live.juryGossip)).toBe(before);
  }, 3_600_000);
});
