import { it, expect } from "vitest";
import { playMixGame } from "../support/houseMixDriver";
import { Orchestrator } from "../../src/composition/orchestrator";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";

/**
 * ORW-1614: on a played season, a tick that ran house life always reaches the 0091 trigger check before its `advance` returns. It is not always the FIRST check: `campaignTick` persists inside
 * the tick, which can start a nested tick (own stretch, own check) first. So per outermost `advance`: checks >= stretches, and the nesting this card traced is real (pinned, so a change to it is seen).
 */
type Any = any; // eslint-disable-line @typescript-eslint/no-explicit-any
it("every outermost tick that ran house life ran the trigger check, though a nested tick can run its own first (played seed 11)", async () => {
  const P: Any = GameSessionAdapter.prototype, O: Any = Orchestrator.prototype;
  const stretch = P.houseLifeStretch, check = P.runTriggerEruptions, adv = O.advance;
  let depth = 0, stretches = 0, checks = 0, maxDepth = 0;
  const bad: string[] = [];
  P.houseLifeStretch = function (this: Any, ...a: Any[]) { stretches++; return stretch.apply(this, a); };
  P.runTriggerEruptions = function (this: Any, ...a: Any[]) { checks++; return check.apply(this, a); };
  O.advance = function (this: Any, ...a: Any[]) {
    const s0 = stretches, c0 = checks; depth++; maxDepth = Math.max(maxDepth, depth);
    try { return adv.apply(this, a); } finally {
      depth--;
      if (depth === 0 && stretches > s0 && checks - c0 < stretches - s0) bad.push(`stretches ${stretches - s0}, checks ${checks - c0}`);
    }
  };
  try {
    await playMixGame(11, 2500, { advanceEvery: 6, stopAtWeek: 3, onStep: () => {} });
  } finally { P.houseLifeStretch = stretch; P.runTriggerEruptions = check; O.advance = adv; }
  expect(stretches, "house life ran").toBeGreaterThan(5);
  expect(bad, "an outermost tick ran house life but not the trigger check").toEqual([]);
  expect(maxDepth, "the nested tick this card traced (campaignTick -> persist -> a nested tick)").toBeGreaterThan(1);
}, 600_000);
