/**
 * ORW-279 slice 1 (Showrunner memory, part 1 of 5: the weekly TENSION CURVE). A pure, deterministic, number-free line that tells the narrator where the week stands in
 * its shape: setup, building, peak or release. It reads ONLY what the player can already see in `GameStateView` (the day schedule's next event, the week, the public
 * ceremony state, whether the player is HOH or on the block, and how many houseguests are left). It reads no relationship, soul, thread or Vault state, has no rng, sets no
 * pacing target and carries no outcome: a word about the shape, never a directive (ADR 0005, the closed set untouched). Week 1 follows the same rule as every week.
 *
 * The stage follows the cadence: the HOH competition begins a week (setup; the first one after an eviction reads as release); nominations and the veto steps build it; the veto
 * ceremony, the eviction and the finale rounds are its peak. Stakes add one short clause and never change the stage.
 */
import type { GameStateView } from "../ports/GameSession";

export type WeekStage = "setup" | "building" | "peak" | "release";

/** The line is capped well under this many characters (a test pins it): the narrator's brief is being kept small (ORW-1328). */
export const WEEK_SHAPE_MAX_CHARS = 170;
/** At or under this many active houseguests the line says the end is close. */
export const WEEK_SHAPE_END_CLOSE_AT = 5;

const STAGE_LINE: Readonly<Record<WeekStage, string>> = {
  setup: "a new reign is starting",
  building: "the week is tightening",
  peak: "this is the week's turning point",
  release: "the last vote is behind the house and a new week opens",
};

const STAGE_OF: Readonly<Record<string, WeekStage>> = {
  "hoh-competition": "setup",
  "nominations": "building",
  "veto-draw": "building",
  "veto-competition": "building",
  "veto-ceremony": "peak",
  "eviction": "peak",
  "final-eviction": "peak",
  "finale": "peak",
};

export function weekStage(view: GameStateView): WeekStage | undefined {
  const next = view.daySchedule?.next;
  const stage = next ? STAGE_OF[next] : undefined;
  if (!stage) return undefined;
  return stage === "setup" && view.week > 1 && view.daySchedule?.due !== true ? "release" : stage;
}

/** The one line for the Show Brief ("8. THE WEEK'S SHAPE: ..."), or undefined when there is no game, no schedule or no week. */
export function weekShapeLine(view: GameStateView): string | undefined {
  if (!view.started || !view.player || !(view.week >= 1)) return undefined;
  const stage = weekStage(view);
  if (!stage) return undefined;
  const me = view.player.id;
  const next = view.daySchedule!.next;
  const afterNoms = next !== "hoh-competition" && next !== "nominations";
  const onBlock = afterNoms && (view.ceremony?.nominees ?? []).some((n) => n.id === me);
  const holdsPower = next !== "hoh-competition" && view.ceremony?.hoh?.id === me; // the new HOH is crowned once the next event is the nominations; before it the ceremony still names last week's
  const left = (view.house ?? []).filter((h) => h.status === "active").length + 1;
  const clauses = [
    onBlock ? "You are on the block." : holdsPower ? "You hold the power this week." : "",
    left > 1 && left <= WEEK_SHAPE_END_CLOSE_AT ? "The end is close." : "",
  ].filter(Boolean);
  const line = `8. THE WEEK'S SHAPE: ${stage}, ${STAGE_LINE[stage]}.${clauses.length ? " " + clauses.join(" ") : ""}`;
  return line.slice(0, WEEK_SHAPE_MAX_CHARS);
}
