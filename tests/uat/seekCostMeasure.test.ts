import { describe, it } from "vitest";
import { playSeason } from "../support/whatFired/player";
import { setSeekStats, seekStats } from "../../src/engine/copresenceSpread";

/**
 * ORW-844 slice 0: how much of a late message is `seekTargets`? A MEASUREMENT, not a gate: it prints, per block of messages, the ms a message takes and the share of it spent in `seekTargets`
 * (and how many pairs, candidates and motive calls it works through). Skipped unless `ORWELL_SEEK_MEASURE=1`, so it never runs in CI. Roles only; no assertions.
 *   ORWELL_SEEK_MEASURE=1 ORWELL_SEEK_SEEDS=12,4 ORWELL_SEEK_MESSAGES=1400 npx vitest run tests/uat/seekCostMeasure.test.ts
 */
const on = process.env.ORWELL_SEEK_MEASURE === "1";
const SEEDS = (process.env.ORWELL_SEEK_SEEDS ?? "12").split(",").map(Number);
const MESSAGES = Number(process.env.ORWELL_SEEK_MESSAGES ?? 1000);
const BLOCK = Number(process.env.ORWELL_SEEK_BLOCK ?? 200);

describe.skipIf(!on)("seekTargets cost over a played season (ORW-844 slice 0)", () => {
  for (const seed of SEEDS) {
    it(`seed ${seed}`, async () => {
      const rows: string[] = [];
      let msg = 0, t0 = performance.now(), calls0 = 0, ms0 = 0, pairs0 = 0, cand0 = 0;
      setSeekStats(true);
      // the real path (the player channel; the same driver ORW-832's flatness test plays), so the ms a message takes includes the checkpoint, the snapshots and the tick
      const rec = await playSeason({ seed, user: `wf-${seed}`, maxMessages: MESSAGES, watch: async ({ msg: m }) => {
        if ((m + 1) % BLOCK !== 0) return false;
        msg = m + 1;
        const now = performance.now(), wall = now - t0, seek = seekStats.ms - ms0;
        rows.push(`seed ${seed} msgs ${msg - BLOCK + 1}-${msg}: ${(wall / BLOCK).toFixed(1)} ms/msg, seek ${(seek / BLOCK).toFixed(1)} ms/msg (${((100 * seek) / wall).toFixed(0)}%), ${((seekStats.calls - calls0) / BLOCK).toFixed(1)} calls/msg, ${((seekStats.pairs - pairs0) / BLOCK).toFixed(0)} pairs/msg, ${((seekStats.candidates - cand0) / BLOCK).toFixed(0)} candidates/msg`);
        t0 = now; calls0 = seekStats.calls; ms0 = seekStats.ms; pairs0 = seekStats.pairs; cand0 = seekStats.candidates;
        return false;
      } });
      setSeekStats(false);
      rows.push(`seed ${seed} stopped: ${rec.stopped}`);
      console.log("SEEKCOST\n" + rows.join("\n"));
    }, 3_600_000);
  }
});
