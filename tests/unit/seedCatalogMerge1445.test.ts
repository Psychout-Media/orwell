import { describe, it, expect } from "vitest";
import { mkdtempSync, writeFileSync, readdirSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
// @ts-expect-error the merge script is plain ESM in ci/ (no types)
import { mergeCatalogLines } from "../../ci/seed-catalog-merge.mjs";
import { firstSeedWhereSync, catalogKey } from "../support/firstSeedWhere";

/**
 * ORW-1445: the seed-catalog merge failed in JSON.parse on one torn line (a leg killed mid-write; the artifact is uploaded `if: always()`). The merge now skips and COUNTS a bad line; the writers
 * start every record with a newline so a torn tail cannot glue onto the next record. Roles only.
 */
describe("ORW-1445: the seed-catalog merge survives a torn line", () => {
  const good = (key: string, seeds: number[]) => JSON.stringify({ key, seeds });
  it("a torn line is skipped and counted, the good lines on either side are merged, seeds de-duplicated", () => {
    const dir = mkdtempSync(join(tmpdir(), "catmerge-"));
    writeFileSync(join(dir, "catalog-1.jsonl"), `${good("a", [3, 4])}\n{"key":"(the prompt stays tight) and more te\n${good("a", [4, 9])}\n${good("b", [1])}\n`);
    writeFileSync(join(dir, "catalog-2.jsonl"), `${good("b", [2])}\n`);
    const r = mergeCatalogLines(dir);
    expect(r.bad, "the one torn line is counted").toBe(1);
    expect(r.scans).toEqual({ a: [3, 4, 9], b: [1, 2] });
  });
  it("a record that parses but is not a { key, seeds } record is counted bad, not merged", () => {
    const dir = mkdtempSync(join(tmpdir(), "catmerge-"));
    writeFileSync(join(dir, "catalog-1.jsonl"), `{"key":"a"}\n[1,2]\nnull\n${good("a", [1])}\n`);
    const r = mergeCatalogLines(dir);
    expect(r.bad).toBe(3);
    expect(r.scans).toEqual({ a: [1] });
  });
  it("no directory and no files: an empty catalog, nothing counted bad", () => {
    expect(mergeCatalogLines(join(tmpdir(), "no-such-catalog-lines"))).toEqual({ scans: {}, bad: 0, lines: 0 });
  });
  it("the writer starts its record on a fresh line: a torn tail left by a killed process does not swallow the next record", () => {
    const dir = mkdtempSync(join(tmpdir(), "catmerge-"));
    writeFileSync(join(dir, `catalog-${process.pid}.jsonl`), `{"key":"(the prompt stays tight`); // a torn tail, no newline, from an earlier killed process that had this pid
    const scan = { from: 1, to: 6, hint: [], sandbox: (s: number) => `cm-${s}`, what: "a catalog moment" };
    process.env.ORWELL_SEED_CATALOG_RECORD = dir;
    try { firstSeedWhereSync((s) => (s === 2 ? s : undefined), scan); } finally { delete process.env.ORWELL_SEED_CATALOG_RECORD; }
    expect(readdirSync(dir)).toHaveLength(1);
    const r = mergeCatalogLines(dir);
    expect(r.bad, "only the torn tail is lost").toBe(1);
    expect(r.scans[catalogKey(scan)], "the new record is intact").toContain(2);
    expect(readFileSync(join(dir, readdirSync(dir)[0]!), "utf8").startsWith("{\"key\":\"(the prompt stays tight\n")).toBe(true);
  });
});
