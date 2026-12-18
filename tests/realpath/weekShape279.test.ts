import { describe, it, expect } from "vitest";
import { playedGame } from "../support/playedGame";

/**
 * ORW-1688 (L4 12-17) for ORW-279 slice 1: the week's shape (the weekly tension curve), section 8 of the Show Brief. Real play: a seeded game is played through several weeks with
 * the front end's levers, and on every turn the brief the narrator gets (`getMomentPrompt` with `brief`) is read. The line must follow the engine's own calendar
 * (`getGameState().daySchedule.next`) with the cadence the slice built: the HOH competition begins a week (setup in week 1, release after an eviction), nominations and the
 * veto steps build it, the veto ceremony and the eviction are its peak. It carries no digit, stays short, is last in the brief, and the cadence runs in order within a week. Roles only.
 */
type Sess = { getGameState(): any; getMomentPrompt(r: { moment: string; brief: object }): { showBrief?: { text: string; sections: Array<{ id: string }> } } }; // eslint-disable-line @typescript-eslint/no-explicit-any
const EXPECT: Record<string, string> = { "hoh-competition": "setup|release", "nominations": "building", "veto-draw": "building", "veto-competition": "building", "veto-ceremony": "peak", "eviction": "peak" };
const ORDER = ["hoh-competition", "nominations", "veto-draw", "veto-competition", "veto-ceremony", "eviction"];

describe("ORW-279 slice 1 through the played route: the week's shape follows the calendar", () => {
  it("every turn of played weeks carries one shape line matching the next event, in cadence order", () => {
    const seen = new Map<string, Set<string>>(); // next event -> stages seen
    const firstOfWeek: Record<number, string> = {};
    let lines = 0, last = -1, lastWeek = 0;
    for (const seed of [3, 11]) {
      const g = playedGame({ seed, user: `shape279-${seed}` });
      const s = g.s as unknown as Sess;
      let turns = 0;
      g.playUntil(() => {
        turns++;
        const st = s.getGameState();
        const next: string | undefined = st.daySchedule?.next;
        const brief = st.started && next ? s.getMomentPrompt({ moment: "social", brief: {} }).showBrief : undefined;
        const line = brief?.text.split("\n").find((l) => l.startsWith("8. THE WEEK'S SHAPE:"));
        if (next && line && EXPECT[next]) {
          lines++;
          const stage = /SHAPE: (\w+),/.exec(line)![1]!;
          expect(stage, `seed ${seed} week ${st.week} next ${next}`).toMatch(new RegExp(`^(${EXPECT[next]})$`));
          (seen.get(next) ?? seen.set(next, new Set()).get(next)!).add(stage);
          expect(line.replace(/^8\./, ""), "no digit, no percentage").not.toMatch(/[0-9%]/);
          expect(line.length).toBeLessThanOrEqual(170);
          expect(brief!.sections.at(-1)!.id, "section 8 is last").toBe("shape");
          expect(brief!.text.endsWith(line)).toBe(true);
          if (st.week === 1 && !(st.week in firstOfWeek)) firstOfWeek[1] = stage;
          if (st.week === lastWeek) expect(ORDER.indexOf(next), `week ${st.week}: the cadence runs forward`).toBeGreaterThanOrEqual(last);
          lastWeek = st.week; last = ORDER.indexOf(next);
        }
        return st.week >= 4;
      }, 20_000, "week 4");
      lastWeek = 0; last = -1;
      expect(turns).toBeGreaterThan(10);
    }
    expect(lines, "positive control: shape lines were read").toBeGreaterThan(20);
    for (const m of ["nominations", "veto-competition", "veto-ceremony", "eviction"]) expect(seen.has(m), `the ${m} step was reached and read`).toBe(true);
    expect([...(seen.get("veto-ceremony") ?? [])]).toEqual(["peak"]);
    expect([...(seen.get("nominations") ?? [])]).toEqual(["building"]);
    expect(firstOfWeek[1], "week 1 opens the season as a setup").toBe("setup");
  }, 600_000);
});
