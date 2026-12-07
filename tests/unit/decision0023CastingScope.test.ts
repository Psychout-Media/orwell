import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";

/** ORW-1301 (TC-3.13): decision record 0023 says, in its own section, that casting is outside the turn contract, with Ryne's rule of 2026-11-11 and no fallback line. A docs lint: the record may not lose it. */
const record = readFileSync("docs/decisions/0023-turn-contract-propose-dispose-tell.md", "utf8");
const section = (): string => {
  const at = record.indexOf("## Casting is outside this contract");
  expect(at, "the record has a 'Casting is outside this contract' section").toBeGreaterThan(-1);
  const rest = record.slice(at + 3);
  const next = rest.indexOf("\n## ");
  return next === -1 ? rest : rest.slice(0, next);
};

describe("ORW-1301: decision record 0023 states that casting is outside the turn contract", () => {
  it("has its own section citing Ryne's ruling of 2026-11-11 and the no-fallback rule", () => {
    const s = section();
    expect(s).toContain("2026-11-11");
    expect(s).toMatch(/if it fails, it fails/i);
    expect(s).toMatch(/never covered by a fallback line/i);
  });
  it("says the plain line never runs in casting and that no game guard runs on a casting turn", () => {
    const s = section();
    expect(s).toMatch(/plain line[^.]*never runs in casting/i);
    expect(s).toMatch(/no game guard/i);
  });
  it("names the casting path and whose files they are", () => {
    const s = section();
    for (const part of ["createCharacter", "updateCasting", "_auto_record_casting", "castingIntake.ts", "castingTypes.ts", "Estate Coordinator"]) expect(s, part).toContain(part);
  });
});
