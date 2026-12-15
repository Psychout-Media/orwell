import { describe, it, expect } from "vitest";
import { PLAYER } from "../../src/domain/ids";
import { nextMilestone } from "../../src/engine/daySchedule";
import { type Stop, playUntil } from "./playedSeason";
import { firstSeedWhere } from "../support/firstSeedWhere";

/**
 * ORW-1535: a houseguest whose want is pressing may break in on the player's private word, by who they are (`talkWalkIn.ts` breaksIn; ORWELL_TALK_BREAK_IN, default ON). In a played season: the scripted
 * player plays to the morning of an eviction day; from there the test is the player, through the player's channel only: they ask a houseguest for a private word, talk on message after message, and ask
 * again whenever the talk ends, until the eviction is due. Nothing hidden is written. Roles only.
 */
// ORW-1198: no fixed seed. A break-in is a moment only the houseguests make, so the season is scanned for (the hint is the seed that showed one when this was written; CI's seed rescue probes 1..60 when it stops qualifying).
const HINT_SEED = 5;
const evictionMorning = (s: Stop): boolean => {
  const g = s.sess.getGameState() as { daySchedule?: { due: boolean }; pending?: unknown };
  const noms = (s.sess.ceremony?.nominees ?? []) as string[];
  const m = nextMilestone(s.sess.live);
  const h = s.sess.live?.nightDepth ?? 0;
  return !!m && m.beat === "eviction" && !!g.daySchedule && !g.daySchedule.due && !g.pending && noms.length === 2 && !noms.includes(PLAYER) && h >= 6 && h < 8 && !s.sess.houseEventInSession?.();
};

interface BreakIn { msg: number; partner: string; intruder: string; since: number; view: { npc: string; breaksInOn?: string } }

/** Play the eviction day as a player who keeps holding private words. Returns every message on which someone stepped in while the talk was private, and the break-ins the engine recorded. */
async function privateWordsAllDay(on: boolean, seed: number): Promise<{ at: Stop; steppedInOnPrivate: number; breakIns: BreakIn[]; talks: number }> {
  const at = await playUntil(seed, evictionMorning, { user: `wf-${seed}`, maxMessages: 400, ...(on ? {} : { setup: (sess: any) => sess.setTalkBreakInEnabled(false) }) }); // not as shipped: the off arm
  const noms = at.sess.ceremony.nominees as string[];
  const others = (at.sess.livingIds() as string[]).filter((id) => id !== PLAYER && !noms.includes(id) && id !== at.sess.ceremony.hoh);
  const breakIns: BreakIn[] = [];
  let steppedInOnPrivate = 0, talks = 0;
  for (let k = 0; k < 160; k++) {
    if (!at.sess.live.talkHold) for (const id of others) if ((await at.call("askToTalkAlone", { npcId: id }))?.outcome === "accepted") { talks++; break; }
    const before = at.sess.live.talkHold ? { ...at.sess.live.talkHold } : null;
    const roomBefore = new Map<string, string>(at.sess.presence);
    await at.call("noteMessage", { messageId: `talk-${k}` });
    const g = at.sess.getGameState();
    const hold = at.sess.live.talkHold;
    if (g.interruption && before?.private && hold?.private && hold.since === before.since) { // the talk was private before this message and still is: whoever stepped in, stepped into it
      steppedInOnPrivate++;
      if (hold.brokenIn !== undefined) {
        expect(roomBefore.get(hold.brokenIn), "the one who broke in was not already in the talk's room").not.toBe(before.room);
        breakIns.push({ msg: k, partner: before.npc, intruder: hold.brokenIn, since: before.since!, view: g.interruption });
      }
    }
    if (g.daySchedule?.due) break;
  }
  return { at, steppedInOnPrivate, breakIns, talks };
}

describe("a pressing want breaks in on a private word (played season)", () => {
  let foundSeed = HINT_SEED; // the season the flag-on scan settled on; the flag-off arm plays the same one
  it("flag ON: someone breaks in on the player's private word; the reply is told who, with whom; the three of them witnessed it; one break-in a talk at most", async () => {
    const found = await firstSeedWhere(async (seed) => { // the precondition is that the season shows a break-in at all; every claim below is an assertion on the one found
      const r = await privateWordsAllDay(true, seed);
      return r.breakIns.length > 0 ? r : undefined;
    }, { from: 1, to: 60, hint: HINT_SEED, sandbox: (seed) => `wf-${seed}`, what: "a season whose private words are broken in on" });
    foundSeed = found.seed;
    const { at, breakIns, steppedInOnPrivate, talks } = found.at;
    expect(talks).toBeGreaterThan(1);
    expect(breakIns.length, "a houseguest broke in on a private word").toBeGreaterThan(0);
    expect(steppedInOnPrivate, "every step into a private word is a recorded break-in").toBe(breakIns.length);
    expect(new Set(breakIns.map((b) => b.since)).size, "never two break-ins in one talk").toBe(breakIns.length);
    const events = at.engine.events.queryAll();
    for (const b of breakIns) {
      expect(b.view.npc).toBe(at.sess.nameOf(b.intruder));
      expect(b.view.breaksInOn, "the narrator is told whose private word it was (a name the player already knows)").toBe(at.sess.nameOf(b.partner));
      const ev = events.find((e: any) => typeof e.content === "string" && e.content.startsWith(`${at.sess.nameOf(b.intruder)} broke in on the player's private talk with ${at.sess.nameOf(b.partner)}`));
      expect(ev, "a plain witnessed event").toBeTruthy();
      expect([...ev.witnessSet].sort()).toEqual([PLAYER, b.partner, b.intruder].sort());
      expect(ev.hidden ?? false, "the player was there: not secret").toBe(false);
    }
    const view = JSON.stringify(at.sess.getGameState());
    expect(view).not.toMatch(/boldness|brokenIn|urgency/);
  }, 600_000);

  it("flag OFF: nobody steps in on a private word, and no break-in is recorded (as before ORW-1535)", async () => {
    const { at, breakIns, steppedInOnPrivate, talks } = await privateWordsAllDay(false, foundSeed);
    expect(talks).toBeGreaterThan(1);
    expect(steppedInOnPrivate).toBe(0);
    expect(breakIns).toEqual([]);
    expect(at.engine.events.queryAll().some((e: any) => typeof e.content === "string" && e.content.includes("broke in on the player's private talk"))).toBe(false);
  }, 600_000);
});
