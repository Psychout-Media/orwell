/**
 * ORW-1474: the player-facing line for a houseguest's pitch to the player to join an alliance. It is an OFFER the player has not taken: membership needs the player's own `joinAlliance`. The day recap shows
 * this line as written, so it must never read as if the player had been let in already ("lets X in on" did, in the dev practice season).
 */
export function allianceOfferLine(holderName: string, playerName: string, allianceName: string): string {
  return `${holderName} pitches ${playerName} on joining the alliance "${allianceName}"`;
}
