import { it, expect } from "vitest";
import { playMixGame } from "../support/houseMixDriver";
import { Orchestrator } from "../../src/composition/orchestrator";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";

/**
 * ORW-1614/ORW-1628: on a played season, a tick that ran house life reaches the 0091 trigger check before its `advance` returns, and `advance` never nests: `campaignTick` persists inside the tick, and the tick it
 * would start is queued until the outer tick ends.
 */
type Any = any; // eslint-disable-line @typescript-eslint/no-explicit-any
it("every outermost tick that ran house life ran the trigger check, and no tick nests inside another (played seed 11)", async () => {
  const P: Any = GameSessionAdapter.prototype, O: Any = Orchestrator.prototype;
  const stretch = P.houseLifeStretch, check = P.runTriggerEruptions, adv = O.advance;
  let depth = 0, stretches = 0, checks = 0, maxDepth = 0, nestedWork = 0;
  const bad: string[] = [];
  P.houseLifeStretch = function (this: Any, ...a: Any[]) { stretches++; return stretch.apply(this, a); };
  P.runTriggerEruptions = function (this: Any, ...a: Any[]) { checks++; return check.apply(this, a); };
  O.advance = function (this: Any, ...a: Any[]) {
    const s0 = stretches, c0 = checks; depth++; maxDepth = Math.max(maxDepth, depth);
    try { return adv.apply(this, a); } finally {
      depth--;
      if (depth > 0 && stretches > s0) nestedWork++; // a nested call that RAN a tick (a queued one returns at once and runs no stretch)
      if (depth === 0 && stretches > s0 && checks - c0 < stretches - s0) bad.push(`stretches ${stretches - s0}, checks ${checks - c0}`);
    }
  };
  try {
    await playMixGame(11, 2500, { advanceEvery: 6, stopAtWeek: 3, onStep: () => {} });
  } finally { P.houseLifeStretch = stretch; P.runTriggerEruptions = check; O.advance = adv; }
  expect(stretches, "house life ran").toBeGreaterThan(5);
  expect(bad, "an outermost tick ran house life but not the trigger check").toEqual([]);
  expect(nestedWork, "no tick runs inside another (ORW-1628: it is queued until the outer tick ends)").toBe(0);
  expect(maxDepth, "the request for one still arrives mid-tick (it is deferred, not absent)").toBeGreaterThan(1);
}, 600_000);
