#!/usr/bin/env node
// ORW-1679 follow-up (CI speed): regenerate ci/bdd-durations.json from the logs of green `bdd` legs of CI runs. Each leg prints `[bdd-shard] <feature> <seconds>` lines; a feature seen in
// several logs (several runs) is recorded at its MEDIAN, so one contended run cannot skew the split. Like the unit table it is only a balancing hint (a stale entry makes a leg slower, never
// skips or doubles a feature). Usage:
//   for each bdd leg job id of 2-3 green main runs:  gh api repos/<owner>/<repo>/actions/jobs/<id>/logs > bdd-<n>.log
//   node ci/refresh-bdd-durations.mjs bdd-*.log
// It also stamps ci/durations-stamp.json, which `ci/check_durations_fresh.py` (in the fast checks) reads to warn when the tables are older than 7 days.
import { readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";

const table = process.env.ORWELL_BDD_DURATIONS_TABLE ? resolve(process.env.ORWELL_BDD_DURATIONS_TABLE) : resolve(import.meta.dirname, "bdd-durations.json");
const files = process.argv.slice(2);
if (files.length === 0) {
  console.error("usage: node ci/refresh-bdd-durations.mjs <bdd leg log>...");
  process.exit(2);
}
const samples = new Map();
for (const f of files) {
  for (const line of readFileSync(f, "utf8").split("\n")) {
    const m = /\[bdd-shard\] (docs\/features\/\S+\.feature) ([\d.]+)\s*$/.exec(line);
    if (m) samples.set(m[1], [...(samples.get(m[1]) ?? []), Number(m[2])]);
  }
}
if (samples.size === 0) {
  console.error("no [bdd-shard] lines in the logs: the table is left untouched");
  process.exit(1);
}
const median = (v) => {
  const s = [...v].sort((a, b) => a - b);
  const mid = s.length >> 1;
  return s.length % 2 ? s[mid] : (s[mid - 1] + s[mid]) / 2;
};
const out = {};
for (const k of [...samples.keys()].sort()) out[k] = Math.round(median(samples.get(k)) * 10) / 10;
writeFileSync(table, JSON.stringify(out, null, 2) + "\n");
if (!process.env.ORWELL_BDD_DURATIONS_TABLE) writeFileSync(resolve(import.meta.dirname, "durations-stamp.json"), JSON.stringify({ refreshedAt: new Date().toISOString().slice(0, 10) }) + "\n");
console.log(`bdd-durations: ${samples.size} features from ${files.length} log(s)`);
