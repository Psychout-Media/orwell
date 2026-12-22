import { describe, it, expect } from "vitest";
import { PLAYER } from "../../src/domain/ids";
import { nextMilestone } from "../../src/engine/daySchedule";
import { type Stop, playUntil } from "../realpath/playedSeason";
import { NotReached } from "../support/firstSeedWhere";

/**
 * ORW-1535 (the rate call, #4432) and ORW-1604 (an ally is drawn in, not asked), reached by PLAYING. The scripted player plays to the morning of an eviction day, then holds private words
 * all day through the player's channel only (ask for a private word, message after message, ask again when it ends). Nothing hidden is written; private state is only read.
 * (1535) Of the private talks held, a minority is walked in on by a houseguest with a want, not none and not most: the shipped rate is about one in eight a talk, so the band is wide
 * (more than none, at most two in five). Break-ins are counted from the engine's recorded events. (1604) The engine's draw-in (a bloc-mate, a shared alliance or a high-trust bond) is private
 * and its reason is not recorded, so what is asserted is the exact part: some houseguest is drawn in, and nobody drawn in is also asked to go. Seasons are scanned in order, up to a bound,
 * until there are at least ten talks, a break-in and a draw-in. Roles only.
 */
/* eslint-disable @typescript-eslint/no-explicit-any */
const evictionMorning = (s: Stop): boolean => {
  const g = s.sess.getGameState() as { daySchedule?: { due: boolean }; pending?: unknown };
  const noms = (s.sess.ceremony?.nominees ?? []) as string[];
  const m = nextMilestone(s.sess.live);
  const h = s.sess.live?.nightDepth ?? 0;
  return !!m && m.beat === "eviction" && !!g.daySchedule && !g.daySchedule.due && !g.pending && noms.length === 2 && !noms.includes(PLAYER) && h >= 6 && h < 8 && !s.sess.houseEventInSession?.();
};

interface Season { talks: number; breakIns: number; drawn: number; drawnAndAsked: number }

/** Plays the eviction day as a player who keeps holding private words. Talks are keyed by their start hour AND partner (two back-to-back talks at one hour stay two); break-ins are counted from the engine's own recorded events. */
async function privateWordsAllDay(seed: number): Promise<Season> {
  const at = await playUntil(seed, evictionMorning, { user: `wf-${seed}`, maxMessages: 400 });
  const noms = at.sess.ceremony.nominees as string[];
  const others = (at.sess.livingIds() as string[]).filter((id) => id !== PLAYER && !noms.includes(id) && id !== at.sess.ceremony.hoh);
  const talks = new Set<string>(), joined = new Map<string, { drawnIn: boolean; asked: boolean }>();
  const eventsBefore = at.engine.events.queryAll().length;
  for (let k = 0; k < 160; k++) {
    if (!at.sess.live.talkHold) for (const id of others) if ((await at.call("askToTalkAlone", { npcId: id }))?.outcome === "accepted") break;
    await at.call("noteMessage", { messageId: `rate-${k}` });
    const hold = at.sess.live.talkHold;
    if (hold?.private && hold.since !== undefined) {
      talks.add(`${hold.since}:${hold.npc}`);
      for (const [id, j] of Object.entries(hold.joined ?? {}) as Array<[string, { drawnIn?: boolean; answer?: string }]>) {
        const key = `${hold.since}:${hold.npc}:${id}`;
        const prev = joined.get(key);
        joined.set(key, { drawnIn: (prev?.drawnIn ?? false) || j.drawnIn === true, asked: (prev?.asked ?? false) || j.answer !== undefined });
      }
    }
    if ((at.sess.getGameState() as { daySchedule?: { due: boolean } }).daySchedule?.due) break;
  }
  const breakIns = at.engine.events.queryAll().slice(eventsBefore).filter((e: any) => typeof e.content === "string" && e.content.includes("broke in on the player's private talk with")).length;
  const all = [...joined.values()];
  return { talks: talks.size, breakIns, drawn: all.filter((j) => j.drawnIn).length, drawnAndAsked: all.filter((j) => j.drawnIn && j.asked).length };
}

/** The seasons are scanned in order, up to a bound, until the evidence is in. */
const SCAN_TO = 16, WANT_TALKS = 10; // ORW-1784: 16 (the seeded games moved; seeds 1-8 hold no ally walk-in)

describe("private talks, played: the break-in rate (ORW-1535) and who is drawn in (ORW-1604)", () => {
  it("a minority of private talks is walked in on by a want, and nobody drawn in is also asked to go", async () => {
    const tot: Season = { talks: 0, breakIns: 0, drawn: 0, drawnAndAsked: 0 };
    const tried: string[] = [];
    for (let seed = 1; seed <= SCAN_TO && !(tot.talks >= WANT_TALKS && tot.breakIns > 0 && tot.drawn > 0); seed++) {
      const r = await privateWordsAllDay(seed).catch((e) => { if (e instanceof NotReached) return null; throw e; }); // a season that never reaches an eviction morning is not a case
      tried.push(`${seed}:${r ? `${r.talks}/${r.breakIns}/${r.drawn}` : "-"}`);
      if (!r) continue;
      tot.talks += r.talks; tot.breakIns += r.breakIns; tot.drawn += r.drawn; tot.drawnAndAsked += r.drawnAndAsked;
    }
    const why = `seasons tried (seed:talks/breakIns/drawnIn): ${tried.join(" ")}`;
    expect(tot.talks, `private talks were held; ${why}`).toBeGreaterThanOrEqual(WANT_TALKS);
    expect(tot.breakIns, `some private talks are walked in on by a want; ${why}`).toBeGreaterThan(0);
    expect(tot.drawn, `an ally walked in and was drawn in; ${why}`).toBeGreaterThan(0);
    expect(tot.breakIns / tot.talks, `not most talks: the shipped rate is about one in eight; ${why}`).toBeLessThanOrEqual(0.4);
    expect(tot.drawnAndAsked, "a houseguest the partner drew in is never also asked to go").toBe(0);
  }, 600_000);
});
