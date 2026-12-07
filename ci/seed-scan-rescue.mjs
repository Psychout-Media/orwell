#!/usr/bin/env node
// ORW-1198 - THE SEED INDEX, BUILT BY CI FOR THE CODE UNDER TEST.
//
// A played-season test that needs a rare moment scans seeds for it (tests/support/firstSeedWhere.ts). Every gameplay merge moves which seeds reach which moment, so open PRs went red
// by sitting and each one re-hinted the same files, then conflicted with each other (ORW-1198, TC-0.19). Now no PR edits a hint. When a run fails and its scans logged a miss
// (ORWELL_SEED_MISS_LOG), this script:
//   1. probes each missed scan on THIS code, one seed per check, several vitest processes at a time (ORWELL_SEED_PROBE: the scan plays only the given seeds, records every
//      qualifier, and stops the test), over 1..PROBE_TO in fixed waves (deterministic: the same code finds the same seeds);
//   2. writes a seed index (the nightly catalog, with the probed seeds first for the missed scans) and re-runs the same command against it (ORWELL_SEED_CATALOG);
//   3. fails, naming the scan, when no seed in 1..PROBE_TO reaches its moment: that is no longer a seed problem, it is the moment gone (a real behaviour change).
// A failure that logged no miss is a real failure: the script exits 1 at once and re-runs nothing.
//
// usage: node ci/seed-scan-rescue.mjs --misses <file> [--out <index.json>] [--parallel N] [--chunk K] -- <the command that failed ...>
import { spawn } from "node:child_process";
import { readFileSync, existsSync, mkdtempSync, readdirSync, writeFileSync, appendFileSync } from "node:fs";
import { join } from "node:path";
import { tmpdir } from "node:os";

const argv = process.argv.slice(2);
const dash = argv.indexOf("--");
const opts = dash < 0 ? argv : argv.slice(0, dash);
const rerun = dash < 0 ? [] : argv.slice(dash + 1);
const opt = (name, dflt) => { const i = opts.indexOf(`--${name}`); return i >= 0 ? opts[i + 1] : dflt; };
const missFile = opt("misses");
const work = mkdtempSync(join(process.env.ORWELL_SEED_PROBE_TMP || tmpdir(), "seed-rescue-"));
const outFile = opt("out", join(work, "seed-index.json"));
const parallel = Math.max(1, Number(opt("parallel", process.env.SEED_PROBE_PARALLEL || "2")));
const chunk = Math.max(1, Number(opt("chunk", "3")));
const summary = (md) => { if (process.env.GITHUB_STEP_SUMMARY) appendFileSync(process.env.GITHUB_STEP_SUMMARY, md + "\n"); };

if (!missFile || !existsSync(missFile) || !readFileSync(missFile, "utf8").trim()) {
  console.log("seed-scan-rescue: the run failed and no seed scan logged a miss: a real failure, nothing to probe.");
  process.exit(1);
}

// One entry per missed scan (the key is the test file and name, the precondition's words and the sandbox naming).
const misses = new Map();
for (const line of readFileSync(missFile, "utf8").split("\n").filter(Boolean)) {
  let m; try { m = JSON.parse(line); } catch { continue; } // ORW-1445: a torn line is skipped, not fatal
  const had = misses.get(m.key);
  misses.set(m.key, { ...m, n: Math.max(m.n ?? 1, had?.n ?? 1) });
}

const escape = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
// expect.getState().currentTestName joins the names with " > ". vitest 5's -t matches against that same form; vitest 4's matched them joined by spaces. Accept both (ORW-1540: the
// space-only pattern selected no test on CI's vitest 5, so every probe ran nothing and each named scan was reported as a moment gone).
const namePattern = (test) => `^${test.split(" > ").map(escape).join("(?: > | )")}$`;
// A scan in a beforeAll hook logs no test name (it runs outside any test): `-t ^$` matched no test, vitest ran nothing and the probe "found" no seed in seconds, so the leg
// reported the moment as gone (realPathFavors, ORW-480). Run the whole file instead: its hook plays the probe and stops the suite (the probe ends the test either way).
const nameArgs = (test) => (test ? ["-t", namePattern(test)] : []);

