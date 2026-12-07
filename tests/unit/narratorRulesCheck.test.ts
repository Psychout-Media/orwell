import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
// @ts-expect-error - a plain ES module with no type declarations (it runs before `npm ci`)
import { ruleLines, fingerprint, checkRules, withoutRule, checkRepo } from "../../ci/narrator_rules.mjs";

/** ORW-1329 (TC-7.5): a rule added to or edited in the narrator's instructions needs a manifest entry with a test that fails without it. Proven on planted text; the real repo passes. */
const SRC = ['export const BASE_GAME_MASTER_PROMPT = [', '  "VOICE. Stay fully in character.",', '  "",', '  "Never say the host is tired of the show.",', '].join("\\n");'].join("\n");
const check = checkRules as (l: string[], b: string[], m: unknown, f?: (p: string) => boolean) => string[];
const baselineOf = (lines: string[]) => lines.filter((l) => l.trim()).map(fingerprint as (s: string) => string);

describe("narrator rule lines need a test (TC-7.5)", () => {
  it("reads the string lines of the rule array, decoded", () => {
    expect((ruleLines as (s: string) => string[])(SRC)).toEqual(["VOICE. Stay fully in character.", "", "Never say the host is tired of the show."]);
  });
  it("a line added after the baseline, with no manifest entry, fails; with an entry it passes (this fails on main: there is no check)", () => {
    const base = baselineOf(["VOICE. Stay fully in character."]);
    const lines = (ruleLines as (s: string) => string[])(SRC);
    expect(check(lines, base, [])).toHaveLength(1);
    expect(check(lines, base, [{ id: "ORW-1", rule: "Never say the host is tired", test: "tests/unit/x.test.ts" }])).toEqual([]);
  });
  it("an edited baseline line is a new line and needs an entry", () => {
    const edited = ["VOICE. Stay fully in character, always."];
    expect(check(edited, baselineOf(["VOICE. Stay fully in character."]), [])).toHaveLength(1);
  });
  it("a stale entry, a too-short rule, a missing test file and an entry with no test all fail", () => {
    const lines = ["VOICE. Stay fully in character."];
    const base = baselineOf(lines);
    expect(check(lines, base, [{ id: "ORW-1", rule: "a rule that is no longer in the text", test: "t.test.ts" }])[0]).toContain("stale");
    expect(check(lines, base, [{ id: "ORW-1", rule: "short", test: "t.test.ts" }])[0]).toContain("at least");
    expect(check(lines, base, [{ id: "ORW-1", rule: "VOICE. Stay fully in character.", test: "missing.test.ts" }], () => false)[0]).toContain("does not exist");
    expect(check(lines, base, [{ id: "ORW-1", rule: "VOICE. Stay fully in character." }])[0]).toContain("needs an id and a test");
  });
  it("withoutRule takes the line out of the source and nothing else (the verify script's mutation)", () => {
    const out = (withoutRule as (s: string, r: string) => string)(SRC, "Never say the host is tired");
    expect(out).not.toContain("tired of the show");
    expect(out).toContain("VOICE. Stay fully in character.");
    expect(() => (withoutRule as (s: string, r: string) => string)(SRC, "a rule that is not here at all")).toThrow();
  });
  it("the real repo passes: every current line is baseline or covered, and every entry is live", () => {
    expect((checkRepo as (r: string) => string[])(process.cwd())).toEqual([]);
    expect(readFileSync("ci/narrator_rules_baseline.json", "utf8").length).toBeGreaterThan(1000);
  });
});
