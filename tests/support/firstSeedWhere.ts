import { readFileSync, appendFileSync, mkdirSync } from "node:fs";
import { join, relative } from "node:path";
import { expect } from "vitest";

/**
 * ORW-880: a real-path test picks its seed instead of hard-pinning one.
 *
 * A played-season test needs a game that reaches some state (a jealous night, a week-2 house with a close and a distant friend, a quiet room of two). Pinning the
 * one seed that happened to reach it breaks on every gameplay change (ORW-853 re-pinned three). `firstSeedWhere` scans seeds in a FIXED order (the `hint` first, then
 * `from`..`to` ascending) and returns the first whose played game reaches the precondition. So it stays deterministic (the same code picks the same seed every run),
 * and it fails loudly, naming the range, when no seed in range gets there.
 *
 * The precondition is checked here, apart from the test's assertions: `reach` says only whether the game GOT to the state, and the test then asserts on what
 * happened there. A behaviour change can make the scan pick another seed, never make an assertion pass by having nothing to check.
 *
 * The sandbox name is part of a played game (ORW-852): `sandbox` maps each seed to its fixed name, and `reach` must play under that name.
 */
export interface SeedScan {
  /** First seed of the range (inclusive). */
  from: number;
  /** Last seed of the range (inclusive). */
  to: number;
  /** The fixed sandbox name for a seed (e.g. (s) => `wf-${s}`): never random, time-based or a counter. */
  sandbox: (seed: number) => string;
  /** The last seed(s) known to qualify: tried first, in this order, so the usual run plays only those games. When another seed is picked, a note says so. */
  hint?: number | number[];
  /** What the precondition is, for the failure message. */
  what?: string;
  /**
   * ORW-967: more than the default bound (`SCAN_BOUND`: a few seasons, a few minutes). A scan that needs more says so here, with why; without it a scan stops at the bound and
   * fails naming what it needed and the seeds it tried, never runs a shard into its time limit.
   */
  wide?: { maxSeasons: number; budgetMs?: number; reason: string };
}

/**
 * ORW-967 (Coordinator 2026-11-26: three unbounded scans hung CI shards when a gameplay change moved their hints): the default bound on a scan. At most `maxSeasons` seeds are
 * played (`n + extraSeasons` when n seeds are needed), and (a `wide` scan only, ORW-1397) no new season starts once `budgetMs` has passed. `ORWELL_SEED_SCAN_UNCAPPED=1` lifts both, for finding new hints
 * locally only (never set in CI).
 */
export const SCAN_BOUND = { maxSeasons: 5, extraSeasons: 4, budgetMs: 600_000 } as const;

const uncapped = (): boolean => process.env.ORWELL_SEED_SCAN_UNCAPPED === "1";

/** The bound a scan runs under: the default, or its `wide` override (which must say why). */
export function scanBound(scan: Pick<SeedScan, "wide" | "what">, n = 1): { maxSeasons: number; budgetMs: number } {
  if (uncapped()) return { maxSeasons: Number.POSITIVE_INFINITY, budgetMs: Number.POSITIVE_INFINITY };
  // ORW-1397: the DEFAULT scan is bounded by a season COUNT only. A wall-clock budget made the same seeds pass or fail with machine speed (a coverage run is slower, so its scan ran out of time before the seed that qualifies; the played seasons themselves are identical with and without coverage). Five or n+4 seasons of at most 1,500 messages is already a bound. Only a `wide` scan, which asks for many more seasons, keeps a time budget to protect the job cap.
  const base = { maxSeasons: n === 1 ? SCAN_BOUND.maxSeasons : n + SCAN_BOUND.extraSeasons, budgetMs: Number.POSITIVE_INFINITY };
  if (!scan.wide) return base;
  if (!scan.wide.reason?.trim()) throw new Error(`firstSeedWhere: a wider scan for ${scan.what ?? "the precondition"} must give its reason`);
  return { maxSeasons: Math.max(base.maxSeasons, scan.wide.maxSeasons), budgetMs: scan.wide.budgetMs ?? SCAN_BOUND.budgetMs };
}

