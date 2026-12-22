import { describe, it, expect } from "vitest";
import { PLAYER } from "../../src/domain/ids";
import { nextMilestone } from "../../src/engine/daySchedule";
import { type Stop, playUntil } from "./playedSeason";
import { NotReached, firstSeedWhere } from "../support/firstSeedWhere";

/**
 * ORW-1603 (ORW-1535 slice 2): the houseguest who broke in on the player's private word may take the partner away; the partner goes only if their own bond to the one who asked beats their bond to the player
 * (ORWELL_TALK_PULL_AWAY, default ON). Played season, the eviction day, as the player through the player's channel only (see talkBreakIn1535.test.ts). Roles only.
 */
const evictionMorning = (s: Stop): boolean => {
  const g = s.sess.getGameState() as { daySchedule?: { due: boolean }; pending?: unknown };
  const noms = (s.sess.ceremony?.nominees ?? []) as string[];
  const m = nextMilestone(s.sess.live);
  const h = s.sess.live?.nightDepth ?? 0;
  return !!m && m.beat === "eviction" && !!g.daySchedule && !g.daySchedule.due && !g.pending && noms.length === 2 && !noms.includes(PLAYER) && h >= 6 && h < 8 && !s.sess.houseEventInSession?.();
};

interface Pull { partner: string; intruder: string; pull: "went" | "stayed"; heldThatBeat: boolean; roomBefore: string; partnerAfter: string; intruderAfter: string; playerAfter: string; holdAfter: unknown; edgeBefore: number; edgeAfter: number; leavesTold: boolean; takeAway: { by: string; partner: string; state: string }}

/** Plays the eviction morning as the player, who never says the words asking the partner to stay (that arm is in the unit lane); records each pull the engine answered. */
async function play(seed: number, on: boolean): Promise<{ at: Stop; pulls: Pull[]; asked: number } | null> {
  // not as shipped: the flag-off control, to show a break-in never moves the partner without the pull (slice 1 behaviour)
  const at = await playUntil(seed, evictionMorning, { user: `wf-${seed}`, maxMessages: 400, setup: (sess: any) => { if (!on) sess.setTalkPullAwayEnabled(false); } }).catch((e) => { if (e instanceof NotReached) return null; throw e; }); // a seed whose season never reaches the eviction morning is not a case
  if (!at) return null;
  const noms = at.sess.ceremony.nominees as string[];
  const others = (at.sess.livingIds() as string[]).filter((id) => id !== PLAYER && !noms.includes(id) && id !== at.sess.ceremony.hoh);
  const idOf = (name: string): string => (at.sess.livingIds() as string[]).find((id) => at.sess.nameOf(id) === name)!;
  const pulls: Pull[] = [];
  let asked = 0;
  let pending: { partner: string; intruder: string; edgeBefore: number; held: boolean} | null = null;
  for (let k = 0; k < 160; k++) {
    if (!at.sess.live.talkHold) for (const id of others) if ((await at.call("askToTalkAlone", { npcId: id }))?.outcome === "accepted") break;
    await at.call("noteMessage", { messageId: `pull-${k}` });
    const g = at.sess.getGameState();
    if (g.takeAway?.state === "asked" && !pending) {
      asked++;
      const partner = idOf(g.takeAway.partner), intruder = idOf(g.takeAway.by);
      pending = { partner, intruder, edgeBefore: at.sess.rel.peek(intruder, partner).affinity, held: at.sess.presence.get(partner) === at.sess.presence.get(PLAYER) && !!at.sess.live.talkHold };
      continue; // the beat of the ask: the partner has not answered; the next beat settles it
    }
    const ta = g.takeAway;
    if (pending && (ta?.state === "went" || ta?.state === "stayed")) {
      const hold = at.sess.live.talkHold;
      pulls.push({
        partner: pending.partner, intruder: pending.intruder, pull: ta.state, heldThatBeat: pending.held, roomBefore: "",
        partnerAfter: at.sess.presence.get(pending.partner), intruderAfter: at.sess.presence.get(pending.intruder), playerAfter: at.sess.presence.get(PLAYER), holdAfter: hold,
        edgeBefore: pending.edgeBefore, edgeAfter: at.sess.rel.peek(pending.intruder, pending.partner).affinity, takeAway: ta,
        leavesTold: at.engine.events.queryAll().some((e: any) => typeof e.content === "string" && e.content.startsWith(`${ta.by} took ${ta.partner} away from the player's private talk`)),
      });
      pending = null;
    } else if (pending && !ta) pending = null; // the talk ended before the partner answered
    if (g.daySchedule?.due) break;
  }
  return { at, pulls, asked };
}

