import { describe, it, expect, afterEach } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { resolvePending } from "../../features/support/answerPending";
import { nextMilestone } from "../../src/engine/daySchedule";
import { PLAYER } from "../../src/domain/ids";
import { BREAK_IN, boldnessOf, breakInWill } from "../../src/engine/talkWalkIn";

/**
 * ORW-1535: a houseguest with business that cannot wait can break in on a private word, rarely, with a reason, once per talk, and the board says so (the narrator shows it). Roles only.
 * The real session is parked at a quiet moment, the player asks a houseguest for a private word, and the clock is set to the hours before the next event.
 */
afterEach(() => GameSessionAdapter.setTimeOfDayEnabled(null));
const SEEDS = [3, 13, 17, 21, 25, 5, 8, 11];

function privateTalk(seed: number, archetype: string, hoursBefore: number): any | null {
  GameSessionAdapter.setTimeOfDayEnabled(true);
  const s = new GameSessionRegistry().sandboxFor(`bi1535-${archetype}-${hoursBefore}-${seed}`).session as any;
  s.createCharacter({ playerName: "P", seed });
  s.setPerConversationClockEnabled(true); s.setHangOutEnabled(true); s.setDesireClockEnabled(true);
  let ok = false;
  for (let i = 0; i < 800 && !ok; i++) {
    const v = s.advanceGame(); if (v.pending) resolvePending(v.pending, (r: any) => void s.submitDecision(r));
    const st = s.getGameState();
    if (st.daySchedule && st.daySchedule.due === false && !st.pending && s.live.hoh !== undefined) ok = true;
  }
  if (!ok) return null;
  s.noteMessage({ messageId: "m1" });
  const partner = s.livingIds().find((x: string) => x !== PLAYER);
  s.askToTalkAlone({ npcId: partner, private: true });
  if (!s.live.talkHold?.private) return null; // the houseguest did not agree to a private word on this seed
  for (const n of s.house.npcs) { n.character.archetype = archetype; n.character.strategyStyle = "strategic"; } // a neutral style (no boldness shift), so the archetype alone is what is tested
  const m = nextMilestone(s.live);
  if (!m) return null;
  s.live.nightDepth = m.targetHour - hoursBefore;
  s.live.talkHold.until = s.absHour() + 2; // the talk is still going
  return s;
}
const others = (s: any) => s.livingIds().filter((x: string) => x !== PLAYER && x !== s.live.talkHold.npc);
const breakIns = (archetype: string, hoursBefore: number): number => SEEDS.reduce((n, seed) => { const s = privateTalk(seed, archetype, hoursBefore); return n + ((s && (s.desireApproach(others(s)) as any)?.breakIn) ? 1 : 0); }, 0);

describe("ORW-1535: a houseguest breaking in on a private word (pure)", () => {
  it("only with a deadline close, never without one, and the shy almost never", () => {
    expect(breakInWill(0.9, null, 0)).toBe(false);
    expect(breakInWill(0.9, BREAK_IN.withinHours + 0.1, 0)).toBe(false);
    expect(breakInWill(0.9, 1, 0.1)).toBe(true);
    expect(breakInWill(0.9, 1, 0.9)).toBe(false);
    expect(boldnessOf("peacemaker", undefined)).toBeLessThan(boldnessOf("hothead", undefined));
    expect(BREAK_IN.base * boldnessOf("peacemaker", undefined) ** 2).toBeLessThan(0.05);
  });
});

describe("ORW-1535: through a real session", () => {
  it("a bold houseguest with the deadline an hour away breaks into a private word; before this, nobody ever did", () => {
    expect(breakIns("hothead", 1)).toBeGreaterThan(0);
  });
  it("it is rare: a peaceable houseguest at the same urgency does not, and a bold one with the deadline far off does not", () => {
    expect(breakIns("peacemaker", 1)).toBe(0);
    expect(breakIns("hothead", 4)).toBe(0);
  });
  it("only once per talk, and the board shows it (so the narrator can) while the partner and the talk stay", () => {
    let shown = 0;
    for (const seed of SEEDS) {
      const s = privateTalk(seed, "hothead", 1); if (!s) continue;
      const first = s.desireApproach(others(s)) as any;
      if (!first?.breakIn) continue;
      const partner = s.live.talkHold.npc;
      for (let i = 0; i < 40; i++) {
        s.advanceClockPerConversation();
        const b = s.getGameState();
        if (b.interruption?.breaksIn) { shown++; expect(typeof b.interruption.npc).toBe("string"); expect(b.interruption.npc).not.toMatch(/^npc[-:]/); break; }
      }
      if (s.live.talkHold?.brokeIn) {
        expect(s.live.talkHold.npc, "the partner is still the one in the talk").toBe(partner);
        expect(s.desireApproach(others(s)), "a second break-in in the same talk never happens").toBeNull();
      }
    }
    expect(shown, "at least one seed showed the break-in on the board").toBeGreaterThan(0);
  });
});

describe("ORW-1535 review: a break-in reached through a wait (hangOut) is still the talk's one break-in", () => {
  it("the wait's approach marks the talk as broken into, so no second break-in or pull-away follows", () => {
    let viaWait = 0;
    for (const seed of SEEDS) {
      const s = privateTalk(seed, "hothead", 1); if (!s) continue;
      const pick = s.desireApproach.bind(s);
      let broke = false;
      s.desireApproach = (ids: string[]) => { const r = pick(ids); if (r?.breakIn && !r.capped) broke = true; return r; };
      s.hangOut({ maxMinutes: 60 });
      if (!broke) continue;
      viaWait++;
      expect(s.live.talkHold?.brokeIn, "the wait spent the talk's break-in (and the talk is still on)").toBe(true);
      expect(s.desireApproach(others(s)), "a second break-in in the same talk never happens").toBeNull();
      expect(s.live.talkPull, "a pull-away cannot follow the break-in").toBeUndefined();
    }
    expect(viaWait, "a wait reached a break-in on some seed").toBeGreaterThan(0);
  });
});
