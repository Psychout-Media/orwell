import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { testTmpDir } from "../support/freshTmpDir";
import { ablationSeeds } from "../support/whatFired/ablationSeeds";

const read = (p: string): string => readFileSync(fileURLToPath(new URL(`../../${p}`, import.meta.url)), "utf8");

describe("ORW-1581: the nightly flag check replays the seasons the player lasted longest in", () => {
  it("picks by weeks with the player, then run length; a season with no trace is not picked", () => {
    const dir = testTmpDir("orw1581-");
    const put = (seed: number, playerOutWeek: number | undefined, messages: number, trace = true): void => {
      writeFileSync(join(dir, `season-${seed}.json`), JSON.stringify({ seed, week: 14, playerOutWeek, messages }));
      if (trace) writeFileSync(join(dir, `trace-${seed}.json`), "[]");
    };
    put(1, 3, 774); put(2, 1, 396); put(3, 10, 2586); put(4, undefined, 900); put(5, undefined, 999, false); put(6, 10, 2000);
    expect(ablationSeeds("longest:3", dir)).toEqual([4, 3, 6]);
    expect(ablationSeeds("1,2", dir)).toEqual([1, 2]);
    expect(ablationSeeds(undefined, dir)).toEqual([1]);
  });

  it("the nightly asks for that, with every season's trace fetched, and stops at the first seed a flag fires in", () => {
    const yml = read(".github/workflows/what-fired-nightly.yml");
    expect(yml).toContain("--ablate-seeds longest:3");
    expect(yml).toMatch(/pattern: wf-seasons-\*\n\s+path: tmp\/wf\/traces\n\s+merge-multiple: true/);
    expect(read("scripts/what-fired.ts")).toContain("if (r.fired) break;");
  });
});
