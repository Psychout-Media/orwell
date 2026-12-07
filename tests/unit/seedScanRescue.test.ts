import { describe, it, expect } from "vitest";
import { spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { catalogKey } from "../support/firstSeedWhere";

/** ORW-1540: ci/seed-scan-rescue.mjs run for real, with the vitest the lockfile installs, against tests/unit/seedRescueFixture.test.ts. */
const FILE = "tests/unit/seedRescueFixture.test.ts";
const NAME = "ORW-1540 fixture: the rescue's target > a nested block, with the sweep's punctuation (and brackets) > per message, and per event: finds the stand-in's moment";
const WHAT = "the stand-in's moment";

function rescue(test: string): { status: number | null; out: string; index: () => { probed: Record<string, number[]> }; key: string } {
  const dir = mkdtempSync(join(tmpdir(), "rescue-test-"));
  const misses = join(dir, "misses.jsonl"), index = join(dir, "index.json");
  const key = catalogKey({ what: WHAT, sandbox: (s) => `rescue-fixture-${s}` }, `${FILE}>${test}`);
  writeFileSync(misses, JSON.stringify({ file: FILE, test, key, what: WHAT, n: 1, from: 1, to: 3 }) + "\n");
  const env: NodeJS.ProcessEnv = { ...process.env, ORWELL_SEED_PROBE_TMP: dir };
  // this run's own CI settings must not reach the child: its catalog, its miss log, its step summary
  for (const k of ["ORWELL_SEED_CATALOG", "ORWELL_SEED_CATALOG_RECORD", "ORWELL_SEED_MISS_LOG", "ORWELL_SEED_PROBE", "GITHUB_STEP_SUMMARY", "GITHUB_ACTIONS"]) delete env[k];
  const r = spawnSync("node", ["ci/seed-scan-rescue.mjs", "--misses", misses, "--out", index, "--parallel", "1"], { env, encoding: "utf8", timeout: 150_000 });
  return { status: r.status, out: `${r.stdout}${r.stderr}`, index: () => JSON.parse(readFileSync(index, "utf8")), key };
}

describe("ORW-1540 seed-scan-rescue", () => {
  it("plays the missed scan of a NAMED, nested test and indexes the seed it finds", () => {
    const r = rescue(NAME);
    expect(r.status, r.out).toBe(0);
    expect(r.index().probed[r.key]).toEqual([2]);
  }, 180_000);

  it("a probe that never reaches the scan is shown with its output, and is not called a lost moment", () => {
    const r = rescue("no such block > no such test");
    expect(r.status, r.out).toBe(1);
    expect(r.out).toContain("reported nothing");
    expect(r.out, "the child's last lines").toMatch(/Test Files\s.*skipped/);
    expect(r.out).not.toContain("the moment is gone");
  }, 180_000);
});
