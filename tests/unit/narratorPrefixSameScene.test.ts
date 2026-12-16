/**
 * ORW-553/555: the narrator's engine system prompt keeps a byte-stable prefix across consecutive turns of one settled scene.
 * The front-end moves the per-turn block (from "\n- Week: " on; frontend/src/agent_loop.py `_volatile_tail_wire`) to a trailing message; what stays in
 * front must not change from turn to turn, or the provider's prefix cache re-bills the whole history. Real engine, fixed seed, no model.
 * It also pins the marker the front-end cuts on (`_VOLATILE_START`): rename the line and the reorder silently turns itself off (the wire then
 * carries the old order, and nothing else fails).
 */
import { describe, expect, it } from "vitest";
import { playTurns } from "../../scripts/probes/promptPrefix";

const VOLATILE_START = "\n- Week: ";

function split(sp: string): { stable: string; volatile: string } {
  const g = sp.indexOf("GAME CONTEXT:");
  const a = sp.indexOf(VOLATILE_START, g);
  expect(g).toBeGreaterThanOrEqual(0);
  expect(a).toBeGreaterThan(g);
  return { stable: sp.slice(0, a), volatile: sp.slice(a) };
}

describe("the narrator system prompt keeps a byte-stable prefix across turns of a settled scene", () => {
  const turns = playTurns(6, 7).map((t) => split(String(t.systemPrompt)));

  it("the front-end's marker for the per-turn block is present on every turn", () => {
    for (const t of turns) expect(t.volatile.length).toBeGreaterThan(0);
  });

  it("two consecutive turns with the same house have an identical stable part, byte for byte", () => {
    const roster = (s: string) => /\((\d+) other houseguests so far\)/.exec(s)?.[1];
    let settledPairs = 0;
    for (let i = 1; i < turns.length; i++) {
      if (roster(turns[i]!.stable) !== roster(turns[i - 1]!.stable)) continue;   // an arrival changes the roster line; that is the one allowed move
      settledPairs++;
      expect(turns[i]!.stable).toBe(turns[i - 1]!.stable);
    }
    expect(settledPairs).toBeGreaterThanOrEqual(2);
  });

  it("the stable part carries no clock, week, phase or location line (those ride the per-turn block)", () => {
    for (const t of turns) {
      expect(t.stable).not.toMatch(/\n- (Clock|Week|Phase|Time of day): /);
      expect(t.stable).not.toMatch(/\nLOCATION: /);
    }
  });
});
