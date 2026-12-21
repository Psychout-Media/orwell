/**
 * ORW-1780 (Ryne 2026-12-08, top-10 idea 6; the ORW-901 scope): a fresh grudge or betrayal turns a welcome cold. A houseguest who holds a grievance against someone takes that
 * person's warm scenes (a chat, a flirt, an alliance talk) less to heart while the grievance is fresh: the scene still happens and still counts, it just moves their feelings less.
 * It reads the ONE grievance the engine already keeps (ORW-607: the grudge book's wrong on its own fading curve plus the bond record's friction resentment), so there is no second
 * record of the hurt, and it fades exactly as that grievance fades. The holder's nature sets how far the door closes: a grudge-keeper shuts it, a typical holder only cools.
 * It is a gradient, never a switch (the 11-20 showmance ruling), and it has a floor: reserved is not a wall.
 *
 * It scales only the warmth a scene adds, never the repair the scene does (so a cooled welcome cannot hold its own grievance up), and only for the two people in the scene,
 * never someone who watched. Pure, no rng, no I/O, no Vault. A holder with no grievance (or only a faded trace, under `minGrievance`) gets exactly 1, so a pair with nothing between them folds byte-identically. Parity: the same rule for every holder
 * toward every other, the player included as the other; the player is never a holder (the engine never decides how the player feels).
 */
export const COLD_WELCOME = {
  /** The share of a warming scene a full grievance (1) takes away from a grudge-keeper. */
  keeperReserve: 0.7,
  /** The share a full grievance takes away from a typical holder: they cool, but less and (with the book's shorter half-life) for less long. */
  typicalReserve: 0.4,
  /** Never less than this share of the scene lands: someone reserved still hears you. */
  floor: 0.3,
  /** A grievance below this is none: the book fades a wrong toward zero but never to it, and a weeks-old trace is not a fresh hurt. */
  minGrievance: 0.02,
  /**
   * The carriage the narrator voices (0088 `currentRead`): the grievance at which the holder's read of the other has gone all the way cold. A typical holder at 0.35 (a caught lie, a
   * broken deal: about 0.35-0.5 when fresh), a grudge-keeper sooner. Below it the read cools in proportion, so a fresh grudge crosses into "guarded" or "wary" from any warmth and an
   * argument cools it by about a band (a gradient, so a fresh one held by a grudge-keeper, or a read near a band edge, can drop two or more); it lifts as the grievance fades.
   */
  readCutTypical: 0.35,
  readCutKeeper: 0.2,
} as const;

/** The share (floor..1) of a warming scene that lands for a holder who carries `grievance` (0..1) toward the other. Exactly 1 with no grievance. */
export function coldWelcome(grievance: number, keeper: boolean): number {
  const g = Math.min(1, Math.max(0, Number.isFinite(grievance) ? grievance : 0));
  if (g < COLD_WELCOME.minGrievance) return 1;
  return Math.max(COLD_WELCOME.floor, 1 - (keeper ? COLD_WELCOME.keeperReserve : COLD_WELCOME.typicalReserve) * g);
}

/** The share (0..1) of the holder's warmth that shows in how they carry themselves toward the other right now (the 0088 read the narrator voices). Exactly 1 with no grievance. */
export function coldWelcomeRead(grievance: number, keeper: boolean): number {
  const g = Math.min(1, Math.max(0, Number.isFinite(grievance) ? grievance : 0));
  if (g < COLD_WELCOME.minGrievance) return 1;
  return Math.max(0, 1 - g / (keeper ? COLD_WELCOME.readCutKeeper : COLD_WELCOME.readCutTypical));
}
