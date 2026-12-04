import type { Beat, LiveSeasonState } from "./liveSeason";
import { nightBreakPending, vetoDrawStage, drawMissedMorning, longNightRunning } from "./liveSeason";
import type { TimeOfDay } from "./timeOfDay";
import { WAKE_HOUR, eventSpanHours, DAY_END_HOUR } from "./timeOfDay";
import { CLOCK } from "./sleepConstants";

/**
 * 0118 (in-game-time pivot, Phase 2) — THE DAY HAS A SHAPE. Each week's ceremonies sit at scheduled
 * in-game times, the player is TOLD when the next one lands ("the comp is this afternoon"), and when the
 * clock reaches that time the ceremony fires + gathers the whole house (the 0106 set-piece). This module
 * is the pure, deterministic, Vault-free schedule: a beat→phase map and two reads over the live state.
 *
 * It is a PURE READ — it never mutates the seeded sim, so everything built on it is calibration-identical,
 * and it is only ever SURFACED when the per-conversation clock is live (the 0108 golden replay that once pinned
 * that clock off was decommissioned 2026-07-21). In-game time only; never a wall clock.
 */

/** The player-facing structural milestones the schedule telegraphs (the ceremonies, not presentation drops). */
export type StructuralMilestone =
  | "hoh-competition"
  | "nominations"
  | "veto-draw"
  | "veto-competition"
  | "veto-ceremony"
  | "eviction"
  | "final-eviction"
  | "finale";

/**
 * The scheduled in-game PHASE each ceremony lands in — the day's shape, tunable in one place. Comps in the
 * AFTERNOON (the house has a morning to scramble first); ceremonies + evictions in the EVENING (the day
 * builds to them). The player is told this ahead of time, so every run-up conversation is primed for the
 * interruption. The day-position boundaries (which day each lands on) are owned by the existing night-gate
 * (0066/#1320); this map is the WITHIN-day slot.
 */
export const DAY_SCHEDULE: Record<StructuralMilestone, TimeOfDay> = {
  "hoh-competition": "afternoon",
  "nominations": "evening",
  // ORW-281 / ORW-116 (Ryne: "veto player draw in the morning"): the draw is a mini ceremony of its own, in the MORNING of the veto day; the competition follows that afternoon.
  "veto-draw": "morning",
  "veto-competition": "afternoon",
  "veto-ceremony": "evening",
  "eviction": "evening",
  "final-eviction": "evening",
  "finale": "evening",
};

/** Readable names for the telegraphed milestones (narration priming + the HUD cue). Public, Vault-free. */
export const MILESTONE_LABEL: Record<StructuralMilestone, string> = {
  "hoh-competition": "HOH competition",
  "nominations": "nomination ceremony",
  "veto-draw": "veto player draw",
  "veto-competition": "Power of Veto competition",
  "veto-ceremony": "veto ceremony",
  "eviction": "eviction",
  "final-eviction": "final eviction",
  "finale": "finale",
};

/**
 * ORW-370 (Ryne, 11-15: the panel is "a guide to player on what to expect"): the three-part Final HOH (0128) runs as THREE competitions on the one `hoh-competition` milestone. The schedule
 * (hold, due-ness, hours, narrator priming) is untouched - this only NAMES which part is next, so the panel can say "Final HOH part 2: this afternoon". Pure read; `null` for an ordinary
 * HOH (not the final three, or the flag off). `threePartOn` is the session's flag (`ctx().finalHohThreePart`).
 */
export function finalHohPartOf(live: LiveSeasonState | null | undefined, threePartOn: boolean): 1 | 2 | 3 | null {
  if (!threePartOn || !live || live.beat !== "hoh-competition" || live.active.length !== 3) return null;
  return live.finalHohPart ?? 1;
}

/** The readable name of a milestone, naming the Final HOH part when there is one (narration priming only; the status panel builds its own "Final HOH part N" text). */
export function milestoneLabel(m: StructuralMilestone, finalHohPart?: 1 | 2 | 3 | null): string {
  return m === "hoh-competition" && finalHohPart ? `Final HOH part ${finalHohPart}` : MILESTONE_LABEL[m];
}

const MILESTONE_BEATS: ReadonlySet<Beat> = new Set<Beat>(Object.keys(DAY_SCHEDULE) as Beat[]);

/** The clock-HOUR (8..32) a day-phase begins at (mirrors the per-beat clock's phase bands). */
function phaseStartHour(phase: TimeOfDay): number {
  const p = CLOCK.phaseStartsHour;
  switch (phase) {
    case "morning": return p.morning;
    case "afternoon": return p.afternoon;
    case "evening": return p.evening;
    case "night": return p.night;
    case "late-night": return p.lateNight;
  }
}

/**
 * ORW-565 (Ryne: "there should always be a gap in between"): the least in-game time between the veto DRAW finishing and the competition starting. Taken from the existing event-length table (a
 * ceremony's span, `eventSpanHours("ceremony")`), never a new number: the house gets at least one ceremony's worth of time to scramble. The competition is also never before its own afternoon start,
 * so the effective rule is: comp start = the later of the afternoon start and (draw finished + this gap).
 */
