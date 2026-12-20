import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { testTmpDir } from "../support/freshTmpDir";
import { ablationSeeds, seedsForStep } from "../support/whatFired/ablationSeeds";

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

describe("ORW-1633: the nightly also replays the season the player left earliest", () => {
  it("`+early` adds the earliest pre-jury exit after the longest seasons, never twice, and nothing when no one left early", () => {
    const dir = testTmpDir("orw1633-");
    const put = (seed: number, playerOutWeek: number | undefined, messages: number): void => {
      writeFileSync(join(dir, `season-${seed}.json`), JSON.stringify({ seed, week: 14, playerOutWeek, messages }));
      writeFileSync(join(dir, `trace-${seed}.json`), "[]");
    };
    put(1, 3, 774); put(2, 1, 396); put(3, 10, 2586); put(4, undefined, 900); put(6, 10, 2000);
    expect(ablationSeeds("longest:3+early", dir)).toEqual([4, 3, 6, 2]);
    expect(ablationSeeds("longest:3", dir)).toEqual([4, 3, 6]);
    const late = testTmpDir("orw1633b-");
    writeFileSync(join(late, "season-7.json"), JSON.stringify({ seed: 7, week: 14, playerOutWeek: 9, messages: 2000 })); writeFileSync(join(late, "trace-7.json"), "[]");
    expect(ablationSeeds("longest:1+early", late)).toEqual([7]);
  });

  it("the nightly asks for it", () => expect(read(".github/workflows/what-fired-nightly.yml")).toContain("--ablate-seeds longest:3+early"));
});

describe("ORW-1633: the nightly measures what the plain script cannot see", () => {
  const player = read("tests/support/whatFired/player.ts");
  it("every nightly run of a seed (baseline, determinism, restart, ablation) turns it on, so they still compare", () => {
    const script = read("scripts/what-fired.ts");
    expect(script.match(/playSeason\(\{[^)]*\}\)/g)?.every((c) => c.includes("measureMore: true"))).toBe(true);
    expect(script.match(/measureMore: true/g)?.length).toBe(4);
  });
  it("reads what the narrator is handed, traces one read after the crown, and the new moves sit behind the option only", () => {
    for (const tool of ["getMomentPrompt", "npcVoice", "playerReceipts", "seasonRetrospective", "hallOfFame"]) expect(player).toContain(`read("${tool}"`);
    expect(player).toContain("if (opts.measureMore === true) await measureTurn(t, present);");
    expect(player).toMatch(/if \(finished && opts\.measureMore === true/);
  });
});

describe("ORW-1633 slice 2: the nightly also replays the season where a pre-show tie met a nomination most", () => {
  it("`+tie` adds the season with the most tie touches that is not already picked, after `+early`; none when no season had one", () => {
    const dir = testTmpDir("orw1633t-");
    const put = (seed: number, playerOutWeek: number | undefined, messages: number, tieTouches?: number): void => {
      writeFileSync(join(dir, `season-${seed}.json`), JSON.stringify({ seed, week: 14, playerOutWeek, messages, ...(tieTouches !== undefined ? { tieTouches } : {}) }));
      writeFileSync(join(dir, `trace-${seed}.json`), "[]");
    };
    put(1, 3, 774, 5); put(2, 1, 396, 9); put(3, 10, 2586, 40); put(4, undefined, 900); put(6, 10, 2000, 0); put(8, 6, 1500, 7);
    expect(ablationSeeds("longest:3+early+tie", dir)).toEqual([4, 3, 6, 2, 8]);
    expect(ablationSeeds("longest:3+tie", dir)).toEqual([4, 3, 6, 2]);
    const none = testTmpDir("orw1633u-");
    writeFileSync(join(none, "season-7.json"), JSON.stringify({ seed: 7, week: 14, messages: 2000 })); writeFileSync(join(none, "trace-7.json"), "[]");
    expect(ablationSeeds("longest:1+early+tie", none)).toEqual([7]);
  });

  it("the nightly asks for it, and the measuring player takes the five steps behind the option", () => {
    expect(read(".github/workflows/what-fired-nightly.yml")).toContain("--ablate-seeds longest:3+early+tie");
    const player = read("tests/support/whatFired/player.ts");
    expect(player).toMatch(/if \(opts\.measureMore === true\) \{ await must\("updateCasting"/);
    const turn = player.slice(player.indexOf("const measureTurn"), player.indexOf("const talk = async"));
    for (const step of ['social("turnIn"', "await walkIn()", 'social("confront", { npcId: f.subject', "rec.tieTouches ="]) expect(turn).toContain(step);
    expect(player).toContain('social("moveTo", { room: talk.houseLife.place })');
    expect(player).toMatch(/if \(opts\.measureMore === true && lateNights < LATE_NIGHTS && k === 0 && holdsHoh\(\)\)/);
  });
});

describe("ORW-1724: a flag with a measuring step is replayed first in the seasons it was taken in", () => {
  it("most takes first, capped, then the common picks without repeats; a flag with no step keeps the common picks", () => {
    const dir = testTmpDir("orw1724-");
    const put = (seed: number, steps: Record<string, number>, trace = true): void => {
      writeFileSync(join(dir, `season-${seed}.json`), JSON.stringify({ seed, week: 14, messages: 100, steps }));
      if (trace) writeFileSync(join(dir, `trace-${seed}.json`), "[]");
    };
    put(1, {}); put(2, { "tie-touch": 1 }); put(3, { "tie-touch": 3 }); put(4, { "tie-touch": 3 }); put(5, { "tie-touch": 9 }, false); put(6, { "tie-touch": 2, other: 7 }); put(7, { "tie-touch": 1 }); put(8, { "tie-touch": 1 });
    expect(seedsForStep(["tie-touch"], dir, [4, 1])).toEqual([3, 4, 6, 2, 1]);
    expect(seedsForStep([], dir, [4, 1])).toEqual([4, 1]);
    expect(seedsForStep(["walk-in-group"], dir, [4, 1])).toEqual([4, 1]);
  });

  it("the nightly's ablation loop uses it", () => {
    expect(read("scripts/what-fired.ts")).toContain("seedsForStep(SCRIPT_STEPS[f.envKey]?.steps ?? [], traceDir, seeds)");
  });
});
