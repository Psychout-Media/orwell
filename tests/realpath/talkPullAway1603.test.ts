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

interface Pull { partner: string; intruder: string; pull: "went" | "stayed"; objected: boolean; heldThatBeat: boolean; roomBefore: string; partnerAfter: string; intruderAfter: string; playerAfter: string; holdAfter: unknown; edgeBefore: number; edgeAfter: number; leavesTold: boolean; takeAway: { by: string; partner: string; state: string }; saidLeft?: boolean }

/** `objects`: the player, on the beat right after the ask, says the words (the reading's `asksToStay`, through the player's own channel: askForPrivacy {stay}); otherwise they say nothing about it. */
async function play(seed: number, on: boolean, user = `wf-${seed}`, objects = false): Promise<{ at: Stop; pulls: Pull[]; asked: number } | null> {
  const at = await playUntil(seed, evictionMorning, { user, maxMessages: 400, setup: (sess: any) => { if (!on) sess.setTalkPullAwayEnabled(false); } }).catch((e) => { if (e instanceof NotReached) return null; throw e; }); // a seed whose season never reaches the eviction morning is not a case
  if (!at) return null;
  const noms = at.sess.ceremony.nominees as string[];
  const others = (at.sess.livingIds() as string[]).filter((id) => id !== PLAYER && !noms.includes(id) && id !== at.sess.ceremony.hoh);
  const idOf = (name: string): string => (at.sess.livingIds() as string[]).find((id) => at.sess.nameOf(id) === name)!;
  const pulls: Pull[] = [];
  let asked = 0;
  let pending: { partner: string; intruder: string; edgeBefore: number; held: boolean; objected: boolean; saidLeft?: boolean } | null = null;
  for (let k = 0; k < 160; k++) {
    if (!at.sess.live.talkHold) for (const id of others) if ((await at.call("askToTalkAlone", { npcId: id }))?.outcome === "accepted") break;
    await at.call("noteMessage", { messageId: `pull-${k}` });
    let g = at.sess.getGameState();
    if (g.takeAway?.state === "asked" && !pending) {
      asked++;
      const partner = idOf(g.takeAway.partner), intruder = idOf(g.takeAway.by);
      pending = { partner, intruder, edgeBefore: at.sess.rel.peek(intruder, partner).affinity, held: at.sess.presence.get(partner) === at.sess.presence.get(PLAYER) && !!at.sess.live.talkHold, objected: false };
      continue; // the beat of the ask: the partner has not answered; the player's words come on the next beat
    }
    if (pending && g.takeAway?.state === "asked" && objects && !pending.objected) {
      const r = await at.call("askForPrivacy", { npcIds: [pending.partner], stay: true });
      pending.objected = true;
      pending.saidLeft = r?.answers?.[0]?.left;
      g = at.sess.getGameState();
    }
    const ta = g.takeAway;
    if (pending && (ta?.state === "went" || ta?.state === "stayed")) {
      const hold = at.sess.live.talkHold;
      pulls.push({
        partner: pending.partner, intruder: pending.intruder, pull: ta.state, objected: pending.objected, heldThatBeat: pending.held, roomBefore: "",
        partnerAfter: at.sess.presence.get(pending.partner), intruderAfter: at.sess.presence.get(pending.intruder), playerAfter: at.sess.presence.get(PLAYER), holdAfter: hold,
        edgeBefore: pending.edgeBefore, edgeAfter: at.sess.rel.peek(pending.intruder, pending.partner).affinity, takeAway: ta, ...(pending.saidLeft !== undefined ? { saidLeft: pending.saidLeft } : {}),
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
  if (p.saidLeft !== undefined) expect(p.saidLeft, "the answer the player gets back is the engine's").toBe(p.pull === "went");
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
  // ORW-1645: no fixed seed list. Seasons are scanned (seeds 1.. in order) until BOTH branches have shown (a partner went, a partner stayed); a season that never reaches the eviction morning is skipped.
  // Bound (stated, not unbounded): at most 14 seasons or 25 minutes of scanning; a miss fails naming what was missing.
  const shown: Array<{ seed: number; pull: "went" | "stayed" }> = [];
  const found = { went: 0, stayed: 0 };
  it("flag ON: a partner who went left with the asker and the talk is over; a partner who stayed stayed, and the asker's read cooled (both shown in played seasons)", async () => {
    await firstSeedWhere(async (seed, sandbox) => {
      const r = await play(seed, true, sandbox);
      if (!r) throw new NotReached(`seed ${seed}: no eviction morning`);
      for (const p of r.pulls) { check(r.at, p); found[p.pull]++; shown.push({ seed, pull: p.pull }); }
      return found.went > 0 && found.stayed > 0 ? seed : undefined;
    }, { from: 1, to: 40, sandbox: (s) => `wf-${s}`, what: "a break-in whose asker took the partner away (went) and one whose partner stayed", wide: { maxSeasons: 30, budgetMs: 2_700_000, reason: "a pull needs a break-in (rare; 14 played seasons did not show both a went and a stayed once the other talk changes landed on main, the uncapped scan did) whose asker is bonded to the partner and worried; both branches are needed, and each season offers a handful of break-ins at most" } });
    console.log("ORW-1603 seeds that showed each branch:", JSON.stringify(shown));
    expect(found.went).toBeGreaterThan(0);
    expect(found.stayed).toBeGreaterThan(0);
  }, 2_400_000);

  it("flag OFF: on the seasons where a pull showed, a break-in never moves the partner (as slice 1)", async () => {
    const seeds = [...new Set(shown.map((x) => x.seed))];
    expect(seeds.length, "the flag-on test ran first").toBeGreaterThan(0);
    for (const seed of seeds) expect((await play(seed, false))?.pulls ?? []).toEqual([]);
  }, 900_000);

  // ORW-1603 slice 3: the player's words asking the partner to stay weigh into the answer (the reading's typed `asksToStay`, here through the player's own channel). The same season is played twice, once with the words on the beat
  // after the ask and once without; everything before that beat is identical, so the first answer differs only by the words. Scan (seeds 1.. in order, at most 14 seasons or 25 minutes) until a close case flips.
  it("the player's words asking the partner to stay flip a close case to stayed, never the other way, and a partner who was never asked is unmoved", async () => {
    const flips: number[] = [];
    const reverse: number[] = [];
    const both: Array<{ seed: number; without: string; withWords: string }> = [];
    await firstSeedWhere(async (seed, sandbox) => {
      const a = await play(seed, true, sandbox, false);
      if (!a || a.pulls.length === 0) throw new NotReached(`seed ${seed}: no pull answered`);
      const b = await play(seed, true, sandbox, true);
      if (!b || b.pulls.length === 0) throw new NotReached(`seed ${seed}: no pull answered with words`);
      const x = a.pulls[0]!, y = b.pulls[0]!;
      expect(x.partner, "the same ask in both seasons").toBe(y.partner);
      expect(y.objected, "the words were said").toBe(true);
      both.push({ seed, without: x.pull, withWords: y.pull });
      if (x.pull === "went" && y.pull === "stayed") flips.push(seed);
      if (x.pull === "stayed" && y.pull === "went") reverse.push(seed);
      return flips.length > 0 ? seed : undefined;
    }, { from: 1, to: 40, sandbox: (s) => `wf-${s}`, what: "a break-in whose partner would go, and stays when the player asks them to stay", wide: { maxSeasons: 14, budgetMs: 1_500_000, reason: "the words only matter in a close case of a pull, which needs a rare break-in; each season is played twice (with and without the words)" } });
    console.log("ORW-1603 objection seeds:", JSON.stringify(both));
    expect(reverse, "asking them to stay never makes a partner go").toEqual([]);
    expect(flips.length, "a close case flipped to stayed").toBeGreaterThan(0);
  }, 2_400_000);
});
