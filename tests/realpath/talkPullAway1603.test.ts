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

interface Pull { partner: string; intruder: string; pull: "went" | "stayed"; view: { npc: string; breaksInOn?: string; pull?: string }; roomBefore: string; partnerAfter: string; intruderAfter: string; playerAfter: string; holdAfter: unknown; edgeBefore: number; edgeAfter: number; leavesTold: boolean }

async function play(seed: number, on: boolean): Promise<{ at: Stop; pulls: Pull[]; breakIns: number } | null> {
  // not as shipped: the flag-off control, to show a break-in never moves the partner without the pull (slice 1 behaviour)
  const at = await playUntil(seed, evictionMorning, { user: `wf-${seed}`, maxMessages: 400, setup: (sess: any) => { if (!on) sess.setTalkPullAwayEnabled(false); } }).catch((e) => { if (e instanceof NotReached) return null; throw e; }); // a seed whose season never reaches the eviction morning is not a case
  if (!at) return null;
  const noms = at.sess.ceremony.nominees as string[];
  const others = (at.sess.livingIds() as string[]).filter((id) => id !== PLAYER && !noms.includes(id) && id !== at.sess.ceremony.hoh);
  const pulls: Pull[] = [];
  let breakIns = 0;
  for (let k = 0; k < 160; k++) {
    if (!at.sess.live.talkHold) for (const id of others) if ((await at.call("askToTalkAlone", { npcId: id }))?.outcome === "accepted") break;
    const before = at.sess.live.talkHold ? { ...at.sess.live.talkHold } : null;
    const edgeBeforeOf = (a: string, b: string): number => at.sess.rel.peek(a, b).affinity;
    const eb = new Map<string, number>();
    for (const id of at.sess.livingIds() as string[]) if (before) eb.set(id, edgeBeforeOf(id, before.npc));
    await at.call("noteMessage", { messageId: `pull-${k}` });
    const g = at.sess.getGameState();
    const hold = at.sess.live.talkHold;
    const i = g.interruption;
    if (i?.breaksInOn !== undefined && before?.private) {
      breakIns++;
      const intruderId = (at.sess.livingIds() as string[]).find((id) => at.sess.nameOf(id) === i.npc)!;
      if (i.pull) pulls.push({
        partner: before.npc, intruder: intruderId, pull: i.pull, view: i, roomBefore: before.room,
        partnerAfter: at.sess.presence.get(before.npc), intruderAfter: at.sess.presence.get(intruderId), playerAfter: at.sess.presence.get(PLAYER), holdAfter: hold,
        edgeBefore: eb.get(intruderId)!, edgeAfter: at.sess.rel.peek(intruderId, before.npc).affinity,
        leavesTold: at.engine.events.queryAll().some((e: any) => typeof e.content === "string" && e.content.startsWith(`${i.npc} took ${at.sess.nameOf(before.npc)} away from the player's private talk`)),
      });
    }
    if (g.daySchedule?.due) break;
  }
  return { at, pulls, breakIns };
}

/** The checks each pull must pass, whichever branch it took. */
function check(at: Stop, p: Pull): void {
  expect(p.view.breaksInOn).toBe(at.sess.nameOf(p.partner));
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
  // ORW-1645 / ORW-1198: no fixed seed list. A pull is a moment only the houseguests make (a break-in by one bonded to the partner, then the partner's own choice), so it is scanned for, one scan per branch
  // (a partner went; a partner stayed), each in its own played seasons; a season that never reaches the eviction morning is skipped. Each scan names its hint (the seed that showed the branch when this was
  // written), so the usual run plays one season each; when a hint stops qualifying CI's seed rescue (ci/seed-scan-rescue.mjs) probes 1..60 and re-runs against the index. The default bound applies.
  const shown: Array<{ seed: number; pull: "went" | "stayed" }> = [];
  const branch = (kind: "went" | "stayed", hint: number) => async () => {
    const found = await firstSeedWhere(async (sd) => {
      const r = await play(sd, true); // the sandbox is `wf-${sd}`, the name the scan passes below
      if (!r) throw new NotReached(`seed ${sd}: no eviction morning`);
      const mine = r.pulls.filter((x) => x.pull === kind);
      if (mine.length === 0) return undefined;
      for (const p of mine) check(r.at, p);
      return sd;
    }, { from: 1, to: 60, hint, sandbox: (sd) => `wf-${sd}`, what: `a break-in whose ${kind === "went" ? "asker took the partner away (went)" : "partner stayed (stayed)"}` });
    shown.push({ seed: found.seed, pull: kind });
  };
  it("flag ON: a partner who went left with the asker and the talk is over (shown in a played season)", branch("went", 2), 2_400_000);
  it("flag ON: a partner who stayed stayed, and the asker's read cooled (shown in a played season)", branch("stayed", 27), 2_400_000);

  it("flag OFF: on the seasons where a pull showed, a break-in never moves the partner (as slice 1)", async () => {
    const seeds = [...new Set(shown.map((x) => x.seed))];
    expect(seeds.length, "the flag-on test ran first").toBeGreaterThan(0);
    for (const seed of seeds) expect((await play(seed, false))?.pulls ?? []).toEqual([]);
  }, 900_000);
});
