import { describe, it, expect } from "vitest";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";

/** ORW-1263 (TC-0.4): the records say a wrong game fact is fixed by a clean rewrite, never by cutting sentences or correcting the narrator next turn. Docs lint. */
const read = (p: string) => readFileSync(p, "utf8");
function mdFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((n) => { const p = join(dir, n); return statSync(p).isDirectory() ? mdFiles(p) : p.endsWith(".md") ? [p] : []; });
}

describe("TC-0.4 amended records", () => {
  it("0003 says its hard-drop rail is superseded by ADR 0023", () => {
    const t = read("docs/decisions/0003-conversation-is-the-game.md");
    const i = t.indexOf("hard-drop rail above is superseded by ADR 0023");
    expect(i).toBeGreaterThan(-1);
    expect(t.slice(Math.max(0, i - 60), i + 80)).toContain("hard-drop rail");
  });
  it("no doc says 'withholds a whole sentence (never rewrites' on a line without a 0023 note", () => {
    for (const f of mdFiles("docs")) for (const l of read(f).split("\n")) if (l.includes("withholds a whole sentence (never rewrites")) expect(l, f).toContain("0023");
  });
  it("0009's next-turn re-ground line says it is retired by 0023 step 5 once TC-4.8 ships", () => {
    const t = read("docs/decisions/0009-location-movement-source-of-truth.md");
    expect(t).toContain("retired by 0023 step 5 once TC-4.8 ships");
  });
});
