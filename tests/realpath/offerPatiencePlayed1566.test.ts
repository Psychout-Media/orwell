import { describe, it, expect } from "vitest";
import { playSeason } from "../support/whatFired/player";
import { PLAYER } from "../../src/domain/ids";
import { firstSeedWhere } from "../support/firstSeedWhere";

/**
 * ORW-1566: ORW-963 (an unanswered deal offer or vote pitch stands as long as that houseguest's patience, not a fixed week) reached through a PLAYED season: the scripted talking
 * player of the nightly report plays on (no model, seeded); the offers are the houseguests' own; nothing is written to the live state. Each offer is followed from the day it was made to the
 * day it left, and what the player was told at the end (a witnessed line) is read from the event record. Roles only.
 *
 * ORW-1645: the offers are the houseguests', so the seasons are scanned with no hint and every closed offer of every season played is judged; the scan stops once the sample holds
 * two offers taken as a no, one of them inside the week it was made.
 */
interface Offer { id: string; from: string; kind: string; madeWeek: number; madeDay?: number }
interface Closed { slot: string; line: "withdrawn" | "lapsed" | "other"; daysOpen: number; patience: number; sameWeek: boolean }

describe("ORW-963 REAL PATH: how long an unanswered offer stands", () => {
  it("an offer the player never answered is taken as a no once its offerer's patience runs out, and a lapse only comes with the week", async () => {
    const closed: Closed[] = [];
    const seen: string[] = [];
    const enough = (): boolean => { const w = closed.filter((c) => c.line === "withdrawn"); return w.length >= 2 && w.some((c) => c.sameWeek); };
    await firstSeedWhere(async (seed, sandbox) => {
      const tracked = new Map<string, { slot: string; o: Offer; last: number; week: number; n0: number }>();
      const lines = (engine: any, name: string, from: number): string[] => engine.events.queryAll().slice(from).filter((e: any) => e.witnessSet.includes(PLAYER) && !e.hidden && e.content.includes(name)).map((e: any) => String(e.content));
      await playSeason({
        user: sandbox, seed, maxMessages: 900,
        watch: ({ sess, engine }) => {
          const L = sess.live;
          const day = L.dayNumber ?? L.week;
          for (const slot of ["dealOffer", "votePitch"] as const) {
            const o = L[slot] as Offer | undefined;
            if (o && !tracked.has(o.id)) tracked.set(o.id, { slot, o: { ...o }, last: day, week: L.week, n0: engine.events.queryAll().length });
            if (o && tracked.has(o.id)) { const t = tracked.get(o.id)!; t.last = day; t.week = L.week; if (o.madeDay !== undefined) t.o.madeDay = o.madeDay; }
          }
          const live = new Set([L.dealOffer?.id, L.votePitch?.id]);
          for (const [id, t] of [...tracked]) {
            if (live.has(id)) continue;
            tracked.delete(id);
            const mine = lines(engine, sess.nameOf(t.o.from), t.n0).filter((c) => /offer/.test(c));
            const withdrawn = mine.some((c) => /silence about the .* offer as a no/.test(c));
            const lapsed = mine.some((c) => /offer to .* lapsed unanswered/.test(c));
            closed.push({ slot: t.slot, line: withdrawn ? "withdrawn" : lapsed ? "lapsed" : "other", daysOpen: day - (t.o.madeDay ?? t.last), patience: sess.pitchPatienceOf(t.o.from), sameWeek: L.week === t.o.madeWeek });
          }
          return enough();
        },
      });
      seen.push(`${seed}:${closed.length}`);
      return enough() ? seed : undefined;
    }, { from: 1, to: 12, sandbox: (s) => `orw1566-offer-${s}`, what: "two unanswered offers taken as a no, one inside its own week", wide: { maxSeasons: 8, budgetMs: 1_500_000, reason: "the claim is on the offers a sample of seasons closes: each season adds its own until two were taken as a no (the old fixed sample was four seasons)" } });
    const ctx = `${JSON.stringify(closed)} (seeds ${seen.join(" ")})`;
    const withdrawn = closed.filter((c) => c.line === "withdrawn");
    expect(withdrawn.length, `offers were taken as a no in play ${ctx}`).toBeGreaterThanOrEqual(2);
    for (const c of withdrawn) expect(c.daysOpen, `no offerer gave up before their own patience ${ctx}`).toBeGreaterThanOrEqual(c.patience);
    expect(withdrawn.some((c) => c.sameWeek), `an impatient offerer gave up inside the week the offer was made ${ctx}`).toBe(true);
    for (const c of closed.filter((x) => x.line === "lapsed")) expect(c.sameWeek, `a lapse comes with the week ${ctx}`).toBe(false);
  }, 1_800_000);
});
