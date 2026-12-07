/**
 * ORW-973: the ORW-229 7-day quarantine rule for Cucumber step files. tests/support/quarantine.ts imports vitest and cannot be loaded by Cucumber, so this is
 * its vitest-free twin. A step that is flaky is parked like this, with its Plane card and the day it was parked:
 *
 *   if (!quarantine({ card: "ORW-123", added: "2026-12-05" })) return "skipped";
 *
 * It returns true only in the nightly run (ORWELL_RUN_QUARANTINED=1); in PR, merge-queue and main runs the step is skipped. Write the object literally:
 * tests/unit/ciQuarantineGuard.test.ts reads it from the source and fails the build when the card is missing or the quarantine is more than 7 days old.
 */
export interface Quarantine {
  /** The Plane card that tracks the fix, e.g. "ORW-123". */
  card: string;
  /** The day it was quarantined, YYYY-MM-DD (UTC). */
  added: string;
}

/** True when quarantined steps should run (the nightly workflow). */
export function quarantine(_q: Quarantine): boolean {
  return process.env.ORWELL_RUN_QUARANTINED === "1";
}
