import { describe, it, expect } from "vitest";
import { PLAYER } from "../../src/domain/ids";
import { nextMilestone } from "../../src/engine/daySchedule";
import { type Stop, playUntil } from "./playedSeason";
import { NotReached } from "../support/firstSeedWhere";

/**
 * ORW-1603 (ORW-1535 slice 2): the houseguest who broke in on the player's private word may take the partner away; the partner goes only if their own bond to the one who asked beats their bond to the player
 * (ORWELL_TALK_PULL_AWAY, default ON). Played season, the eviction day, as the player through the player's channel only (see talkBreakIn1535.test.ts). Roles only.
 */
const SEEDS = [1, 5, 6, 8, 9];
const evictionMorning = (s: Stop): boolean => {
  const g = s.sess.getGameState() as { daySchedule?: { due: boolean }; pending?: unknown };
  const noms = (s.sess.ceremony?.nominees ?? []) as string[];
  const m = nextMilestone(s.sess.live);
  const h = s.sess.live?.nightDepth ?? 0;
  return !!m && m.beat === "eviction" && !!g.daySchedule && !g.daySchedule.due && !g.pending && noms.length === 2 && !noms.includes(PLAYER) && h >= 6 && h < 8 && !s.sess.houseEventInSession?.();
};

interface Pull { partner: string; intruder: string; pull: "went" | "stayed"; view: { npc: string; breaksInOn?: string; pull?: string }; roomBefore: string; partnerAfter: string; intruderAfter: string; playerAfter: string; holdAfter: unknown; edgeBefore: number; edgeAfter: number; leavesTold: boolean }

async function play(seed: number, on: boolean): Promise<{ at: Stop; pulls: Pull[]; breakIns: number } | null> {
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

describe("a houseguest who broke in takes the partner away, if the partner agrees (played season)", () => {
  it("flag ON: where someone took the partner, both left the player's room together, the talk is over, the player was told and saw it; where the partner stayed, the asker's read cooled", async () => {
    let went = 0, stayed = 0;
    for (const seed of SEEDS) {
      const r = await play(seed, true);
      if (!r) continue;
      const { at, pulls } = r;
      for (const p of pulls) {
        expect(p.view.breaksInOn).toBe(at.sess.nameOf(p.partner));
        if (p.pull === "went") {
          went++;
          expect(p.partnerAfter, "the partner is no longer in the player's room").not.toBe(p.playerAfter);
          expect(p.intruderAfter, "they went together: one place at a time").toBe(p.partnerAfter);
          expect(p.holdAfter, "the private talk is over, not silently continued").toBeUndefined();
          expect(p.leavesTold, "a witnessed event says who left with whom").toBe(true);
        } else {
          stayed++;
          expect(p.partnerAfter, "the partner stayed in the player's room").toBe(p.playerAfter);
          expect(p.leavesTold).toBe(false);
          expect(p.edgeAfter, "the asker's read of the partner cooled").toBeLessThan(p.edgeBefore);
        }
      }
      expect(JSON.stringify(at.sess.getGameState())).not.toMatch(/boldness|brokenIn|urgency|talkPull/);
    }
    expect(went + stayed, "somewhere across the seeds a break-in tried to take the partner away").toBeGreaterThan(0);
    expect(went, "and at least one partner went").toBeGreaterThan(0);
  }, 1_800_000);

  it("flag OFF: a break-in never moves the partner (as slice 1)", async () => {
    for (const seed of SEEDS) {
      const r = await play(seed, false);
      expect(r?.pulls ?? []).toEqual([]);
    }
  }, 1_800_000);
});
