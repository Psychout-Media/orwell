import { afterEach, vi, describe, expect, it } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { fastClone } from "../../src/engine/sessionSnapshot";
import { LiveExportMissError, trackLive } from "../../src/engine/liveTracker";

/** ORW-1489 (ORW-1464 step 4): the live export tracks which keys a commit touched. Roles only. */
type Any = any; // eslint-disable-line @typescript-eslint/no-explicit-any

function played(seed: number, turns: number): Any {
  const s = new GameSessionRegistry().sandboxFor(`lm-1489-${seed}`).session as Any;
  s.createCharacter({ playerName: "P", seed });
  for (let i = 0; i < turns; i++) s.advanceGame();
  return s;
}


afterEach(() => { vi.restoreAllMocks(); }); // a failed expect must not leave the console.warn spy in place

describe("ORW-1489: the tracked live object marks what a writer touched", () => {
  it("marks an object read, a write and a delete; leaves a primitive read and an untouched key alone", () => {
    const dirty = new Set<string>();
    const live = trackLive({ a: { n: 1 }, b: [1], week: 3, c: { z: 1 } } as Any, dirty);
    expect(live.week).toBe(3);
    expect(dirty.size).toBe(0);
    live.a.n = 2; // a nested write needs the read of `a` first
    expect([...dirty]).toEqual(["a"]);
    live.week = 4;
    delete live.c;
    live.d = 1;
    expect([...dirty].sort()).toEqual(["a", "c", "d", "week"]);
    expect(Object.keys(live)).toEqual(["a", "b", "week", "d"]); // key order is the target's
  });
});

describe("ORW-1489: the export is byte-identical to a fresh clone and the self-check passes over a played stretch", () => {
  it("every export equals fastClone(live) under the every-export self-check (no unmarked change), and unchanged keys are shared", () => {
    const s = new GameSessionRegistry().sandboxFor("lm-1489-a").session as Any;
    s.setLiveExportStrict(true);
    s.createCharacter({ playerName: "P", seed: 1489 });
    let prev: Any = null;
    let shared = 0;
    for (let i = 0; i < 60; i++) {
      s.advanceGame();
      const snap = s.snapshot(); // strict: throws LiveExportMissError if a key changed without a mark
      expect(JSON.stringify(snap.live)).toBe(JSON.stringify(fastClone(s.liveRaw)));
      if (prev) for (const k of Object.keys(snap.live)) if (typeof snap.live[k] === "object" && snap.live[k] !== null && snap.live[k] === prev.live[k]) shared++;
      prev = snap;
    }
    expect(shared).toBeGreaterThan(0);
    expect(s.liveExportFaults).toEqual([]);
  });
});

describe("ORW-1489: a writer that forgets to mark a key is caught by the self-check", () => {
  /** A writer that bypasses the tracked object: it keeps a nested reference from before an export and writes through it after. */
  function stale(): { s: Any; held: Any } {
    const s = played(7, 12);
    const held = s.liveRaw.evictionOrder as string[]; // the raw nested array, taken without going through the tracked live
    s.snapshot(); // an export clears the marks
    return { s, held };
  }
  it("strict mode throws a typed LiveExportMissError naming the key", () => {
    const { s, held } = stale();
    s.setLiveExportStrict(true);
    held.push("npc:missed-writer");
    let err: unknown;
    try { s.snapshot(); } catch (e) { err = e; }
    expect(err).toBeInstanceOf(LiveExportMissError);
    expect((err as LiveExportMissError).keys).toContain("evictionOrder");
  });
  it("outside strict mode the periodic check records the fault and heals the export (the saved bytes are right)", () => {
    const { s, held } = stale();
    const warns: string[] = [];
    const spy = vi.spyOn(console, "warn").mockImplementation((m: unknown) => { warns.push(String(m)); });
    held.push("npc:missed-writer");
    let healed = false;
    for (let i = 0; i < 130 && !healed; i++) {
      const snap = s.snapshot();
      healed = s.liveExportFaults.length > 0;
      if (healed) expect(snap.live.evictionOrder).toContain("npc:missed-writer");
    }
    expect(healed, "the every-64th self-check must catch the missed write").toBe(true);
    expect(warns.some((w) => /^\[orwell\] soft-fail live-export-miss keys=\d+$/.test(w)), "a named soft-fail line, counts only, for the daily logscan").toBe(true);
    spy.mockRestore();
    expect(s.liveExportFaults).toContain("evictionOrder");
  });
  it("a write through the tracked object is never missed (control)", () => {
    const s = played(7, 12);
    s.snapshot();
    s.live.evictionOrder.push("npc:tracked-writer");
    expect(s.snapshot().live.evictionOrder).toContain("npc:tracked-writer");
    expect(s.liveExportFaults).toEqual([]);
  });
});
