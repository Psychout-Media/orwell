import { describe, it, expect, afterEach, vi } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { resolvePending } from "../../features/support/answerPending";
import { HANGOUT, hangOutPace, runHangOut, type HangOutProbes } from "../../src/engine/hangOut";
import { SeededRandom } from "../../src/adapters/random/SeededRandom";
import { PLAYER, type EntityId } from "../../src/domain/ids";

/**
 * ORW-889. (A) A whisper or a row the player only WATCHED moves how the two feel about each other, both ways, through the ordinary update rule (so each holder's own character sizes it).
 * (B) An open hang-out has no fixed length: about 30 game minutes on average, longer or shorter with the personalities in company. Roles only.
 */
function parked(seed: number, user: string, quiet = true) {
  GameSessionAdapter.setTimeOfDayEnabled(true);
  const sb = new GameSessionRegistry().sandboxFor(user);
  const s = sb.session as GameSessionAdapter;
  s.createCharacter({ playerName: "P", seed });
  if (quiet) { s.setDesireClockEnabled(false); s.setWantMovementEnabled(false); s.setMorningApproachEnabled(false); s.setMoodApproachEnabled(false); s.setApproachMemoryEnabled(false); s.setNpcTellsEnabled(false); }
  s.setPerConversationClockEnabled(true); s.setHangOutEnabled(true);
  for (let i = 0; i < 600; i++) {
    const v = s.advanceGame();
    if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req));
    const st = s.getGameState() as { daySchedule?: { due: boolean }; pending?: unknown };
    if (st.daySchedule && st.daySchedule.due === false && !st.pending && (s.snapshot().live as unknown as { hoh?: string }).hoh !== undefined) return { sb, s };
  }
  return null;
}
afterEach(() => { GameSessionAdapter.setTimeOfDayEnabled(false); vi.restoreAllMocks(); });

type Move = { holder: EntityId; other: EntityId; impact: { affinity?: number; trust?: number; threat?: number } };

describe("ORW-889: a watched whisper or row moves the two watched", () => {
  it("folds both directions for a whisper (warmer) and a row (sourer), nothing for one person crossing, and no one else's edge", () => {
    const got = new Set<string>();
    for (let seed = 1; seed <= 300 && got.size < 3; seed++) {
      const g = parked(seed, `fold${seed}`); if (!g) continue;
      const rel = g.sb.engine.relationships;
      for (let i = 0; i < 12; i++) {
        const moves: Move[] = [];
        const real = rel.applyImpactDirected.bind(rel);
        const spy = vi.spyOn(rel, "applyImpactDirected").mockImplementation((holder, other, impact, rng) => { moves.push({ holder, other, impact }); real(holder, other, impact, rng); });
        const before = g.sb.engine.events.queryAll().length;
        const r = g.s.hangOut();
        spy.mockRestore();
        if (r.stopReason === "observed") {
          const kind = r.detail!.kind!;
          const ev = g.sb.engine.events.queryAll()[before]!;
          got.add(kind);
          if (kind === "someone-moved") expect(moves, "one person crossing the house is not a scene between two").toHaveLength(0);
          else {
            expect(moves, `${kind}: exactly the two directed edges`).toHaveLength(2);
            const [x, y] = moves as [Move, Move];
            expect([x.holder, x.other]).toEqual([y.other, y.holder]);
            expect(x.holder).not.toBe(PLAYER);
            expect(x.other).not.toBe(PLAYER);
            expect(ev.witnessSet).toEqual(expect.arrayContaining([x.holder, x.other, PLAYER]));
            for (const m of moves) {
              if (kind === "argument") { expect(m.impact.affinity!).toBeLessThan(0); expect(m.impact.threat!).toBeGreaterThan(0); }
              else { expect(m.impact.affinity!).toBeGreaterThan(0); expect(m.impact.trust!).toBeGreaterThan(0); }
            }
            const bonds = (g.s.snapshot().live as unknown as { bonds?: Record<string, { history: number }> }).bonds ?? {};
            expect(bonds[`${x.holder}|${x.other}`]?.history ?? 0, "the pair's shared history records it").toBeGreaterThan(0);
            expect(bonds[`${x.other}|${x.holder}`]?.history ?? 0).toBeGreaterThan(0);
          }
          break;
        }
        if (r.stopReason === "event-due" || r.stopReason === "bedtime") break;
      }
    }
    expect([...got].sort()).toEqual(["argument", "overheard-whisper", "someone-moved"]);
  }, 600_000);

  it("is seeded: the same game and the same calls leave the same edges", () => {
    const run = (user: string): string => {
      for (let seed = 1; seed <= 300; seed++) {
        const g = parked(seed, `${user}${seed}`); if (!g) continue;
        const rel = g.sb.engine.relationships;
        for (let i = 0; i < 12; i++) {
          const moved = vi.spyOn(rel, "applyImpactDirected");
          const r = g.s.hangOut();
          const pairs = moved.mock.calls.map(([holder, other]) => [holder, other] as const);
          moved.mockRestore();
          if (r.stopReason === "observed" && r.detail!.kind !== "someone-moved") return JSON.stringify([seed, r.detail, pairs.map(([h, o]) => [h, o, rel.edge(h, o)])]);
          if (r.stopReason === "event-due" || r.stopReason === "bedtime") break;
        }
      }
      return "";
    };
    const a = run("a");
    expect(a).not.toBe("");
    expect(run("b")).toBe(a);
  }, 600_000);
});