/** Why a scan stopped before trying every seed in range, or undefined to go on. */
function stopReason(bound: { maxSeasons: number; budgetMs: number }, tried: number, startedAt: number): string | undefined {
  if (tried >= bound.maxSeasons) return `stopped at the bound: ${bound.maxSeasons} seasons tried (ORW-967; a scan that needs more passes \`wide\` with a reason, or re-hint it: ORWELL_SEED_SCAN_UNCAPPED=1 finds the seed locally)`;
  if (Date.now() - startedAt > bound.budgetMs) return `stopped at the bound: ${Math.round(bound.budgetMs / 1000)} s of scanning (ORW-967; a scan that needs more passes \`wide\` with a reason, or re-hint it: ORWELL_SEED_SCAN_UNCAPPED=1 finds the seed locally)`;
  return undefined;
}

export interface Found<T> {
  seed: number;
  sandbox: string;
  /** What `reach` returned for that seed (the played game stopped at the precondition). */
  at: T;
}

/**
 * A played-season driver throws this when its season never reaches the stop (the season ended, or the cap ran out). `firstSeedWhere` treats it as "this seed does
 * not qualify" and moves on; every other error is a real failure and is thrown.
 */
export class NotReached extends Error {
  readonly notReached = true;
}

const hints = (scan: Pick<SeedScan, "hint">): number[] => (scan.hint === undefined ? [] : Array.isArray(scan.hint) ? scan.hint : [scan.hint]);

const isNotReached = (e: unknown): boolean => e instanceof NotReached || (typeof e === "object" && e !== null && (e as { notReached?: unknown }).notReached === true);

/** The order seeds are tried in: the hint (if any), then from..to ascending, each once. */
/**
 * ORW-1013 - THE NIGHTLY SEED CATALOG (Ryne: "speed it up without lowering standards"). A nightly job on main records, for every scan, the first few seeds that reach its precondition
 * (`ORWELL_SEED_CATALOG_RECORD=<dir>`; .github/workflows/seed-catalog-nightly.yml: the normal scan, which goes on for up to RECORD_SEEDS qualifiers inside its normal bound) and publishes them; CI hands the latest catalog to the tests (`ORWELL_SEED_CATALOG=<file>`). A scan then tries
 * the catalog's seeds first, then its own hints, then the range: main's CURRENT qualifiers, so a fix that shifts seasons usually still finds one at once instead of costing a re-hint round.
 * Same preconditions, same assertions, same bound (ORW-967); only catalog seeds inside the scan's own range are used. No catalog, or no entry: the order is exactly as before.
 * The key is the test (file and name), the precondition's words and the scan's sandbox naming (the sandbox name is part of the game's identity; two tests can share the words).
 */
export const RECORD_SEEDS = 3;
/** The test running the scan (file and full name): two tests in one file can share a precondition's words but want different moments, so each keeps its own entry. */
function currentTest(): string {
  try { const st = expect.getState(); return `${st.testPath ? relative(process.cwd(), st.testPath) : ""}>${st.currentTestName ?? ""}`; } catch { return ""; }
}
export const catalogKey = (scan: Pick<SeedScan, "what" | "sandbox">, test: string = currentTest()): string => `${test}::${scan.what ?? ""}::${scan.sandbox(0)}`;
let catalogCache: { path: string; table: Record<string, number[]> } | undefined;
function catalogTable(): Record<string, number[]> {
  const path = process.env.ORWELL_SEED_CATALOG;
  if (!path) return {};
  if (catalogCache?.path === path) return catalogCache.table;
  let table: Record<string, number[]> = {};
  try {
    const raw = JSON.parse(readFileSync(path, "utf8")) as { scans?: Record<string, number[]> };
    table = raw.scans && typeof raw.scans === "object" ? raw.scans : {};
  } catch { table = {}; } // an unreadable catalog is no catalog: the old order
  catalogCache = { path, table };
  return table;
}
/**
 * ORW-1198: the seed index reaches past a scan's own range, up to PROBE_TO. A rare moment (the unanimous catch: about 1 season in 40) can sit outside 1..12 or 1..30 after a gameplay
 * merge; CI's one-seed probes (ci/seed-scan-rescue.mjs) search 1..PROBE_TO for it, and the index they write is honoured here, so no PR has to widen a range or re-hint a file.
 */
