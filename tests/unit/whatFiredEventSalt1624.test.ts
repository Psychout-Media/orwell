import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

/**
 * The 12-14 what-fired nightly read every one of its 191 flags as firing at message 0, failed its determinism check and lost state on every restart: ORW-1624 made the
 * per-game event-id salt random, and the engine honours the fixed test salt only under a test runner. The nightly script runs under plain tsx, so it must declare itself a
 * test runner (as cucumber.cjs does) and fix the salt before any engine module is imported.
 */
describe("the what-fired nightly fixes the event salt before the engine loads", () => {
  const src = readFileSync(fileURLToPath(new URL("../../scripts/what-fired.ts", import.meta.url)), "utf8");
  it("sets the runner marker and the salt", () => {
    expect(src).toContain('process.env["ORWELL_BDD_RUNNER"] = "1";');
    expect(src).toMatch(/process\.env\["ORWELL_TEST_EVENT_SALT"\] \?\?= "[^"]+";/);
  });
  it("before the first engine import (every engine module is imported dynamically, later)", () => {
    const set = src.indexOf('process.env["ORWELL_TEST_EVENT_SALT"]');
    const firstImport = src.search(/await import\("\.\.\/(src|tests)\//);
    expect(set).toBeGreaterThan(0);
    expect(firstImport).toBeGreaterThan(set);
    expect(src.slice(0, set)).not.toMatch(/from "\.\.\/(src|tests)\//);
  });
});
