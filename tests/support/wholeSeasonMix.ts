import { mixShares, MIX_KINDS, type MixScene } from "./houseMixDriver";

/**
 * ORW-702: the WHOLE-SEASON house-life mix target and the machinery that measures a played season against it. ONE module: the band numbers and the hard rules live only
 * here (the guard test, the weekly report and the unit tests all read it). ORW-991 (Ryne 2026-11-26): they are a REPORT, tracked weekly; the KNOWN_RED ratchet is gone and a
 * build fails only on a broken mix (tests/support/brokenBounds.ts).
 *
 * The target is the PO-agreed one of 2026-11-20 (vault note "Memory/Whole Season Mix Target Proposal.md"; card ORW-702). Shares are of house-life scenes (bonding / strategy /
 * gossip / conflict) while the player is still in the game, by season PHASE taken from the game WEEK the scene happened in (never from a message count).
 * Changing a band needs a new PO ruling.
 * The week-1 guard (tests/uat/houseMixGuard.test.ts, its own REFERENCE) is a separate, untouched guard.
 */
export type Kind = (typeof MIX_KINDS)[number];
export type Phase = "early" | "mid" | "late";
export const PHASES: readonly Phase[] = ["early", "mid", "late"];

/** Early = weeks 1-3, mid = weeks 4-8, late = week 9 on. */
export function phaseOfWeek(week: number): Phase { return week <= 3 ? "early" : week <= 8 ? "mid" : "late"; }

/** The agreed bands, percent of scenes: [low, high] per kind per phase. */
export const BANDS: Record<Phase, Record<Kind, readonly [number, number]>> = {
  early: { bonding: [32, 42], strategy: [24, 32], gossip: [22, 32], conflict: [4, 9] },
  mid: { bonding: [24, 34], strategy: [26, 34], gossip: [26, 36], conflict: [7, 13] },
  late: { bonding: [20, 30], strategy: [28, 38], gossip: [24, 34], conflict: [10, 16] },
};
/** Hard rules, in every phase (floors apply from mid on). */
export const HARD = { strategyBelow: 50, anyActivityAtMost: 45, gossipAtLeastFromMid: 22, strategyAtLeastFromMid: 24, conflictAtMost: 16 } as const;

export interface Share { n: number; bonding: number; strategy: number; gossip: number; conflict: number }
export type PhaseShares = Record<Phase, Share>;

/** Pool scenes (from any number of seasons) per phase: one pooled count per phase, so a season with few scenes in a phase weighs less. Only scenes while the player was in. */
export function poolByPhase(scenes: readonly MixScene[]): PhaseShares {
  const out = {} as PhaseShares;
  for (const p of PHASES) out[p] = mixShares(scenes.filter((s) => !s.playerOut && phaseOfWeek(s.week) === p));
  return out;
}

/** Fewer player-in scenes than this in a phase and that phase is read from every scene of the house instead (see poolSeason). */
export const MIN_PLAYER_IN_SCENES = 100;
export interface SeasonPool { shares: PhaseShares; /** per phase: which scenes were read */ basis: Record<Phase, "player-in" | "house-after-player-left"> }
/**
 * The whole-season reading. The scripted talking player is voted out in the early-mid weeks (weeks 4-5 in the measured seasons), so the late weeks (9 on) are played by the house
 * alone: a phase with fewer than MIN_PLAYER_IN_SCENES player-in scenes is read from ALL the house's scenes instead, and the basis is printed beside it. (The house's own
 * life does not depend on the player watching; a spectator-era house is the closest reading of the late game this player reaches.)
 */
export function poolSeason(scenes: readonly MixScene[], minPlayerIn = MIN_PLAYER_IN_SCENES): SeasonPool {
  const inGame = poolByPhase(scenes), everyone = poolByPhase(scenes.map((x) => ({ ...x, playerOut: false })));
  const shares = {} as PhaseShares, basis = {} as SeasonPool["basis"];
  for (const p of PHASES) { const spectator = inGame[p].n < minPlayerIn && everyone[p].n > inGame[p].n; shares[p] = spectator ? everyone[p] : inGame[p]; basis[p] = spectator ? "house-after-player-left" : "player-in"; }
  return { shares, basis };
}

