import { it, expect } from "vitest";
import { Orchestrator } from "../../src/composition/orchestrator";

/** ORW-1628: a season that requests a tick inside every tick must not keep `advance` looping; the queue holds one tick and drains in finite time. */
type Any = any; // eslint-disable-line @typescript-eslint/no-explicit-any
it("advance returns when every tick requests another tick", () => {
  const o: Any = Object.create(Orchestrator.prototype);
  o.ticking = new Set(); o.deferredTicks = new Map(); o.drainingTicks = new Set();
  let runs = 0;
  o.advanceOnce = function () {
    if (++runs > 50) throw new Error("tick chain never ends");
    o.advance("u", "offscreen-tick", { supplementary: true }); // the persist inside the tick asks for one
    return { events: 0, integrity: "ok", faults: [] };
  };
  o.advance("u", "offscreen-tick", { supplementary: true });
  expect(runs).toBe(2); // the outer tick plus the one coalesced request
  expect(o.ticking.size + o.deferredTicks.size + o.drainingTicks.size).toBe(0);
});