export const PROBE_TO = 60;
/** The highest seed a scan accepts from the index (its own `to`, or PROBE_TO when that is wider). */
export const indexTo = (scan: Pick<SeedScan, "to">): number => Math.max(scan.to, PROBE_TO);
/** The catalog's seeds for this scan, inside its own range or the probe range (none without a catalog, an entry, or a precondition name). */
export function catalogSeeds(scan: Pick<SeedScan, "from" | "to" | "what" | "sandbox">): number[] {
  if (!scan.what || typeof scan.sandbox !== "function") return [];
  const seeds = catalogTable()[catalogKey(scan)] ?? [];
  return seeds.filter((s) => Number.isInteger(s) && s >= scan.from && s <= indexTo(scan));
}

/**
 * ORW-1198 - ONE-SEED PROBES. `ORWELL_SEED_PROBE='{"key":"<catalogKey>","seeds":[7,8,9]}'` (set only by ci/seed-scan-rescue.mjs, in a child vitest process): the scan whose key matches plays
 * exactly those seeds (inside 1..PROBE_TO), uncapped, records every one that reaches its precondition (ORWELL_SEED_CATALOG_RECORD), and ends the test with SeedProbeDone (the probe
 * is about seeds, not verdicts). Every other scan runs as usual.
 */
interface Probe { key: string; seeds: number[] }
function probeFor(scan: SeedScan): Probe | undefined {
  const raw = process.env.ORWELL_SEED_PROBE;
  if (!raw || !scan.what) return undefined;
  try {
    const p = JSON.parse(raw) as Probe;
    return p.key === catalogKey(scan) && Array.isArray(p.seeds) ? { key: p.key, seeds: p.seeds.filter((s) => Number.isInteger(s) && s >= scan.from && s <= indexTo(scan)) } : undefined;
  } catch { return undefined; }
}
export class SeedProbeDone extends Error {
  readonly seedProbeDone = true;
}

/**
 * ORW-1198 - THE MISS LOG. When a scan finds no seed (`ORWELL_SEED_MISS_LOG=<file>`, set by CI), it appends one JSON line naming the test file, the test's full name and the scan's key, so
 * ci/seed-scan-rescue.mjs can probe exactly that scan on the code under test and re-run with the index it builds. A miss is a seed problem until the probe has searched 1..PROBE_TO;
 * only then is it reported as the moment being gone (a real behaviour change).
 */
function logMiss(scan: SeedScan, n: number): void {
  const file = process.env.ORWELL_SEED_MISS_LOG;
  if (!file || !scan.what) return;
  let testPath = "", testName = "";
  try { const st = expect.getState(); testPath = st.testPath ? relative(process.cwd(), st.testPath) : ""; testName = st.currentTestName ?? ""; } catch { /* outside a test */ }
  if (!testPath) return;
  appendFileSync(file, "\n" + JSON.stringify({ file: testPath, test: testName, key: catalogKey(scan), what: scan.what, n, from: scan.from, to: indexTo(scan) }) + "\n"); // ORW-1445: every record starts with a newline, so a torn tail left by a killed process cannot glue onto it
}
const recordDir = (): string | undefined => process.env.ORWELL_SEED_CATALOG_RECORD || undefined;
/** Nightly: append what this scan found (`<dir>/catalog-<pid>.jsonl`, one line per scan); the job merges the lines into the catalog. */
function recordFound(scan: SeedScan, seeds: number[], all = false): void {
  const dir = recordDir();
  if (!dir || !scan.what) return;
  mkdirSync(dir, { recursive: true });
  appendFileSync(join(dir, `catalog-${process.pid}.jsonl`), "\n" + JSON.stringify({ key: catalogKey(scan), seeds: all ? seeds : seeds.slice(0, RECORD_SEEDS) }) + "\n");
}

