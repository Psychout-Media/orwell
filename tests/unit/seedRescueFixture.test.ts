import { describe, it, expect } from "vitest";
import { firstSeedWhereSync } from "../support/firstSeedWhere";

/**
 * ORW-1540: the target tests/unit/seedScanRescue.test.ts points ci/seed-scan-rescue.mjs at. A stand-in scan (no game is played) in a NESTED, named test whose names carry an apostrophe
 * and commas, like the one the rescue failed to select. In an ordinary run it passes; under a probe it records its qualifiers and stops.
 */
describe("ORW-1540 fixture: the rescue's target", () => {
  describe("a nested block, with the sweep's punctuation (and brackets)", () => {
    it("per message, and per event: finds the stand-in's moment", () => {
      expect(firstSeedWhereSync((seed) => (seed === 2 ? seed : undefined), { from: 1, to: 3, sandbox: (s) => `rescue-fixture-${s}`, what: "the stand-in's moment" }).seed).toBe(2);
    });
  });
});
