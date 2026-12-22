import { describe, it, expect } from "vitest";
import { playedGame } from "../support/playedGame";

const THIRD = 3; // the design: the third quarrel (pinned here, not read from the constant, so lowering the constant fails this test)

/**
 * ORW-1611 (the third-quarrel blow-up), reached by PLAYING seasons (no state set by hand, no event appended by hand). Design: a pair's chore feud boils over at most once, at a quarrel that is
 * the third or later (`THIRD`) with its step at the top and the pair's reads still sore. The boiling-over is recorded as one public-to-the-house conflict event, with the pair and
 * exactly the living houseguests awake (and not in the Diary Room) at that moment in its witness set, hidden exactly when the player did not hear it. Each turn every feud's record is read: the turn `blown` first flips, the feud has at least
 * three quarrels on its count, its one event is on the record, and it never blows up a second time; a feud with fewer quarrels is never blown. Roles only.
 */
type Any = any; // eslint-disable-line @typescript-eslint/no-explicit-any

function walk(seed: number) {
  const g = playedGame({ seed, user: `fbu1611-${seed}` });
  const s = g.s as Any;
  const player = s.house.player.id as string;
  const blown = new Map<string, { n: number; turn: number }>();
  const problems: string[] = [];
  // A spy on the engine's own call (a test-only wrap of the instance method, original still run): it reads, at the moment of the call, who is living, awake and in the Diary Room,
  // and the feud's step, so the hearers are checked against the facts the engine read and a second boiling-over of the same pair is counted even if the store merges equal ids.
  const calls = new Map<string, number>();
  const orig = s.recordChoreBlowUp;
  s.recordChoreBlowUp = function (this: Any, events: Any, a: string, b: string, ...rest: Any[]) {
    const key = [a, b].sort().join("|");
    calls.set(key, (calls.get(key) ?? 0) + 1);
    const awake = this.awakeNow() as Set<string> | undefined, away = this.diaryAwayIds() as Set<string> | undefined;
    const expected = (this.livingIds() as string[]).filter((id) => id !== a && id !== b && (!awake || awake.has(id)) && !away?.has(id)).sort();
    const rec = this.live.choreFeuds[key];
    if (!(rec.n >= THIRD && rec.step >= THIRD && rec.step - rec.n >= 0)) problems.push(`${key}: boiled at n=${rec.n} step=${rec.step}`);
    const out = orig.call(this, events, a, b, ...rest);
    const ev = (s.record.events() as Any[]).find((e) => e.id === `chore-blowup:${key}`);
    const got = ((ev?.witnessSet ?? []) as string[]).filter((id) => id !== a && id !== b).sort();
    if (JSON.stringify(got) !== JSON.stringify(expected)) problems.push(`${key}: hearers ${got.join(",")} are not the awake living ${expected.join(",")}`);
    for (const id of got) if (awake && !awake.has(id)) problems.push(`${key}: ${id} was asleep`); else if (away?.has(id)) problems.push(`${key}: ${id} was in the Diary Room`);
    return out;
  };
  for (let i = 0; i < 20_000; i++) {
    const v = g.turn();
    for (const [key, rec] of Object.entries((s.live.choreFeuds ?? {}) as Record<string, Any>)) {
      if (!rec.blown && rec.n < THIRD) continue;
      if (rec.blown && !blown.has(key)) {
        blown.set(key, { n: rec.n, turn: i });
        if (rec.n < THIRD) problems.push(`${key}: blown at ${rec.n} quarrels`);
      }
      if (!rec.blown && blown.has(key)) problems.push(`${key}: blown flag cleared`);
    }
    if (v.finished) break;
  }
  const events = s.record.events() as Any[];
  const marks = events.filter((e) => e.feud === "blowup");
  for (const [key, n] of calls) if (n > 1) problems.push(`${key}: boiled over ${n} times`);
  return { s, player, blown, problems, marks, events, calls };
}

describe("ORW-1611 - a feud's third-quarrel blow-up, in played seasons", () => {
  it("a blown feud is recorded once, as one conflict heard by the pair and the awake house, never before its third quarrel", () => {
    let seen = 0;
    for (const seed of [1, 2, 3]) {
      const { s, player, blown, problems, marks } = walk(seed);
      expect(problems, `seed ${seed}`).toEqual([]);
      expect(marks.length, `seed ${seed}: one blow-up event per blown feud`).toBe(blown.size);
      expect(new Set(marks.map((e) => e.id)).size, "no feud blows up twice").toBe(marks.length);
      for (const e of marks) {
        const key = (e.id as string).replace("chore-blowup:", "");
        const [a, b] = key.split("|") as [string, string];
        const rec = s.live.choreFeuds[key];
        expect(rec?.blown, "the feud's record says it blew").toBe(true);
        expect(rec.n, "not before the third quarrel").toBeGreaterThanOrEqual(THIRD);
        expect(e.type).toBe("conflict");
        expect([a, b]).toContain(e.initiator);
        expect(e.witnessSet).toContain(a);
        expect(e.witnessSet).toContain(b);
        expect(e.hidden, "hidden exactly when the player did not hear it").toBe(!e.witnessSet.includes(player));
        if (e.hidden) expect([a, b].every((x) => (e.content as string).includes(x)), "an unheard one carries ids, never names").toBe(true);
      }
      seen += marks.length;
    }
    expect(seen, `never reached: no feud blew up in seeds 1-3`).toBeGreaterThan(0);
  }, 600_000);
});
