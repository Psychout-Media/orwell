import { describe, expect, it } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { fastClone } from "../../src/engine/sessionSnapshot";
import { sameJson } from "../../src/engine/jsonEqual";

/** ORW-1464 step 2: the live loop's per-turn export shares unchanged keys by reference, and is byte-identical to a fresh deep clone. Roles only. */
type Any = any; // eslint-disable-line @typescript-eslint/no-explicit-any

describe("ORW-1464: the shared live export is byte-identical to fastClone and never corrupts an earlier capture", () => {
  it("over a played stretch: every export equals a fresh clone (same key order), earlier exports never change, and unchanged keys are shared", () => {
    const s = new GameSessionRegistry().sandboxFor("lc-1464").session as Any;
    s.createCharacter({ playerName: "P", seed: 1464 });
    let prev: Any = null;
    let prevJson = "";
    let shared = 0;
    for (let i = 0; i < 40; i++) {
      s.advanceGame();
      const snap = s.snapshot();
      expect(JSON.stringify(snap.live)).toBe(JSON.stringify(fastClone(s.live)));
      expect(Object.keys(snap.live)).toEqual(Object.keys(JSON.parse(JSON.stringify(s.live))));
      if (prev) {
        expect(JSON.stringify(prev.live)).toBe(prevJson); // the earlier capture is untouched by the later export
        for (const k of Object.keys(snap.live)) if (typeof snap.live[k] === "object" && snap.live[k] !== null && snap.live[k] === prev.live[k]) shared++;
      }
      prev = snap;
      prevJson = JSON.stringify(snap.live);
    }
    expect(shared).toBeGreaterThan(0); // the premise: some keys really are reused
  });
});

describe("ORW-1464: sameJson never calls different JSON equal", () => {
  it.each([
    [{ a: 1 }, { a: 1 }, true], [{ a: 1, b: 2 }, { b: 2, a: 1 }, false], [[1, 2], [1, 2], true], [[1, 2], [2, 1], false],
    [{ a: undefined }, { a: undefined }, true], [{ a: undefined }, {}, false], [NaN, NaN, false], [null, {}, false], [[], {}, false], ["x", "x", true],
  ])("%j vs %j is %s", (a, b, want) => {
    expect(sameJson(a, b)).toBe(want);
  });
});
