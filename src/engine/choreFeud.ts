import type { Habit } from "./houseLifeConstants";

/** ORW-48: what a pair's chore quarrel is about, and when it boils over. Pure data and a keyed pick: no rng stream, no I/O, no Vault. */
export const CHORE_FEUD = {
  /** The quarrel that is heard through the house: the pair's third. Once per pair. */
  blowUpAt: 3,
  /** What someone who only heard it takes from it, as a share of a conflict between the two. */
  hearerShare: 0.25,
} as const;

/** The petty thing a habit rubs up against. */
const HABIT_SUBJECT: Readonly<Record<Habit, string>> = {
  "early-riser": "the racket first thing in the morning",
  "night-owl": "the noise and lights long after others turned in",
  "gym-rat": "sweaty towels left lying around",
  "house-cook": "who has been getting into the food",
  "neat-freak": "dishes left in the sink",
  napper: "being woken from a nap",
  devout: "interrupting a quiet moment",
  "camera-talker": "someone hogging the mirror",
  storyteller: "talking while others are trying to get things done",
  "card-shark": "the mess left on the table after cards",
  "sun-seeker": "wet things dripping through the house",
};
const ANYONE = ["whose turn it was to clean the bathroom", "the last of the coffee"] as const;

/** The subject of a pair's quarrel: drawn from the two people's own habits (`roll` is the caller's keyed draw in [0, 1)). */
export function choreSubject(habits: readonly Habit[], roll: number): string {
  const pool = [...new Set(habits.map((h) => HABIT_SUBJECT[h]).filter(Boolean))].sort();
  const from = pool.length ? pool : ANYONE;
  return from[Math.min(from.length - 1, Math.floor(roll * from.length))]!;
}