export const VETO_DRAW_TO_COMP_GAP_HOURS = eventSpanHours("ceremony");

export interface NextMilestone {
  /** The next ceremony the player is heading toward (the live loop's `beat`). */
  beat: StructuralMilestone;
  /** The in-game phase it is scheduled for — what the player is told ("this afternoon"). */
  phase: TimeOfDay;
  /** The clock-hour that phase begins at (the due threshold). */
  targetHour: number;
}

/**
 * The next scheduled milestone (the current structural beat), its telegraphed phase, and its target hour —
 * or `null` when the game is not sitting on a milestone beat (pre-game, an inert/presentation beat, or the
 * `complete` terminal). A pure read of the live loop state.
 */
export function nextMilestone(live: LiveSeasonState | null | undefined): NextMilestone | null {
  const beat = live?.beat;
  if (!beat || !MILESTONE_BEATS.has(beat)) return null;
  // ORW-281: the veto DRAW is its own milestone. The structural beat stays `veto-competition` (the draw is its first stage, so the seeded stream is untouched), but the schedule reads it as `veto-draw`
  // (the morning of the veto day) until the field exists, and as the competition (afternoon) after.
  const m: StructuralMilestone = vetoDrawStage(live!) ? "veto-draw" : (beat as StructuralMilestone);
  const phase = DAY_SCHEDULE[m];
  let targetHour = phaseStartHour(phase);
  // ORW-652: a double-eviction night is one continuous night - every ceremony of its second cycle is due the moment the one before it ends (no afternoon to wait for, no draw-to-comp gap).
  if (longNightRunning(live!)) return { beat: m, phase: live!.timeOfDay ?? phase, targetHour: live!.nightDepth ?? targetHour };
  // ORW-565: the competition starts no sooner than the gap after the draw finished (a played game; the stamp is the draw's end on the absolute in-game clock).
  if (m === "veto-competition" && live!.playedGame === true && live!.vetoDrawnAtAbs !== undefined) {
    targetHour = Math.max(targetHour, live!.vetoDrawnAtAbs + VETO_DRAW_TO_COMP_GAP_HOURS - ((live!.dayNumber ?? 1) - 1) * 24);
  }
  return { beat: m, phase, targetHour };
}

/**
 * ORW-840: a staged competition already under way that has crossed the 8am wake (the day rolled since it began AND the clock has reached 8am, so a player up early after a bed can still doze back; a played game, the only kind stamped). The schedule STARTS an event, it never splits one
 * (ORW-837): the clock reads morning again, but the competition stays due until it is crowned. Before, the rest of it was held until the afternoon and the board read "not due" mid-competition.
 */
function competitionAcrossWake(live: LiveSeasonState, m: NextMilestone): boolean {
  return live.competition?.comp === m.beat && live.compStartDay !== undefined && (live.dayNumber ?? 1) > live.compStartDay && (live.nightDepth ?? WAKE_HOUR) >= WAKE_HOUR;
}

/**
 * Has the in-game clock reached the scheduled milestone's time (⇒ the ceremony should fire + gather now)?
 * The signal the FE's time-aware forced-advance nudge consults. `false` when there is no milestone or the
 * clock hasn't started. A pure read — never mutates state, never draws rng.
 */
export function milestoneDue(live: LiveSeasonState | null | undefined): boolean {
  const m = nextMilestone(live);
  if (!m || live?.timeOfDay === undefined) return false;
  if (competitionAcrossWake(live, m)) return true;
  const hour = live.nightDepth ?? WAKE_HOUR;
  // ORW-116 (a): the first HOH is the afternoon of the NEXT day after the premiere evening and the social night - never that same night (the clock reads past the afternoon hour at night).
  // ORW-258 (Ryne: every event gets its own day): while the NIGHT between this event and the previous one has not passed, the event is NOT due - it belongs to the next day, whatever the hour reads tonight. Unless the night has run out: then the advance IS the day-break.
  if (nightGatePendingForDue(live) && hour < DAY_END_HOUR - 0.01) return false;
  // Float-safe: the clock accrues in 0.2h steps (0.2 * 20 = 3.999999999999986...), so a scene that reaches EXACTLY the scheduled hour (the 8am wake + a 4h scene
  // cap = the 12:00 afternoon start) landed at 11.999999999999986 and was never "due" - a stall once the front-end stopped firing events ahead of the schedule.
  return hour + 1e-6 >= m.targetHour;
}

/**
 * 0119 (in-game-time pivot, Phase 3) — which duration CATEGORY a resolved beat belongs to. Comps run
 * long, ceremonies are quick, evictions are in between; the finale is a long endgame event. Beats with no
 * distinct duration (staged presentation drops, twists, the terminal) are absent ⇒ the caller keeps the
 * flat per-beat default.
 */
const DURATION_CATEGORY: Partial<Record<Beat, "competition" | "ceremony" | "eviction">> = {
  "hoh-competition": "competition",
  "final-hoh-part": "competition", // 0128: each part of the three-part Final HOH costs a competition's time
  "veto-competition": "competition",
  "veto-draw": "ceremony", // ORW-281: the chip draw is a mini ceremony - ceremony hours, not the flat default
  "nominations": "ceremony",
  "veto-ceremony": "ceremony",
  "eviction": "eviction",
  "final-eviction": "eviction",
  "finale": "eviction",
};

