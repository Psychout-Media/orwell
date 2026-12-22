import { describe, it, expect } from "vitest";
import { playedGame } from "../support/playedGame";

/**
 * ORW-1702 through the real path: no state is set by hand. A played game where the player never goes up to the HOH room: the no-show line the house sees names the crown's own week (read from the
 * kept crown's key, the one the engine wrote when it crowned), whichever week the open hours run out in. (A player who left the house cannot be reached without hand-setting state, so that half stays with the hand test.)
 * writes `live.hohRoom.held` and `live.week` itself. Roles only.
 */
type Any = any; // eslint-disable-line @typescript-eslint/no-explicit-any
const WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"];

describe("ORW-1702 - the HOH-room no-show names the crown's own week (played)", () => {
  it("every no-show line carries the week of the crown it belongs to, and no two crowns print the same words", () => {
    let seen = 0;
    for (const seed of [5, 6]) {
      const g = playedGame({ seed, user: `rp1702-${seed}` });
      const s = g.s as Any;
      const noShows = () => (g.sb.engine.events.queryAll() as Array<{ type: string; content: string }>).filter((e) => e.type === "hoh-room" && e.content.includes("did not come up"));
      const crownWeeks = new Set<number>();
      let played = 0;
      for (; played < 400 && noShows().length < 2; played++) {
        const v = g.turn();
        if (v.finished) break;
        const key = s.snapshot().live?.hohRoom?.held?.key as string | undefined;
        if (key) crownWeeks.add(Number.parseInt(key, 10));
      }
      const lines = noShows().map((e) => e.content);
      const weeksNamed = lines.map((l) => WORDS.findIndex((w) => l.includes(`(week ${w})`)));
      for (const w of weeksNamed) expect(w, `a named week in ${JSON.stringify(lines)}`).toBeGreaterThan(0);
      for (const w of weeksNamed) expect(crownWeeks.has(w), `week ${w} is a crown the engine kept (${[...crownWeeks]})`).toBe(true);
      expect(new Set(lines).size, "two crowns never print the same words").toBe(lines.length);
      seen += lines.length;
    }
    expect(seen, "non-vacuous: a played player who never goes up is slighted").toBeGreaterThan(0);
  }, 115_000);
});
