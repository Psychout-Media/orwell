import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";

/** ORW-1260 (TC-0.1) criterion 3 and ORW-1268 (TC-0.9) criterion 3: decision record 0023 records the unrecorded reversal and says it extends the planner. Docs lint: both failed on the main before the amendment. */
const t = readFileSync("docs/decisions/0023-turn-contract-propose-dispose-tell.md", "utf8");

describe("decision record 0023 amendments", () => {
  it("'Relation to earlier decisions' names the function that had already reversed 0009 ruling 1", () => {
    const section = t.slice(t.indexOf("## Relation to earlier decisions"));
    expect(section.split("\n###")[0]).toContain("_auto_move_npc");
  });
  it("says it extends the planner, not that it replaces it", () => {
    expect(t).toContain("extends the planner");
    expect(t).not.toContain("replaces the pattern gates, the separate planner");
  });
  it("both lists of amendments mark the private-talk lock as rejected and name the card that replaces it (Ryne, 2026-12-06)", () => {
    const items = t.split("\n").filter((l) => l.startsWith("3. **Private talks stay private"));
    expect(items).toHaveLength(2);
    for (const l of items) { expect(l).toContain("REJECTED by Ryne"); expect(l).toContain("ORW-1523"); }
  });
  it("records the rulings made after acceptance, each with its card (Ryne, 2026-12-06)", () => {
    const section = t.slice(t.indexOf("## Rulings since acceptance")).split("\n## ")[0]!;
    for (const card of ["ORW-1523", "ORW-1524", "ORW-1249", "ORW-1300", "ORW-1280"]) expect(section).toContain(card);
    expect(section).toContain("waits for a further owner sign-off");
  });
});