/**
 * 0119 — the in-game HOURS a resolved beat COSTS the day: a quick nomination/veto ceremony ~1h, a
 * competition ~3h, an eviction/finale ~2h (from the shared `EVENT_DURATION` library, via `eventSpanHours`).
 * `null` for a beat with no distinct felt duration ⇒ the caller keeps the flat per-beat default. Pure; no
 * rng. The caller applies this ONLY when the per-conversation clock is live, so golden replay (that clock
 * off) keeps the flat default and stays byte-identical — the different-events-cost-different-time layer is
 * dormant exactly where the seeded/recorded streams must not move.
 */
export function beatFeltHours(beat: Beat | undefined): number | null {
  if (!beat) return null;
  const cat = DURATION_CATEGORY[beat];
  return cat ? eventSpanHours(cat) : null;
}

/**
 * A7 - whole MINUTES of in-game time until the next scheduled milestone is due (0 once due), or `null` when there is no milestone / the clock has not started.
 * Feeds the FE's optional "production announces it in a few minutes" warning. A pure read - never mutates, never draws rng.
 */
export function minutesUntilDue(live: LiveSeasonState | null | undefined): number | null {
  const h = hoursUntilDue(live);
  return h === null ? null : Math.max(0, Math.ceil(h * 60 - 1e-6));
}

/**
 * The EXACT in-game hours until the next scheduled milestone is due (0 once due), or `null` when there is no milestone / the clock has not started. The same night-gate rule as
 * `minutesUntilDue` (which rounds this UP to whole minutes); the hang-out clamp reads this so it never steps past the event by up to a minute. Pure read, no rng.
 */
export function hoursUntilDue(live: LiveSeasonState | null | undefined): number | null {
  const m = nextMilestone(live);
  if (!m || live?.timeOfDay === undefined) return null;
  if (competitionAcrossWake(live, m)) return 0;
  const hour = live.nightDepth ?? WAKE_HOUR;
  // ORW-258: behind a pending night gate the event is due the next day at its hour: the rest of tonight plus the morning-to-hour span.
  if (nightGatePendingForDue(live) && hour < DAY_END_HOUR - 0.01) return Math.max(0, (DAY_END_HOUR - hour) + (m.targetHour - WAKE_HOUR));
  return Math.max(0, m.targetHour - hour);
}


/**
 * ORW-363 (Ryne, playtest 11-15: "Those tools should be a guide to player on what to expect. Next."): is the next milestone on a LATER day than now - behind the night that
 * has not passed yet? The HUD says "tomorrow afternoon" then, and "this afternoon" otherwise. The same rule `minutesUntilDue` / `milestoneDue` use. `false` with no milestone or
 * no clock. A pure read - never mutates, never draws rng.
 */
export function dueTomorrow(live: LiveSeasonState | null | undefined): boolean {
  const m = nextMilestone(live);
  if (!m || live?.timeOfDay === undefined) return false;
  const hour = live.nightDepth ?? WAKE_HOUR;
  return nightGatePendingForDue(live) && hour < DAY_END_HOUR - 0.01;
}

/**
 * ORW-258: a pending night gate defers an event's due-ness ONLY for a game a person is playing (`playedGame`) - plus the premiere's own week-1 HOH rule, which predates it. A headless driver (calibration sims,
 * UAT) never announces a message, so for it "due" stays exactly what it was: the seeded season is byte-identical.
 */
function nightGatePendingForDue(live: LiveSeasonState): boolean {
  if (!nightBreakPending(live)) return false;
  return live.playedGame === true || (live.beat === "hoh-competition" && live.week === 1);
}

/**
 * ORW-258 (Ryne, 2026-11-11: "every event gets its own day"): the event that belongs to TODAY while the next one waits behind its night. The header must name it (the HOH day reads
 * HOH, not Nominations). `null` when the next milestone is itself today's event (its night has passed). A fixed map of the weekly order; pure, no rng.
 */
const EVENT_BEFORE: Partial<Record<StructuralMilestone, StructuralMilestone>> = {
  nominations: "hoh-competition",
  "veto-draw": "nominations",
  "veto-competition": "veto-draw",
  "veto-ceremony": "veto-competition",
  eviction: "veto-ceremony",
  "hoh-competition": "eviction",
};
export function todaysEvent(live: LiveSeasonState | null | undefined): StructuralMilestone | null {
  const m = nextMilestone(live);
  if (!m || live?.timeOfDay === undefined || !nightBreakPending(live!)) return null;
  if (drawMissedMorning(live!)) return null; // ORW-565: the draw missed its morning: today holds no event of its own, the draw is simply tomorrow morning
  const hour = live!.nightDepth ?? WAKE_HOUR;
  if (hour >= DAY_END_HOUR - 0.01) return null;
  if (m.beat === "hoh-competition" && live!.week === 1) return null; // the premiere evening: no event of its own
  return EVENT_BEFORE[m.beat] ?? null;
}
