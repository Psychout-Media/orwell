import { describe, it, expect } from "vitest";
import { PLAYER } from "../../src/domain/ids";
import { routineKey, routineNow } from "../../src/engine/routineLife";
import type { Routine } from "../../src/engine/routines";
import { type Stop, firstStop, wfScan } from "./playedSeason";

/**
 * ORW-980 / spec 0209: routines change as the houseguest changes. In a PLAYED season (the scripted talking player on the production runtime; nothing set by hand), the ally an eviction blindsides sets one
 * routine aside and takes up another. The change is ADDITIVE: the old row is still there, flagged with the week, the new row is added with the same week, no holder ever has fewer rows than before,
 * and the set-aside routine never pulls again. On main no routine is ever set aside, so the stop is never reached there. Roles only.
 */
type Rows = Record<string, Routine[]>;
const rowsOf = (s: Stop): Rows => (s.sess.live?.routines ?? {}) as Rows;

describe("a houseguest the season shakes changes a routine, additively", () => {
  it("the blindsided ally sets one routine aside and takes one up; every earlier row stays", async () => {
    const seen: Record<string, string[]> = {}; // every row key each holder ever had, read after each message (a pure read)
    let thinned: string | undefined;
    const changed = (s: Stop): boolean => {
      for (const [id, rs] of Object.entries(rowsOf(s))) {
        const now = rs.map(routineKey);
        for (const k of seen[id] ?? []) if (!now.includes(k)) thinned ??= `${id} lost ${k} at message ${s.msg}`;
        seen[id] = now;
      }
      return Object.values(rowsOf(s)).some((rs) => rs.some((r) => r.retiredWeek !== undefined));
    };
    const at = await firstStop(changed, wfScan([3, 5, 7], "an eviction that blindsides an ally"), { maxMessages: 1500 });
    expect(thinned, "no row ever disappeared").toBeUndefined();
    const s = at.sess;
    const [holder, rs] = Object.entries(rowsOf(at)).find(([, x]) => x.some((r) => r.retiredWeek !== undefined))!;
    expect(holder).not.toBe(PLAYER);
    const gone = rs.find((r) => r.retiredWeek !== undefined)!;
    const taken = rs.filter((r) => r.sinceWeek === gone.retiredWeek);
    expect(taken, "one routine taken up in the same week").toHaveLength(1);
    expect(taken[0]!.retiredWeek).toBeUndefined();
    expect(routineKey(taken[0]!)).not.toBe(routineKey(gone));
    // the change follows the soul: this houseguest's own arc holds the blindside of that week
    const memory = (s.soulObj(holder)?.memory ?? []) as string[];
    expect(memory.some((m) => m.startsWith(`week ${gone.retiredWeek}: blindsided`)), "the change follows the houseguest's own shock").toBe(true);
    // the set-aside routine never pulls again, whatever the roll; the new one can
    expect(routineNow(rs, gone.slot, false, () => 0)).not.toEqual(gone);
    expect(routineNow(rs.filter((r) => r !== gone && r.slot === taken[0]!.slot), taken[0]!.slot, false, () => 0)).toBeDefined();
    // the save keeps both rows: the snapshot carries the flag and the new row
    const snap = s.snapshot().live?.routines?.[holder] as Routine[] | undefined;
    expect(snap?.length).toBe(rs.length);
    expect(snap?.find((r) => routineKey(r) === routineKey(gone))?.retiredWeek).toBe(gone.retiredWeek);
  }, 1_200_000);
});
