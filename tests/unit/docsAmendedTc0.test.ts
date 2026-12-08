import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { TOAST_BATCH } from "../../src/engine/premiereEntrances";

/** ORW-1260, 1261, 1262, 1265 (TC-0.1 to TC-0.3, TC-0.6): the records say what the turn contract says. Docs lint. */
const read = (p: string) => readFileSync(p, "utf8");

describe("TC-0 records", () => {
  it("1260: 0009 owner ruling 1 says it is replaced by ADR 0023 principle 4, within 10 lines", () => {
    const lines = read("docs/decisions/0009-location-movement-source-of-truth.md").split("\n");
    const i = lines.findIndex((l) => l.startsWith("1. **Who decides NPC movement?**"));
    expect(i).toBeGreaterThan(-1);
    expect(lines.slice(i, i + 10).join("\n")).toContain("replaced by ADR 0023 principle 4");
  });
  it("1260: every docs line that says 'NPC-side belts stay' also cites 0023", () => {
    const l = read("docs/design/2026-11-13-orw223c-plan-then-check-scoping.md").split("\n").filter((x) => x.includes("NPC-side belts stay"));
    expect(l.length).toBeGreaterThan(0);
    for (const x of l) expect(x).toContain("0023");
  });
  it("1261: the tether header cites ADR 0023 and the visible exit", () => {
    const h = read("src/engine/conversationTether.ts").slice(0, 1500);
    expect(h).toContain("ADR 0023");
    expect(h).toContain("visible exit");
  });
  it("1262: the private-talk comment cites 0023 (the lock itself is rejected, ORW-1523)", () => {
    expect(read("src/engine/talkAlone.ts").slice(0, 1200)).toContain("ADR 0023 amendment 3");
  });
  it("1265: the champagne circle doc cites ORW-1131 and its toast batch is the number in code", () => {
    const l = read("docs/design/premiere-entrances.md").split("\n").find((x) => x.includes("Toast batch is"))!;
    expect(l).toContain("ORW-1131");
    expect(Number(/Toast batch is (\d+)/.exec(l)![1])).toBe(TOAST_BATCH);
  });
});

describe("TC-0.7 one written premiere order (ORW-1266)", () => {
  it("exactly one decision record has a 'Premiere order' heading, and the older documents say they are superseded by it", async () => {
    const { readdirSync } = await import("node:fs");
    const hits = readdirSync("docs/decisions").filter((f) => f.endsWith(".md") && /^#{1,6}\s+Premiere order\s*$/m.test(read(`docs/decisions/${f}`)));
    expect(hits).toEqual(["0025-the-premiere-order.md"]);
    expect(read("docs/design/premiere-entrances.md").slice(0, 600)).toContain("ADR 0025");
    expect(read("docs/features/0206-the-self-guided-tour.md").slice(0, 600)).toContain("ADR 0025");
    expect(read("docs/decisions/PO-DECISIONS-LOG.md")).toContain("superseded by ADR 0025");
  });
});