/**
 * ORW-702 (Coordinator ruling 2026-12-23): the bands apply while the PLAYER is in the house. The endgame house after the player has left fights more (about 19% conflict late against about 8% with the
 * player in: two instruments agreed) and that is realistic, not a defect. This is that reading, kept apart: only the scenes played after the player left, read as the house's own life. A report, never judged
 * against the bands (only the broken bounds apply to it).
 */
export function houseAfterPlayerLeft(scenes: readonly MixScene[]): PhaseShares {
  return poolByPhase(scenes.filter((x) => x.playerOut).map((x) => ({ ...x, playerOut: false })));
}

export interface RuleResult { id: string; phase: Phase; pass: boolean; value: number; /** how far outside the limit (0 when it passes) */ miss: number; /** how far inside the limit when it passes (0 when it fails) */ room: number; what: string }

const r1 = (x: number): number => +x.toFixed(1);
/** Every band and hard rule for one phase, evaluated on the pooled shares. A phase with no scenes is not evaluated (the guard asserts the scene count separately). */
export function evaluate(shares: PhaseShares): RuleResult[] {
  const out: RuleResult[] = [];
  for (const phase of PHASES) {
    const s = shares[phase];
    if (s.n === 0) continue;
    const add = (id: string, value: number, lo: number, hi: number, what: string): void => {
      const miss = value < lo ? lo - value : value > hi ? value - hi : 0;
      out.push({ id: `${phase}:${id}`, phase, pass: miss === 0, value: r1(value), miss: r1(miss), room: miss === 0 ? r1(Math.min(value - lo, hi - value)) : 0, what });
    };
    for (const k of MIX_KINDS) add(`band-${k}`, s[k], BANDS[phase][k][0], BANDS[phase][k][1], `${k} share within its ${phase} band ${BANDS[phase][k][0]}-${BANDS[phase][k][1]}`);
    add("strategy-below-50", s.strategy, -Infinity, HARD.strategyBelow - 0.05, "strategy (game talk) under 50%");
    add("no-activity-above-45", Math.max(s.bonding, s.strategy, s.gossip, s.conflict), -Infinity, HARD.anyActivityAtMost, "no single activity above 45%");
    add("conflict-at-most-16", s.conflict, -Infinity, HARD.conflictAtMost, "conflict at most 16%");
    if (phase !== "early") {
      add("gossip-at-least-22", s.gossip, HARD.gossipAtLeastFromMid, Infinity, "gossip at least 22% from mid on");
      add("strategy-at-least-24", s.strategy, HARD.strategyAtLeastFromMid, Infinity, "strategy at least 24% from mid on");
    }
  }
  return out;
}


/** In or out of its band, for the nightly table: "ok" or "OUT". */
export function inBand(phase: Phase, kind: Kind, value: number): boolean { const [lo, hi] = BANDS[phase][kind]; return value >= lo && value <= hi; }
export const fmtShare = (s: Share): string => `${s.bonding.toFixed(1)}/${s.strategy.toFixed(1)}/${s.gossip.toFixed(1)}/${s.conflict.toFixed(1)} n${s.n}`;


