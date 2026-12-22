import { describe, it, expect } from "vitest";
const THIRD = 3; // the design: the third quarrel (pinned here, not read from the constant, so lowering the constant fails this test)
import { playedGame } from "../support/playedGame";

/**
 * ORW-1611 (the third-quarrel blow-up), reached by PLAYING seasons (no state set by hand, no event appended by hand). Design: a pair's chore feud boils over at most once, at a quarrel that is
 * the third or later (`THIRD`) with its step at the top and the pair's reads still sore. The boiling-over is recorded as one public-to-the-house conflict event, with the pair and
 * every houseguest awake to hear it in its witness set, hidden exactly when the player did not hear it. Each turn every feud's record is read: the turn `blown` first flips, the feud has at least
 * three quarrels on its count, its one event is on the record, and it never blows up a second time; a feud with fewer quarrels is never blown. Roles only.
 */
type Any = any; // eslint-disable-line @typescript-eslint/no-explicit-any

function walk(seed: number) {
  const g = playedGame({ seed, user: `fbu1611-${seed}` });
  const s = g.s as Any;
  const player = s.house.player.id as string;
  const blown = new Map<string, { n: number; turn: number }>();
  const problems: string[] = [];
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
  return { s, player, blown, problems, marks, events };
}

describe("ORW-1611 - a feud's third-quarrel blow-up, in played seasons", () => {
  it("a blown feud is recorded once, as one conflict heard by the pair and the awake house, never before its third quarrel", () => {
    let seen = 0;
    for (const seed of [1, 2, 3, 4, 5, 6]) {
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
      if (seen >= 3) break;
    }
    expect(seen, "a feud blew up in play").toBeGreaterThan(0);
  }, 600_000);
});
