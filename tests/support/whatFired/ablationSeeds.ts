import { existsSync, readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";

/**
 * ORW-1581: which played seasons the flag ablations replay. `longest:N` takes the N seasons the player lasted longest in (then the longest runs), from the `season-<seed>.json` files in the trace folder: a flag
 * that only acts late can fire only in a season the player is still in, and which seed that is moves with every game change. A plain list (`1,2`) is taken as written.
 */
export function ablationSeeds(spec: string | undefined, traceDir: string): number[] {
  const m = /^longest:(\d+)$/.exec(spec ?? "");
  if (!m) return spec ? spec.split(",").map(Number) : [1];
  const played = (existsSync(traceDir) ? readdirSync(traceDir) : [])
    .filter((f) => /^season-\d+\.json$/.test(f))
    .map((f) => JSON.parse(readFileSync(join(traceDir, f), "utf8")) as { seed: number; week: number; playerOutWeek?: number; messages: number })
    .filter((r) => existsSync(join(traceDir, `trace-${r.seed}.json`)));
  const best = played.sort((a, b) => (b.playerOutWeek ?? b.week) - (a.playerOutWeek ?? a.week) || b.messages - a.messages || a.seed - b.seed).slice(0, Number(m[1])).map((r) => r.seed);
  return best.length ? best : [1];
}
