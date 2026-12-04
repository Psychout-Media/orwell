import { describe } from "vitest";
import { sweepSeason } from "./hiddenTwinSweep";

// ORW-792 sweep, seed 3 (see ./hiddenTwinSweep.ts; one seed per file since ORW-410).
// ORW-1401: this extra seed runs in the NIGHTLY lane (ci-nightly.yml, job season-sweeps, ORWELL_SWEEP_EXTRA_SEEDS=1), not in the PR gate; the sibling file for the first seed stays in the gate.
describe.skipIf(!process.env.ORWELL_SWEEP_EXTRA_SEEDS)("no hidden engine line is a verbatim twin of a line the player sees (played)", () => {
  sweepSeason(3);
});
