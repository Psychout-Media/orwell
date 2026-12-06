import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";

/** ORW-1268 (TC-0.9): the docs that disagree with the turn contract are amended, so nobody builds from a superseded rule. Docs lint: each line below failed on the main before the amendment. */
const read = (p: string) => readFileSync(p, "utf8");

describe("TC-0.9 amended docs", () => {
  it("every CLAUDE.md line that says 'one bounded off-screen tick per' also cites decision record 0023", () => {
    const lines = read("CLAUDE.md").split("\n").filter((l) => l.includes("one bounded off-screen tick per"));
    expect(lines.length).toBeGreaterThan(0);
    for (const l of lines) expect(l).toContain("0023");
  });
  it("ADR 0005 says the split by stakes refines the split by openness and that a social act stays social", () => {
    const t = read("docs/decisions/0005-split-authority-by-openness.md");
    expect(t).toContain("split by stakes");
    expect(t).toContain("stays social");
  });
  it("the Q7 pacing spec says it is superseded by decision record 0024", () => {
    expect(read("docs/design/2026-07-22-q7-pacing-budget.md").slice(0, 1200)).toContain("superseded by decision record 0024");
  });
});
