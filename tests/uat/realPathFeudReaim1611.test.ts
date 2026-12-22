import { describe, it, expect } from "vitest";
import { playedGame } from "../support/playedGame";
import { firstSeedWhereSync } from "../support/firstSeedWhere";

/**
 * ORW-1611, reached by PLAYING whole seasons (no state set by hand, no event appended by hand): a chore feud's subject is fixed when it forms, and a later real clash between the pair in front of
 * the player (a witnessed, non-hidden conflict or betrayal that is not a chore spat) re-aims it, once per clash, keeping the old subject to say it started with it. The season is played turn by turn;
 * every turn each feud's record is read and its clash id followed. A feud that formed on routines and was later aimed at a real clash is the precondition; then, for EVERY re-aimed feud seen
 * over the season: the clash it points at is on the record, public, witnessed by both of the pair, a conflict or betrayal and not a feud's own chore fight; the old subject is kept and differs from
 * the new; and across the turns a feud's clash id only ever moves to a LATER clash, never back to one it already took (once per clash). Roles only.
 */
type Any = any; // eslint-disable-line @typescript-eslint/no-explicit-any

function walk(seed: number, sandbox: string) {
  const g = playedGame({ seed, user: sandbox });
  const s = g.s as Any;
  const trail = new Map<string, string[]>(); // feud -> the clash ids it was aimed at, in order
  const problems: string[] = []; // each clash checked as it is FIRST seen as a feud's aim
  for (let i = 0; i < 20_000; i++) {
    const v = g.turn();
    for (const [key, rec] of Object.entries((s.live.choreFeuds ?? {}) as Record<string, Any>)) {
      if (rec.clashId === undefined || rec.clashId === "") continue;
      const t = trail.get(key) ?? [];
      if (t[t.length - 1] !== rec.clashId) {
        t.push(rec.clashId); trail.set(key, t);
        const [a, b] = key.split("|");
        const clash = (s.record.events() as Any[]).find((e) => e.id === rec.clashId);
        if (!clash) { problems.push(`${key}: clash ${rec.clashId} is not on the record`); continue; }
        if (clash.hidden) problems.push(`${key}: ${rec.clashId} is hidden`);
        if (!clash.witnessSet.includes(a) || !clash.witnessSet.includes(b)) problems.push(`${key}: ${rec.clashId} not witnessed by both`);
        if (!["conflict", "betrayal"].includes(clash.interactionKind ?? clash.type)) problems.push(`${key}: ${rec.clashId} is a ${clash.interactionKind ?? clash.type}`);
        if (clash.feud !== undefined || clash.houseLife?.action === "chore-fight") problems.push(`${key}: ${rec.clashId} is a chore spat`);
      }
    }
    if (v.finished) break;
  }
  return { g, trail, problems };
}

describe("ORW-1611 - a later clash re-aims a chore feud, once per clash, in played seasons", () => {
  it("every re-aimed feud points at a real, public, witnessed clash of the pair, keeps what it started with, and only ever moves to a later clash", () => {
    const f = firstSeedWhereSync((seed, sandbox) => {
      const r = walk(seed, sandbox);
      const hit = Object.values((r.g.s as Any).live.choreFeuds ?? {}).some((x: Any) => x.startedWith !== undefined && x.fromHistory && x.picks !== undefined); // ORW-702: a feud that FORMED on routines (it kept its picks), later aimed at a real clash
      return hit ? r : undefined;
    }, { from: 1, to: 12, hint: [2, 8, 11, 3], sandbox: (n) => `fr1611-${n}`, what: "a played season where a feud formed on routines is later aimed at a real clash" });
    const { g, trail, problems } = f.at;
    expect(problems, "every clash a feud was aimed at was a real public witnessed conflict or betrayal, checked when first seen").toEqual([]);
    const s = g.s as Any;
    const events = s.record.events() as Any[];
    const at = (id: string): number => events.findIndex((e) => e.id === id);
    let reaimed = 0;
    for (const [key, rec] of Object.entries((s.live.choreFeuds ?? {}) as Record<string, Any>)) {
      if (rec.startedWith === undefined) continue;
      reaimed++;
      expect(rec.startedWith, "the old subject is kept").toBeTruthy();
      // ORW-702: only a feud that formed on routines has a first subject that must differ; one that formed on a real clash and was re-aimed at a later one can word both alike (withStartedWith drops the repeat)
      if (rec.picks !== undefined) expect(rec.startedWith).not.toBe(rec.subject);
      expect(rec.n, "the clash count is never lost").toBeGreaterThan(0);
    }
    expect(reaimed, "a feud was re-aimed").toBeGreaterThan(0);
    for (const [key, ids] of trail) {
      expect(new Set(ids).size, `${key}: once per clash, never back to one it already took`).toBe(ids.length);
      const idx = ids.map(at);
      idx.forEach((x, i) => expect(x, `${key}: clash ${ids[i]} is on the record`).toBeGreaterThanOrEqual(0));
      for (let i = 1; i < idx.length; i++) expect(idx[i]!, `${key}: only to a later clash`).toBeGreaterThan(idx[i - 1]!);
    }
  }, 1_800_000);
});