// ---- ORW-702 slice 3: the guard judges on INTERVALS across seasons, not on one pooled number --------------------------------------------------------------------------------
/** A small seeded stream (mulberry32), so the same seasons always give the same interval. */
function mulberry(seed: number): () => number { let a = seed >>> 0; return () => { a = (a + 0x6d2b79f5) >>> 0; let t = a; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }

export interface Interval { lo: number; hi: number }
export type PhaseIntervals = Record<Phase, Record<Kind, Interval>>;
/**
 * The 90% bootstrap interval of every kind's share in every phase, resampling whole SEASONS (the unit that varies: a season is one trajectory, its scenes are not independent).
 * Each resample is read the way the real pool is (`poolSeason`), so a phase read from the house after the player left is read the same way here. Deterministic for the same seasons.
 */
export function bootstrapIntervals(seasons: readonly (readonly MixScene[])[], resamples = 600, seed = 702, minPlayerIn = MIN_PLAYER_IN_SCENES): PhaseIntervals {
  const rnd = mulberry(seed), draws: Record<Phase, Record<Kind, number[]>> = { early: { bonding: [], strategy: [], gossip: [], conflict: [] }, mid: { bonding: [], strategy: [], gossip: [], conflict: [] }, late: { bonding: [], strategy: [], gossip: [], conflict: [] } };
  for (let b = 0; b < resamples; b++) {
    const pick = Array.from({ length: seasons.length }, () => seasons[Math.floor(rnd() * seasons.length)]!);
    const { shares } = poolSeason(pick.flat(), minPlayerIn);
    for (const p of PHASES) if (shares[p].n > 0) for (const k of MIX_KINDS) draws[p][k].push(shares[p][k]);
  }
  const out = {} as PhaseIntervals;
  for (const p of PHASES) { out[p] = {} as Record<Kind, Interval>; for (const k of MIX_KINDS) { const v = draws[p][k].sort((x, y) => x - y); out[p][k] = v.length ? { lo: v[Math.floor(0.05 * (v.length - 1))]!, hi: v[Math.ceil(0.95 * (v.length - 1))]! } : { lo: 0, hi: 100 }; } }
  return out;
}

export interface HardVerdict { id: string; phase: Phase; /** "violated": the whole interval is past the limit (the house is certainly past it). "at-risk": the point is past it but the interval still reaches it. "ok". */ status: "ok" | "at-risk" | "violated"; value: number; interval: Interval; what: string }
/** The hard rules of HARD, judged on the intervals: a rule FAILS only when the whole 90% interval is past its limit; a point past the limit with an interval that still reaches it is a warning. */
export function judgeHard(shares: PhaseShares, iv: PhaseIntervals): HardVerdict[] {
  const out: HardVerdict[] = [];
  for (const phase of PHASES) {
    if (shares[phase].n === 0) continue;
    const add = (id: string, kind: Kind, over: boolean, limit: number, what: string): void => {
      const value = shares[phase][kind], i = iv[phase][kind];
      const past = over ? value > limit : value < limit, wholly = over ? i.lo > limit : i.hi < limit;
      out.push({ id: `${phase}:${id}`, phase, status: wholly ? "violated" : past ? "at-risk" : "ok", value: r1(value), interval: { lo: r1(i.lo), hi: r1(i.hi) }, what });
    };
    for (const k of MIX_KINDS) add(`${k}-at-most-45`, k, true, HARD.anyActivityAtMost, `${k} share at most ${HARD.anyActivityAtMost}%`);
    add("strategy-below-50", "strategy", true, HARD.strategyBelow - 0.05, "strategy (game talk) under 50%");
    add("conflict-at-most-16", "conflict", true, HARD.conflictAtMost, "conflict at most 16%");
    if (phase !== "early") { add("gossip-at-least-22", "gossip", false, HARD.gossipAtLeastFromMid, "gossip at least 22% from mid on"); add("strategy-at-least-24", "strategy", false, HARD.strategyAtLeastFromMid, "strategy at least 24% from mid on"); }
  }
  return out;
}

export interface BandVerdict { id: string; phase: Phase; /** "in": the point is inside the band. "near": outside, but the interval overlaps the band. "out": the whole interval is outside it. */ status: "in" | "near" | "out"; value: number; interval: Interval; band: readonly [number, number] }
export function judgeBands(shares: PhaseShares, iv: PhaseIntervals): BandVerdict[] {
  const out: BandVerdict[] = [];
  for (const phase of PHASES) {
    if (shares[phase].n === 0) continue;
    for (const k of MIX_KINDS) {
      const [lo, hi] = BANDS[phase][k], v = shares[phase][k], i = iv[phase][k];
      out.push({ id: `${phase}:band-${k}`, phase, status: v >= lo && v <= hi ? "in" : i.hi < lo || i.lo > hi ? "out" : "near", value: r1(v), interval: { lo: r1(i.lo), hi: r1(i.hi) }, band: [lo, hi] });
    }
  }
  return out;
}