function probe(m, seeds) {
  const rec = mkdtempSync(join(work, "rec-"));
  const env = { ...process.env, ORWELL_SEED_PROBE: JSON.stringify({ key: m.key, seeds }), ORWELL_SEED_CATALOG_RECORD: rec };
  delete env.ORWELL_SEED_MISS_LOG;
  delete env.GITHUB_ACTIONS; // the probe's own (expected) test failure is not a flake to list
  return new Promise((resolve) => {
    const child = spawn("npx", ["vitest", "run", m.file, ...nameArgs(m.test), "--testTimeout=3600000", "--maxWorkers=1", "--reporter=dot"], { env, stdio: ["ignore", "pipe", "pipe"] });
    // ORW-1540: keep the child's last output. A probe that played its seeds always writes a record (an empty one when none qualifies); one that wrote none never ran the scan or died.
    let tail = "";
    for (const stream of [child.stdout, child.stderr]) stream.setEncoding("utf8").on("data", (d) => { tail = (tail + d).slice(-4000); });
    child.on("close", (code) => {
      const found = [];
      let reported = false;
      for (const f of readdirSync(rec)) for (const l of readFileSync(join(rec, f), "utf8").split("\n").filter(Boolean)) {
        let rec; try { rec = JSON.parse(l); } catch { continue; } // ORW-1445: a torn line is skipped, not fatal
        const { key, seeds: got } = rec;
        if (key !== m.key) continue;
        reported = true;
        for (const s of got) if (!found.includes(s)) found.push(s);
      }
      resolve({ found, silent: reported ? undefined : { seeds, code, tail } });
    });
  });
}

const found = new Map([...misses.keys()].map((k) => [k, []]));
const silent = new Map(); // key -> how many probes reported nothing
const started = Date.now();
for (const m of misses.values()) {
  const to = m.to ?? 60, from = m.from ?? 1;
  const chunks = [];
  for (let s = from; s <= to; s += chunk) chunks.push(Array.from({ length: Math.min(chunk, to - s + 1) }, (_, i) => s + i));
  // fixed waves of `parallel` chunks, in seed order: stop after the first wave that brings the count to n (the same code always finds the same seeds)
  for (let w = 0; w < chunks.length && found.get(m.key).length < m.n; w += parallel) {
    const wave = chunks.slice(w, w + parallel);
    const results = await Promise.all(wave.map((c) => probe(m, c)));
    const hits = results.flatMap((r) => r.found);
    for (const { silent: s } of results) {
      if (!s) continue;
      if (!silent.has(m.key)) console.log(`seed-scan-rescue: the probe of seeds ${s.seeds.join(", ")} reported nothing (exit ${s.code}); its last lines:\n${s.tail.trimEnd().split("\n").slice(-30).join("\n") || "(no output)"}`);
      silent.set(m.key, (silent.get(m.key) ?? 0) + 1);
    }
    const have = found.get(m.key);
    for (const s of hits) if (!have.includes(s)) have.push(s);
    have.sort((a, b) => a - b);
    console.log(`seed-scan-rescue: ${m.file} > ${m.test}: seeds ${wave[0][0]}..${wave.at(-1).at(-1)} probed, qualifiers so far: ${have.join(", ") || "none"}`);
  }
}
const secs = Math.round((Date.now() - started) / 1000);

const lost = [...misses.values()].filter((m) => found.get(m.key).length < m.n);
if (lost.length) {
  for (const m of lost) {
    const verdict = silent.has(m.key)
      ? `${silent.get(m.key)} probe(s) reported nothing (the scan never ran, or crashed; see the last lines above), so this does not show whether the moment is reachable.`
      : "This is not a seed hint problem: the moment is gone, so a behaviour change removed it.";
    const msg = `${m.file} > ${m.test}: no${m.n > 1 ? `t enough` : ""} seed in ${m.from ?? 1}..${m.to ?? 60} reaches "${m.what}" on this code (${found.get(m.key).length} of ${m.n}). ${verdict}`;
    console.log(`::error file=${m.file}::${msg}`);
    summary(`- ORW-1198 seed index: ${msg}`);
  }
  process.exit(1);
}

// The index: the nightly catalog (if any) with the probed seeds first for each missed scan.
let base = {};
try { base = JSON.parse(readFileSync(process.env.ORWELL_SEED_CATALOG ?? "", "utf8")).scans ?? {}; } catch { base = {}; }
const scans = { ...base };
for (const [key, seeds] of found) scans[key] = [...seeds, ...(base[key] ?? []).filter((s) => !seeds.includes(s))];
writeFileSync(outFile, JSON.stringify({ generatedAt: new Date().toISOString(), probed: Object.fromEntries(found), scans }, null, 1));
const lines = [...misses.values()].map((m) => `- ${m.file} > ${m.test}: seeds ${found.get(m.key).join(", ")}`);
console.log(`seed-scan-rescue: index written (${outFile}) after ${secs} s of probing:\n${lines.join("\n")}`);
summary(`### ORW-1198 seed index (probed on this code, ${secs} s)\n\n${lines.join("\n")}\n`);

if (!rerun.length) process.exit(0);
console.log(`seed-scan-rescue: re-running against the index: ${rerun.join(" ")}`);
const env = { ...process.env, ORWELL_SEED_CATALOG: outFile, ORWELL_SEED_MISS_LOG: join(work, "misses-rerun.jsonl") };
const child = spawn(rerun[0], rerun.slice(1), { env, stdio: "inherit", shell: rerun.length === 1 });
child.on("close", (code) => process.exit(code ?? 1));