/**
 * ORW-1645: `ORWELL_SEED_SCAN_REVERSE=1` plays the range from its last seed down, with no catalog seeds and no hints, under the same bound. A scan that still passes does not
 * depend on which seed reaches its moment (the check that it survives the next change to the season path); one that fails names the seeds it tried. Local and CI checks only.
 */
export const seedScanReversed = (): boolean => process.env.ORWELL_SEED_SCAN_REVERSE === "1";

export function seedOrder(scan: Pick<SeedScan, "from" | "to" | "hint"> & Partial<Pick<SeedScan, "what" | "sandbox">>): number[] {
  if (!Number.isInteger(scan.from) || !Number.isInteger(scan.to) || scan.to < scan.from) throw new Error(`firstSeedWhere: bad seed range ${scan.from}..${scan.to}`);
  const out: number[] = [];
  if (seedScanReversed()) { for (let s = scan.to; s >= scan.from; s--) out.push(s); return out; }
  for (const c of scan.sandbox ? catalogSeeds(scan as SeedScan) : []) if (!out.includes(c)) out.push(c);
  for (const h of hints(scan)) if (!out.includes(h)) out.push(h);
  for (let s = scan.from; s <= scan.to; s++) if (!out.includes(s)) out.push(s);
  return out;
}

function noSeed(scan: SeedScan, n: number, got: number, tried: number[], why: string[], stopped?: string): Error {
  const outside = hints(scan).filter((h) => h < scan.from || h > scan.to);
  const hint = outside.length ? ` (and the hint ${outside.join(", ")})` : "";
  const need = n === 1 ? "" : ` (${got} of the ${n} needed)`;
  return new Error(`firstSeedWhere: ${scan.what ?? "the precondition"} never reached in ${tried.length} seed${tried.length === 1 ? "" : "s"}: no${n === 1 ? "" : "t enough"} seed${n === 1 ? "" : "s"} in ${scan.from}..${scan.to}${hint} reached ${scan.what ?? "the precondition"}${need} (tried ${tried.length}: ${why.join("; ")})${stopped ? `; ${stopped}` : ""}. ORW-1198: do not re-hint the file; CI probes 1..${indexTo(scan)} for this scan on this code and re-runs it (ci/seed-scan-rescue.mjs; locally: ORWELL_SEED_MISS_LOG=<file> on the run, then node ci/seed-scan-rescue.mjs --misses <file> -- <the same command>)`);
}

function note(scan: SeedScan, found: number[]): void {
  const h = hints(scan);
  const missed = h.filter((x) => !found.includes(x));
  const cat = catalogSeeds(scan); // ORW-1013: a seed main's catalog names is expected, not a stale hint
  if (h.length > 0 && found.some((x) => !h.includes(x) && !cat.includes(x))) console.warn(`firstSeedWhere: the hint seed${missed.length === 1 ? "" : "s"} ${missed.join(", ")} no longer reach${missed.length === 1 ? "es" : ""} ${scan.what ?? "the precondition"}; seed${found.length === 1 ? "" : "s"} ${found.join(", ")} ${found.length === 1 ? "does" : "do"} (no edit needed: CI's seed index, ORW-1198, finds the current seeds)`);
}

/** ORW-1198: a scan with no precondition words still gets an index entry, a probe and a miss line (its key is the test's own name, which already tells two tests apart). */
const named = (scan: SeedScan): SeedScan => (scan.what ? scan : { ...scan, what: "the test's precondition" });

