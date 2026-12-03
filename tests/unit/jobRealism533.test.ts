import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { SeededRandom } from "../../src/adapters/random/SeededRandom";
import { generateHouse } from "../../src/engine/characterFactory";
import { WORLD_JOBS, JOB_FLATTEN } from "../../src/engine/data/worldJobs";
import { emptyLedger, recordSeason, avoidSets, factsOfCast } from "../../src/domain/recentSeasons";
import { SEEDS, measure } from "../support/castRecurrence";

// ORW-533: jobs at the labour market's own frequency, with the recent-seasons memory (not a flattened weight) keeping a job from
// coming back season after season. Kevin: "as realistic as possible".
//
// Realism: the share of draws that are jobs with under 50,000 workers. The real labour market: 3.0% (computed below from the table).
// Before (JOB_FLATTEN 0.4): 18.4% of draws with no memory, 24.4% across 200 seasons played in a row with the memory.
// After (1): 3.2% and 8.0%. The memory raises it because it holds back the common jobs the last six seasons used.
// Repetition, seasons in a row with the memory (how a player meets casts): before, the most common job was in 11.0% of casts and two
// consecutive casts shared 0 jobs; after, 14.5% and 0. Without the memory (a first season) the common jobs repeat as they do in life:
// those ceilings are re-pinned in src/domain/poolRecurrence.json.

const RARE_WORKERS_K = 50;
// The weight is employment (thousands) times the castability lean of the job's major group; the lean lives in the table's build script.
const LEAN: Record<string, number> = JSON.parse(
  readFileSync("scripts/orw508-build-world-tables.py", "utf8").match(/^CASTABILITY = (\{.*\})$/m)![1]!,
);
const workersK = (job: string): number | null => {
  const j = WORLD_JOBS.find((x) => x.job === job);
  return !j || j.group === "legacy" ? null : j.weight / (LEAN[j.group] ?? 1);
};

function seasons(memory: boolean): string[][] {
  let ledger = emptyLedger();
  return SEEDS.map((seed) => {
    const { npcs } = generateHouse(new SeededRandom(seed), undefined, memory ? avoidSets(ledger) : undefined);
    if (memory) ledger = recordSeason(ledger, factsOfCast(npcs.map((n) => ({ name: n.name, vocation: n.character.vocation, hometown: n.character.hometown }))));
    return npcs.map((n) => String(n.character.vocation));
  });
}
const rareShare = (casts: string[][]): number => {
  const all = casts.flat();
  return all.filter((j) => { const w = workersK(j); return w !== null && w < RARE_WORKERS_K; }).length / all.length;
};

describe("ORW-533 jobs at real-world frequency", () => {
  it("the weight is the labour market's own (no flattening)", () => expect(JOB_FLATTEN).toBe(1));

  it("the real share of workers in jobs under 50,000 is about 3%, the number the draws are held to", () => {
    let all = 0, rare = 0;
    for (const j of WORLD_JOBS) { const w = workersK(j.job); if (w === null) continue; all += w; if (w < RARE_WORKERS_K) rare += w; }
    expect(Object.keys(LEAN).length).toBeGreaterThanOrEqual(20);
    expect(rare / all).toBeGreaterThan(0.02);
    expect(rare / all).toBeLessThan(0.04);
  });

  it("a first season (no memory) deals rare jobs at about the real share: at most 5% of draws (was 18.4%)", () => {
    expect(rareShare(seasons(false))).toBeLessThanOrEqual(0.05);
  });

  const played = seasons(true);
  it("seasons in a row (with the memory) deal at most 10% rare jobs (was 24.4%)", () => {
    expect(rareShare(played)).toBeLessThanOrEqual(0.1);
  });

  it("the memory keeps the repetition a player sees: no job in two consecutive casts, the most common job in at most 16% of casts", () => {
    const m = measure(played.map((c) => ({ vocation: c })), "vocation");
    expect(m.sharedConsecutive).toBe(0);
    expect(m.castPresenceMax).toBeLessThanOrEqual(0.16);
    expect(m.distinct).toBeGreaterThanOrEqual(360);
  });
});
