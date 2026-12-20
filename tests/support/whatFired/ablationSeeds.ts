import { existsSync, readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";

/** ORW-1633: an exit before this week is an early one (the jury forms later). */
export const EARLY_EXIT_BEFORE_WEEK = 5;

/**
 * ORW-1581: which played seasons the flag ablations replay. `longest:N` takes the N seasons the player lasted longest in (then the longest runs), from the `season-<seed>.json` files in the trace folder: a flag
 * that only acts late can fire only in a season the player is still in, and which seed that is moves with every game change. A plain list (`1,2`) is taken as written.
 */
export function ablationSeeds(spec: string | undefined, traceDir: string): number[] {
  const m = /^longest:(\d+)(\+early)?(\+tie)?$/.exec(spec ?? "");
  if (!m) return spec ? spec.split(",").map(Number) : [1];
  const played = (existsSync(traceDir) ? readdirSync(traceDir) : [])
    .filter((f) => /^season-\d+\.json$/.test(f))
    .map((f) => JSON.parse(readFileSync(join(traceDir, f), "utf8")) as { seed: number; week: number; playerOutWeek?: number; messages: number; tieTouches?: number })
    .filter((r) => existsSync(join(traceDir, `trace-${r.seed}.json`)));
  const best = played.sort((a, b) => (b.playerOutWeek ?? b.week) - (a.playerOutWeek ?? a.week) || b.messages - a.messages || a.seed - b.seed).slice(0, Number(m[1])).map((r) => r.seed);
  // ORW-1633: `+early` also replays the season the player left earliest (before the jury), for what only an early exit opens (watching from the couch); it runs last, so a flag that fires sooner never pays for it
  if (m[2]) { const early = played.filter((r) => r.playerOutWeek !== undefined && r.playerOutWeek < EARLY_EXIT_BEFORE_WEEK && !best.includes(r.seed)).sort((a, b) => a.playerOutWeek! - b.playerOutWeek! || a.seed - b.seed)[0]; if (early) best.push(early.seed); }
  // ORW-1633: `+tie` also replays the season where a pre-show tie met a nomination most often (the HOH or a voter tied to a nominee), for TIE_BEHAVIOR; last, after `+early`
  if (m[3]) { const tie = played.filter((r) => (r.tieTouches ?? 0) > 0 && !best.includes(r.seed)).sort((a, b) => b.tieTouches! - a.tieTouches! || a.seed - b.seed)[0]; if (tie) best.push(tie.seed); }
  return best.length ? best : [1];
}

/** ORW-1724: how many seasons, at most, a flag with a measuring step is also replayed in (one process each, and it stops at the first one it fires in). */
export const STEP_SEEDS_MAX = 4;

/**
 * ORW-1724: the seasons where the scripted player took a flag's measuring step (`SeasonRecord.steps`), most takes first, then lowest seed. The report says "taken N times, and it changed nothing" from
 * the ablations, so a flag taken in a season the ablation never replayed was read as changing nothing (TIE_BEHAVIOR and WALKIN_GROUPS on 12-19 and 12-20: each fires when replayed in the season it was
 * taken in). A flag is therefore replayed in the seasons it was taken in first; `rest` (the common picks) follow, without repeats.
 */
export function seedsForStep(steps: readonly string[], traceDir: string, rest: readonly number[]): number[] {
  const played = (existsSync(traceDir) ? readdirSync(traceDir) : [])
    .filter((f) => /^season-\d+\.json$/.test(f))
    .map((f) => JSON.parse(readFileSync(join(traceDir, f), "utf8")) as { seed: number; steps?: Record<string, number> })
    .filter((r) => existsSync(join(traceDir, `trace-${r.seed}.json`)))
    .map((r) => ({ seed: r.seed, n: steps.reduce((t, x) => t + (r.steps?.[x] ?? 0), 0) }))
    .filter((r) => r.n > 0)
    .sort((a, b) => b.n - a.n || a.seed - b.seed)
    .slice(0, STEP_SEEDS_MAX)
    .map((r) => r.seed);
  return [...played, ...rest.filter((s) => !played.includes(s))];
}