describe("ORW-889: how long an open hang-out runs", () => {
  const probes = (spent: number[], pace?: number): HangOutProbes => ({
    advance: (h) => void spent.push(Math.round(h * 60 * 100) / 100), hoursUntilEvent: () => null, eventDue: () => false, bedtime: () => false,
    pulled: () => null, approach: () => null, observed: () => null, ...(pace !== undefined ? { pace: () => pace } : {}),
  });
  const beats = (pace?: number, opts: { maxMinutes?: number } = {}): number[] => { const spent: number[] = []; runHangOut(probes(spent, pace), new SeededRandom(7), opts); return spent; };

  it("company that lingers stretches the beats and company that does not cuts them; a stated wait keeps its own length", () => {
    const flat = beats();
    expect(beats(1)).toEqual(flat);
    beats(1.2).forEach((m, i) => expect(m).toBe(Math.round(flat[i]! * 1.2)));
    beats(0.8).forEach((m, i) => expect(m).toBe(Math.round(flat[i]! * 0.8)));
    expect(beats(0.9, { maxMinutes: 180 }).reduce((a, b) => a + b, 0), "a stated 3 h is still 3 h").toBe(180);
    expect(HANGOUT.beatMinutesBase).toBe(15);
  });

  it("the pace comes from the personalities in company", () => {
    const one = (disposition: "bond" | "neutral" | "clash", alike = 1) => hangOutPace([{ disposition, alike }]);
    expect(one("bond")).toBeGreaterThan(one("neutral"));
    expect(one("neutral")).toBeGreaterThan(one("clash"));
    expect(one("neutral", 1.2)).toBeGreaterThan(one("neutral", 0.85));
    expect(hangOutPace([]), "alone: the plain beat, so a season spends what it did per message").toBe(1);
    for (const p of [one("bond", 9), one("clash", 0.01)]) { expect(p).toBeGreaterThanOrEqual(0.75); expect(p).toBeLessThanOrEqual(1.35); }
  });

  it("averages about 30 game minutes across seeded games with every layer on, and varies", () => {
    const mins: number[] = [];
    for (let seed = 1; seed <= 24; seed++) {
      const g = parked(seed, `pace${seed}`, false); if (!g) continue;
      for (let i = 0; i < 30; i++) {
        const r = g.s.hangOut();
        if (!r.ok) break;
        if (r.stopReason === "event-due" || r.stopReason === "bedtime") break; // cut short by the schedule: not the pace's own length
        mins.push(r.minutes);
      }
    }
    const avg = mins.reduce((a, b) => a + b, 0) / mins.length;
    console.info(`ORW-889: ${mins.length} hang-outs, ${avg.toFixed(1)} min on average, ${new Set(mins).size} different lengths`);
    expect(mins.length).toBeGreaterThan(100);
    expect(avg).toBeGreaterThanOrEqual(26);
    expect(avg).toBeLessThanOrEqual(32);
    expect(new Set(mins).size).toBeGreaterThan(8);
  }, 600_000);
});
