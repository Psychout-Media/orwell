import { describe } from "vitest";
import { seasonCase } from "./activeInHouseSeason";

// ORW-1084 audit, seed 1 (see ./activeInHouseSeason.ts).
// ORW-1401: this extra seed runs in the NIGHTLY lane (ci-nightly.yml, job season-sweeps, ORWELL_SWEEP_EXTRA_SEEDS=1), not in the PR gate; the sibling file for the first seed stays in the gate.
describe.skipIf(!process.env.ORWELL_SWEEP_EXTRA_SEEDS)("a houseguest who has left the house acts and witnesses nowhere in it", () => {
  seasonCase(1);
});
