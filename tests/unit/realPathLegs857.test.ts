import { describe, it, expect } from "vitest";
import { readFileSync, readdirSync } from "node:fs";

/** ORW-857: the three real-path heavy legs (package.json) run every tests/uat/realPath*.test.ts exactly once: A and B are explicit lists, C is the catch-all minus both, so a new file lands in C and can never fall out. */
const scripts = JSON.parse(readFileSync("package.json", "utf8")).scripts as Record<string, string>;
const files = (cmd: string, flag?: string): string[] =>
  [...cmd.matchAll(/(--exclude )?(tests\/uat\/realPath\w+\.test\.ts)/g)].filter((m) => (flag ? m[1] : !m[1])).map((m) => m[2]!);
const all = readdirSync("tests/uat").filter((f) => /^realPath\w+\.test\.ts$/.test(f)).map((f) => `tests/uat/${f}`).sort();

describe("heavy real-path legs partition the realPath files (ORW-857)", () => {
  const a = files(scripts["test:heavy:real-path-a"]!);
  const b = files(scripts["test:heavy:real-path-b"]!);
  const cExcluded = files(scripts["test:heavy:real-path-c"]!, "exclude");
  it("A and B name existing files, never the same one", () => {
    for (const f of [...a, ...b]) expect(all, f).toContain(f);
    expect(a.filter((f) => b.includes(f))).toEqual([]);
  });
  it("C excludes exactly what A and B run, and the catch-all is the whole realPath prefix", () => {
    expect([...cExcluded].sort()).toEqual([...a, ...b].sort());
    expect(scripts["test:heavy:real-path-c"]).toContain("vitest run tests/uat/realPath ");
  });
  it("every realPath file runs in exactly one leg", () => {
    const c = all.filter((f) => !cExcluded.includes(f));
    expect([...a, ...b, ...c].sort()).toEqual(all);
  });
});
