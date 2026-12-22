import { describe, it, expect } from "vitest";
import { PLAYER } from "../../src/domain/ids";
import { nextMilestone } from "../../src/engine/daySchedule";
import { RELATIONSHIP_CONSTANTS } from "../../src/engine/relationshipConstants";
import { type Stop, playUntil } from "../realpath/playedSeason";
import { NotReached } from "../support/firstSeedWhere";

/**
 * ORW-1535 (the rate call, #4432) and ORW-1604 (an ally is drawn in, not asked), reached by PLAYING. The scripted player plays to the morning of an eviction day, then holds private words
 * all day through the player's channel only (ask for a private word, message after message, ask again when it ends). Nothing hidden is written; private state is only read.
 * (1535) Of the private talks held, a minority is walked in on by a houseguest with a want, not none and not most: the shipped rate is about one in eight a talk, so the band is wide
 * (more than none, at most two in five) because one season holds few talks. (1604) Every houseguest the engine records as DRAWN IN to a private talk is an ally by the engine's own
 * read at that moment (a shared alliance with the partner or the player, a high-trust bond, or the same bloc is what the engine reads, so the check here reads the bond bar and the
 * shared alliances) and was never also asked to go. Roles only.
 */
const evictionMorning = (s: Stop): boolean => {
  const g = s.sess.getGameState() as { daySchedule?: { due: boolean }; pending?: unknown };
  const noms = (s.sess.ceremony?.nominees ?? []) as string[];
  const m = nextMilestone(s.sess.live);
  const h = s.sess.live?.nightDepth ?? 0;
  return !!m && m.beat === "eviction" && !!g.daySchedule && !g.daySchedule.due && !g.pending && noms.length === 2 && !noms.includes(PLAYER) && h >= 6 && h < 8 && !s.sess.houseEventInSession?.();
};

interface Join { id: string; partner: string; drawnIn: boolean; asked: boolean; allyByBond: boolean; allyByAlliance: boolean }

async function privateWordsAllDay(seed: number): Promise<{ talks: number; breakIns: number; joins: Join[] }> {
  const at = await playUntil(seed, evictionMorning, { user: `wf-${seed}`, maxMessages: 400 });
  const noms = at.sess.ceremony.nominees as string[];
  const others = (at.sess.livingIds() as string[]).filter((id) => id !== PLAYER && !noms.includes(id) && id !== at.sess.ceremony.hoh);
  const seenTalks = new Set<number>(), brokenTalks = new Set<number>();
  const joins: Join[] = [], seenJoin = new Set<string>();
  const bar = RELATIONSHIP_CONSTANTS.thresholds.alliance;
  for (let k = 0; k < 160; k++) {
    if (!at.sess.live.talkHold) for (const id of others) if ((await at.call("askToTalkAlone", { npcId: id }))?.outcome === "accepted") break;
    await at.call("noteMessage", { messageId: `rate-${k}` });
    const hold = at.sess.live.talkHold;
    if (hold?.private && hold.since !== undefined) {
      seenTalks.add(hold.since);
      if (hold.brokenIn !== undefined) brokenTalks.add(hold.since);
      for (const [id, j] of Object.entries(hold.joined ?? {}) as Array<[string, { drawnIn?: boolean; answer?: string }]>) {
        const key = `${hold.since}:${id}`;
        if (seenJoin.has(key)) continue;
        seenJoin.add(key);
        const trusts = (a: string, b: string): boolean => { const r = at.sess.rel.peek(a, b); return (r.trust + r.affinity) / 2 >= bar; };
        joins.push({
          id, partner: hold.npc, drawnIn: j.drawnIn === true, asked: j.answer !== undefined,
          allyByBond: trusts(hold.npc, id) || trusts(id, PLAYER),
          allyByAlliance: (at.sess.alliances.shared(id, hold.npc) as unknown[]).length > 0 || (at.sess.alliances.shared(id, PLAYER) as unknown[]).length > 0,
        });
      }
    }
    if ((at.sess.getGameState() as { daySchedule?: { due: boolean } }).daySchedule?.due) break;
  }
  return { talks: seenTalks.size, breakIns: brokenTalks.size, joins };
}

/** The seasons played: the first four that reach an eviction morning (a rate needs several seasons: one holds about five private talks). A season that never reaches it is skipped, not a failure. */
const SEEDS = [1, 2, 3, 4];

describe("private talks, played: the break-in rate (ORW-1535) and who is drawn in (ORW-1604)", () => {
  it("a minority of private talks is walked in on by a want, and a houseguest drawn in is an ally and never asked to go", async () => {
    let talks = 0, breakIns = 0;
    const joins: Join[] = [];
    for (const seed of SEEDS) {
      const r = await privateWordsAllDay(seed).catch((e) => { if (e instanceof NotReached) return null; throw e; });
      if (!r) continue;
      talks += r.talks; breakIns += r.breakIns; joins.push(...r.joins);
    }
    expect(talks, "private talks were held").toBeGreaterThanOrEqual(10);
    expect(breakIns, "some private talks are walked in on by a want").toBeGreaterThan(0);
    expect(breakIns / talks, "but not most: the shipped rate is about one in eight").toBeLessThanOrEqual(0.4);
    const drawn = joins.filter((j) => j.drawnIn);
    expect(drawn.length, "an ally walked in and was drawn in").toBeGreaterThan(0);
    for (const j of drawn) {
      expect(j.asked, "a houseguest drawn in is never also asked to go").toBe(false);
      expect(j.allyByBond || j.allyByAlliance, "the engine draws in an ally (a shared alliance or a high-trust bond; a bloc-mate is the third way)").toBe(true);
    }
  }, 600_000);
});