/** The checks each pull must pass, whichever branch it took. */
function check(at: Stop, p: Pull): void {
  expect(p.takeAway.partner).toBe(at.sess.nameOf(p.partner));
  expect(p.heldThatBeat, "on the beat of the ask the partner stayed put with the talk held: nobody moves until the engine has decided").toBe(true);
  if (p.pull === "went") {
    expect(p.partnerAfter, "the partner is no longer in the player's room").not.toBe(p.playerAfter);
    expect(p.intruderAfter, "they went together: one place at a time").toBe(p.partnerAfter);
    expect(p.holdAfter, "the private talk is over, not silently continued").toBeUndefined();
    expect(p.leavesTold, "a witnessed event says who left with whom").toBe(true);
  } else {
    expect(p.partnerAfter, "the partner stayed in the player's room").toBe(p.playerAfter);
    expect(p.leavesTold).toBe(false);
    expect(p.edgeAfter, "the asker's read of the partner cooled").toBeLessThan(p.edgeBefore);
  }
  expect(JSON.stringify(at.sess.getGameState())).not.toMatch(/boldness|brokenIn|urgency|talkPull/);
}

describe("a houseguest who broke in takes the partner away, if the partner agrees (played season)", () => {
  // ORW-1645 / ORW-1198: no fixed seed list. A pull is a moment only the houseguests make (a break-in by one bonded to the partner, then the partner's own choice), so it is scanned for; a season that never reaches the
  // eviction morning is skipped. ONE scan for any pull of either kind (hint 16 then 2, the default bound, sandbox `wf-<seed>`): a 'went' is rare (a few percent of seasons) and a scan that needs one stops being reachable when the
  // played seasons shift, so this file checks whichever kinds the season shows. The rare branch and the player's-words flip are proven in the unit lane, on a prepared close case driven through the same session code
  // (tests/unit/talkPullAwayWired1603.test.ts): went end to end (same other room, no hold left, the witnessed event, the narrator's takeAway), the same case going without the words and staying with them, and a partner never asked unmoved.
  // ORW-1786: each test finds its own season (no module state, so either runs alone, in any order), and the scan is `wide`: a pull shows in few seasons, and reversed from seed 60 the default five-season bound ran out
  // before one (the nightly seed-reverse run, 2026-12-21).
  const WIDE = { maxSeasons: 60, budgetMs: 900_000, reason: "a pull needs a break-in by one bonded to the partner and then the partner's own answer, which a few percent of played seasons show; in reverse order the default five-season bound ends before one" } as const;
  const pullSeed = (kinds?: Set<string>) => firstSeedWhere(async (sd) => {
    const r = await play(sd, true); // the sandbox is `wf-${sd}`, the name the scan passes below
    if (!r) throw new NotReached(`seed ${sd}: no eviction morning`);
    if (r.pulls.length === 0) return undefined;
    for (const p of r.pulls) { check(r.at, p); kinds?.add(p.pull); }
    return sd;
  }, { from: 1, to: 60, hint: [16, 2], sandbox: (sd) => `wf-${sd}`, what: "a break-in whose partner was asked to go with the asker and answered (went or stayed)", wide: WIDE });

  it("flag ON: a pull that was answered (went or stayed) passes the checks for its kind (shown in a played season)", async () => {
    const kinds = new Set<string>();
    await pullSeed(kinds);
    expect(kinds.size, "at least one pull was answered").toBeGreaterThan(0);
  }, 2_400_000);

  it("flag OFF: on the seasons where a pull showed, a break-in never moves the partner (as slice 1)", async () => {
    const found = await pullSeed(); // the season where the flag-on game shows a pull, found here and not carried from the other test
    expect(found.seed).toBeGreaterThan(0);
    expect((await play(found.seed, false))?.pulls ?? []).toEqual([]);
  }, 2_400_000);
});
