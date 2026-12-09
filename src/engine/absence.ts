/** ORW-47: the people with a stake in the player notice when the player is not around. Pure, no rng. Hidden: only the later visit shows it. */
export const ABSENCE = {
  /** Warmth toward the player that is a stake on its own (a live deal or a showmance is one whatever the warmth). */
  closeAffinity: 0.6,
  /** Waking hours apart, the holder out in the common rooms, before it bothers them: by who they are. */
  hours: { clingy: 4, usual: 6, easy: 9 },
  /** The most hours one look can add (a long gap is mostly sleep). */
  maxStep: 3,
  /** The small cooling when it is still on them at night. */
  overnightAffinity: -0.02,
} as const;

const CLINGY: ReadonlySet<string> = new Set(["loyalist", "peacemaker", "social-butterfly", "flirt", "underdog"]);
const EASY: ReadonlySet<string> = new Set(["floater", "analyst", "mastermind", "comp-beast"]);

export function scarceBar(archetype: string | undefined): number {
  return archetype !== undefined && CLINGY.has(archetype) ? ABSENCE.hours.clingy : archetype !== undefined && EASY.has(archetype) ? ABSENCE.hours.easy : ABSENCE.hours.usual;
}

/** Does this room give its occupant a real chance to see the player about? Their own bed does not, nor the Diary Room. */
export function commonRoom(room: string | undefined): boolean {
  return room !== undefined && !room.startsWith("bedroom") && room !== "diary-room";
}
