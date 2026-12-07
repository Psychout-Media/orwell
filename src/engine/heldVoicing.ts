/**
 * ORW-1519 (Ryne 2026-12-06: "the goal is realism... it just depends on the house guest and how urgent it is... I want diversity"): a houseguest whose approach, or whose promised answer to the player's call, is held up
 * chooses how that shows: say nothing and turn up later, give a hint the player could notice, or tell the player outright. The choice comes from THEIR personality, how close they are to the player and how urgent it is,
 * as a weighted roll the caller seeds on a side stream (every option stays possible for everyone; the sheet only shifts the odds). Pure: no rng of its own, no state. The engine picks the MANNER only; the words are the
 * narrator's, never a line or a phrase list, and nothing here reaches the player but the manner.
 */
import { REASONS } from "./agendaConstants";
import { heldSheetOf } from "./heldApproach";
import { clamp01 } from "../domain/num";

export type HeldVoicing = "silent" | "hint" | "outright";
export const HELD_VOICINGS: readonly HeldVoicing[] = ["silent", "hint", "outright"];

export interface HeldVoicingSheet {
  /** How openly they say what they want (0..1). */
  candor: number;
  persistence: number;
  pride: number;
  patience: number;
  /** How close they feel to the player (0..1). */
  closeness: number;
  /** How badly this cannot wait (0..1). */
  urgency: number;
}

export function heldVoicingSheet(f: { archetype?: string | undefined; strategyStyle?: string | undefined; closeness: number; urgency: number }): HeldVoicingSheet {
  const { persistence, pride, patience } = heldSheetOf(f.archetype, f.closeness);
  const candor = clamp01((REASONS.candorByArchetype[f.archetype ?? ""] ?? 0.5) + (REASONS.candorByStyle[f.strategyStyle ?? ""] ?? 0));
  return { candor, persistence, pride, patience, closeness: clamp01(f.closeness), urgency: clamp01(f.urgency) };
}

/** What cannot wait: a call answered, a plain want, an open question, a request for a private word; being on the block adds to any of them. */
export function heldUrgency(f: { called: boolean; asked: boolean; privateWord: boolean; onTheBlock: boolean }): number {
  const base = f.privateWord ? 0.7 : f.asked ? 0.5 : f.called ? 0.3 : 0.35;
  return clamp01(base + (f.onTheBlock ? 0.3 : 0));
}

/** Relative odds of each manner for this sheet (never zero). */
export function heldVoicingWeights(s: HeldVoicingSheet): Record<HeldVoicing, number> {
  const w = (x: number): number => Math.max(0.15, x) ** 2;
  return {
    silent: w(0.3 + 0.6 * s.patience + 0.5 * s.pride + 0.4 * (1 - s.closeness) - 0.8 * s.urgency),
    hint: w(0.35 + 0.7 * (1 - s.candor) + 0.3 * s.patience + 0.2 * s.persistence + 0.2 * s.urgency),
    outright: w(0.9 * s.candor + 0.4 * s.persistence + 0.5 * s.closeness + 0.8 * s.urgency - 0.5 * s.pride - 0.2),
  };
}

/** The manner for this sheet under a roll in [0, 1). */
export function chooseHeldVoicing(s: HeldVoicingSheet, roll: number): HeldVoicing {
  const w = heldVoicingWeights(s);
  let left = clamp01(roll) * (w.silent + w.hint + w.outright);
  for (const k of HELD_VOICINGS) { if (left < w[k]) return k; left -= w[k]; }
  return "outright";
}

/**
 * The manner the house allows right now. A hint has to be SEEN; telling the player needs them in sight or next door, and never into the player's private talk. Someone asleep, out of the house, or a player who cannot
 * be reached leaves only silence.
 */
export function allowedHeldVoicing(want: HeldVoicing, at: { awake: boolean; here: boolean; playerReachable: boolean; visible: boolean; adjacent: boolean; privateTalk: boolean }): HeldVoicing {
  if (want === "silent" || !at.awake || !at.here || !at.playerReachable) return "silent";
  if (want === "outright" && !at.privateTalk && (at.visible || at.adjacent)) return "outright";
  return at.visible ? "hint" : "silent";
}
