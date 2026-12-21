import { describe, it, expect } from "vitest";
import { playedGame } from "../support/playedGame";
import type { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";

/**
 * ORW-1762: `foldAtCommit` (the bond and grudge folds) skips itself when its inputs are the ones a pass that changed nothing last saw. The memo must never change what is saved: a played
 * game with the memo ON saves, after every turn, exactly what the same game with the memo OFF saves. Roles only.
 */
type Internals = {
  foldAtCommit(): void;
  setFoldMemoMode(m: "on" | "off" | "strict"): void;
  foldPasses: number;
  foldMemoFaults: number;
  live: { npcMemory?: Record<string, Record<string, Array<{ kind: string; week: number; severity: number }>>>; grudges?: Record<string, unknown> };
  liveR: { npcMemory?: Record<string, Record<string, Array<{ kind: string; week: number; severity: number }>>> };
  house: { npcs: Array<{ id: string }> };
};
const inn = (s: GameSessionAdapter): Internals => s as unknown as Internals;
/** The save as bytes, with the one per-run random value (the event-id salt) masked. */
function saved(s: GameSessionAdapter): string {
  const raw = JSON.stringify(s.snapshot());
  const salt = /"eventSalt":"([^"]+)"/.exec(raw)?.[1];
  return salt ? raw.split(salt).join("SALT") : raw;
}

describe("the fold memo saves what the unmemoised fold saves (ORW-1762)", () => {
  for (const seed of [2, 3, 4, 5, 6]) {
    it(`seed ${seed}: 300 turns, memo ON equals memo OFF after every turn`, () => {
      const on = playedGame({ seed });
      const off = playedGame({ seed, before: (s) => inn(s).setFoldMemoMode("off") });
      for (let i = 0; i < 300; i++) {
        on.turn(); off.turn();
        expect(saved(on.s) === saved(off.s), `turn ${i}`).toBe(true);
      }
      expect(inn(on.s).foldMemoFaults).toBe(0);
      expect(inn(on.s).foldPasses, "the memo skipped some folds").toBeLessThan(inn(off.s).foldPasses);
    }, 240_000);
  }

  it("strict mode (every hit also folds, and must find nothing) plays 120 turns clean", () => {
    const g = playedGame({ seed: 3, before: (s) => inn(s).setFoldMemoMode("strict") });
    for (let i = 0; i < 120; i++) g.turn(); // a hit that hid work would throw here
    expect(inn(g.s).foldMemoFaults).toBe(0);
  }, 120_000);

  it("an input that changes makes the next call fold; one that has not changed does not", () => {
    const g = playedGame({ seed: 3 });
    for (let i = 0; i < 40; i++) g.turn();
    const s = inn(g.s);
    s.foldAtCommit(); s.foldAtCommit(); // a pass that changes nothing, then a call that must skip
    const settled = s.foldPasses;
    s.foldAtCommit();
    expect(s.foldPasses, "unchanged inputs: no pass").toBe(settled);
    // a houseguest remembers a broken promise: a memory entry (written through the tracked loop) the grudge fold must pick up
    const [holder, subject] = [s.house.npcs[0]!.id, s.house.npcs[1]!.id];
    const book = (s.live.npcMemory ??= {});
    ((book[holder] ??= {})[subject] ??= []).push({ kind: "deal-broken", week: 1, severity: 0.9 });
    s.foldAtCommit();
    expect(s.foldPasses, "a changed input: a pass").toBe(settled + 1);
    expect(Object.keys(s.live.grudges ?? {}).length, "the fold took the new wrong").toBeGreaterThan(0);
    s.foldAtCommit(); s.foldAtCommit();
    expect(s.foldPasses, "settled again").toBeLessThanOrEqual(settled + 2);
  });

  it("a fold asked for from inside a fold leaves the outer pass's flags alone", () => {
    const g = playedGame({ seed: 3 });
    for (let i = 0; i < 5; i++) g.turn();
    const s = g.s as unknown as { foldAtCommit(): void; foldRunning: boolean; foldChanged: boolean };
    s.foldRunning = true; s.foldChanged = true;
    s.foldAtCommit();
    expect(s.foldRunning).toBe(true);
    expect(s.foldChanged).toBe(true);
    s.foldRunning = false;
  });

  it("strict mode catches an input changed behind the tracked loop", () => {
    const g = playedGame({ seed: 3 });
    for (let i = 0; i < 40; i++) g.turn();
    const s = inn(g.s);
    s.foldAtCommit(); s.foldAtCommit();
    s.setFoldMemoMode("strict");
    s.foldAtCommit(); s.foldAtCommit(); // memo recorded
    const [holder, subject] = [s.house.npcs[2]!.id, s.house.npcs[3]!.id];
    const book = s.liveR.npcMemory!; // the untracked read path: a write here is exactly what the stamp cannot see
    ((book[holder] ??= {})[subject] ??= []).push({ kind: "deal-broken", week: 2, severity: 0.8 });
    expect(() => s.foldAtCommit()).toThrow(/fold memo/);
  });

  it("a restored save folds first, then memoises, and plays on exactly as the unmemoised one", () => {
    const g = playedGame({ seed: 4 });
    for (let i = 0; i < 60; i++) g.turn();
    const snap = JSON.parse(JSON.stringify(g.s.snapshot())) as unknown;
    const on = playedGame({ seed: 4, from: snap });
    const off = playedGame({ seed: 4, from: snap, before: (s) => inn(s).setFoldMemoMode("off") });
    expect(saved(on.s)).toBe(saved(off.s));
    expect(inn(on.s).foldPasses, "no memo carried over from before the restore").toBe(0);
    for (let i = 0; i < 40; i++) {
      on.turn(); off.turn();
      expect(saved(on.s) === saved(off.s), `turn ${i}`).toBe(true);
    }
    expect(inn(on.s).foldPasses).toBeGreaterThan(0);
    expect(inn(on.s).foldPasses).toBeLessThan(inn(off.s).foldPasses);
  }, 120_000);
});