/** The first `n` distinct seeds, in scan order, whose game reaches the precondition (for a test that checks a claim on several different games). */
export async function firstSeedsWhere<T>(n: number, reach: (seed: number, sandbox: string) => Promise<T | undefined> | T | undefined, scan: SeedScan): Promise<Array<Found<T>>> {
  scan = named(scan);
  const probe = probeFor(scan);
  if (probe) {
    const hit: number[] = [];
    for (const seed of probe.seeds) {
      try { if ((await reach(seed, scan.sandbox(seed))) !== undefined) hit.push(seed); } catch (e) { if (!isNotReached(e)) throw e; }
    }
    recordFound(scan, hit, true);
    throw new SeedProbeDone(`seed probe: ${hit.length ? hit.join(", ") : "none"} of ${probe.seeds.join(", ")} reach ${scan.what}`);
  }
  const out: Array<Found<T>> = [], tried: number[] = [], why: string[] = [];
  const recording = recordDir() !== undefined && !!scan.what;
  const want = recording ? Math.max(n, RECORD_SEEDS) : n; // ORW-1013: the nightly records a few qualifiers per scan
  const bound = scanBound(scan, n), startedAt = Date.now(); // ORW-1013: recording keeps the normal order and bound (lean): only the extra qualifiers inside it are recorded
  let stopped: string | undefined;
  for (const seed of seedOrder(scan)) {
    if (out.length >= want) break;
    if ((stopped = stopReason(bound, tried.length, startedAt))) break;
    const sandbox = scan.sandbox(seed);
    tried.push(seed);
    try {
      const at = await reach(seed, sandbox);
      if (at !== undefined) out.push({ seed, sandbox, at });
      else why.push(`${seed}: reached, precondition false`);
    } catch (e) {
      if (!isNotReached(e)) throw e;
      why.push(`${seed}: ${(e as Error).message}`);
    }
  }
  if (recording) recordFound(scan, out.map((f) => f.seed));
  if (out.length < n) { logMiss(scan, n); throw noSeed(scan, n, out.length, tried, why, stopped); }
  note(scan, out.map((f) => f.seed).slice(0, n));
  return out.slice(0, n);
}

/** The same scan for a synchronous driver (`playedGame`). */
export function firstSeedsWhereSync<T>(n: number, reach: (seed: number, sandbox: string) => T | undefined, scan: SeedScan): Array<Found<T>> {
  scan = named(scan);
  const probe = probeFor(scan);
  if (probe) {
    const hit: number[] = [];
    for (const seed of probe.seeds) {
      try { if ((reach(seed, scan.sandbox(seed))) !== undefined) hit.push(seed); } catch (e) { if (!isNotReached(e)) throw e; }
    }
    recordFound(scan, hit, true);
    throw new SeedProbeDone(`seed probe: ${hit.length ? hit.join(", ") : "none"} of ${probe.seeds.join(", ")} reach ${scan.what}`);
  }
  const out: Array<Found<T>> = [], tried: number[] = [], why: string[] = [];
  const recording = recordDir() !== undefined && !!scan.what;
  const want = recording ? Math.max(n, RECORD_SEEDS) : n; // ORW-1013: the nightly records a few qualifiers per scan
  const bound = scanBound(scan, n), startedAt = Date.now(); // ORW-1013: recording keeps the normal order and bound (lean): only the extra qualifiers inside it are recorded
  let stopped: string | undefined;
  for (const seed of seedOrder(scan)) {
    if (out.length >= want) break;
    if ((stopped = stopReason(bound, tried.length, startedAt))) break;
    const sandbox = scan.sandbox(seed);
    tried.push(seed);
    try {
      const at = reach(seed, sandbox);
      if (at !== undefined) out.push({ seed, sandbox, at });
      else why.push(`${seed}: reached, precondition false`);
    } catch (e) {
      if (!isNotReached(e)) throw e;
      why.push(`${seed}: ${(e as Error).message}`);
    }
  }
  if (recording) recordFound(scan, out.map((f) => f.seed));
  if (out.length < n) { logMiss(scan, n); throw noSeed(scan, n, out.length, tried, why, stopped); }
  note(scan, out.map((f) => f.seed).slice(0, n));
  return out.slice(0, n);
}

/** Play seeds in order until one reaches the precondition: `reach` returns the stopped game, or undefined (or throws NotReached) when this seed does not get there. */
export async function firstSeedWhere<T>(reach: (seed: number, sandbox: string) => Promise<T | undefined> | T | undefined, scan: SeedScan): Promise<Found<T>> {
  return (await firstSeedsWhere(1, reach, scan))[0]!;
}

/** The same scan for a synchronous driver (`playedGame`). */
export function firstSeedWhereSync<T>(reach: (seed: number, sandbox: string) => T | undefined, scan: SeedScan): Found<T> {
  return firstSeedsWhereSync(1, reach, scan)[0]!;
}
