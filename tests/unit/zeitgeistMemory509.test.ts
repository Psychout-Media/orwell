import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { buildWorldSnapshot, ZEITGEIST_SLICES } from "../../src/engine/zeitgeist";

/**
 * ORW-509 (the zeitgeist pools): the move-in world lines a season drew are handed to the next season, whose draw moves on to lines the last one did not
 * use. Memory is an explicit input; with none the snapshot is byte-identical. Roles only, no names.
 */

const lines = (s: ReturnType<typeof buildWorldSnapshot>): string[] => [...ZEITGEIST_SLICES.flatMap((k) => s.slices[k]), s.slices.mood];

describe("ORW-509 zeitgeist: the draw moves on past the last season's lines (pure)", () => {
  it("with no memory the snapshot is byte-identical", () => {
    for (const seed of [1, 2, 3, 4, 5]) {
      expect(buildWorldSnapshot({ seed, capturedFor: "x", avoid: [] })).toEqual(buildWorldSnapshot({ seed, capturedFor: "x" }));
    }
  });
  it("the next season shares no line with the last, whatever its seed", () => {
    for (const seed of [11, 12, 13, 14, 15, 16, 17, 18]) {
      const last = lines(buildWorldSnapshot({ seed, capturedFor: "x" }));
      const next = lines(buildWorldSnapshot({ seed: seed + 100, capturedFor: "x", avoid: last }));
      for (const l of next) expect(last).not.toContain(l);
    }
  });
  it("without memory the same pair of seasons does repeat lines (the measure is not vacuous)", () => {
    let shared = 0;
    for (const seed of [11, 12, 13, 14, 15, 16, 17, 18]) {
      const last = lines(buildWorldSnapshot({ seed, capturedFor: "x" }));
      shared += lines(buildWorldSnapshot({ seed: seed + 100, capturedFor: "x" })).filter((l) => last.includes(l)).length;
    }
    expect(shared).toBeGreaterThan(0);
  });
  it("a memory that covers a whole pool still fills the draw (the pool is not exhausted)", () => {
    const all = lines(buildWorldSnapshot({ seed: 1, capturedFor: "x" }));
    const snap = buildWorldSnapshot({ seed: 2, capturedFor: "x", avoid: [...all, ...all] });
    for (const k of ZEITGEIST_SLICES) expect(snap.slices[k].length).toBeGreaterThan(0);
    expect(snap.slices.mood.length).toBeGreaterThan(0);
  });
});

describe("ORW-509 zeitgeist: a confirmed restart hands the lines to the next season (live adapter)", () => {
  it("the restarted season's move-in lines avoid the dead season's", () => {
    const reg = new GameSessionRegistry();
    const user = "zeit-mem";
    reg.sandboxFor(user).session.createCharacter({ playerName: "The Player", seed: 61 });
    const first = reg.sandboxFor(user).session.worldSnapshotView();
    expect(first).not.toBeNull();
    const last = [...ZEITGEIST_SLICES.flatMap((k) => first!.slices[k]), first!.slices.mood];
    reg.sandboxFor(user).session.createCharacter({ playerName: "The Player", seed: 62, confirmRestart: true });
    const second = reg.sandboxFor(user).session.worldSnapshotView();
    expect(second).not.toBeNull();
    for (const l of [...ZEITGEIST_SLICES.flatMap((k) => second!.slices[k]), second!.slices.mood]) expect(last).not.toContain(l);
  });
});
