import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";

/** ORW-1624: the fixed event salt is a test seam; the server entry refuses it, and the adapter honours it only under vitest or the BDD runner. */
const root = join(__dirname, "..", "..");
describe("the event salt test seam", () => {
  it("the server entry removes both seam names before composing anything", () => {
    const main = readFileSync(join(root, "src", "main.ts"), "utf8");
    const guard = main.indexOf('for (const seam of ["ORWELL_TEST_EVENT_SALT", "ORWELL_BDD_RUNNER"])');
    expect(guard).toBeGreaterThan(0);
    expect(guard).toBeLessThan(main.indexOf("composeRuntime("));
    expect(main).toContain("delete process.env[seam]");
  });
  it("the adapter honours the fixed salt only under vitest or the BDD runner", () => {
    const src = readFileSync(join(root, "src", "adapters", "engine", "GameSessionAdapter.ts"), "utf8");
    expect(src).toContain('if (fixed && (process.env["VITEST"] || process.env["ORWELL_BDD_RUNNER"] === "1")) {');
    expect(src).toContain("the event salt is FIXED by the test seam");
  });
});
