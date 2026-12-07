/**
 * ORW-1524: in a played game the premiere's arrivals and the call to the circle come on the game clock, so a bare `advanceGame` answers `held`. A test about what happens AFTER a release uses this:
 * production's minute has come, then the advance. (The timing itself is covered by tests/realpath/premiereProductionOrder1524.test.ts.)
 */
import type { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";

export function productionMinuteHasCome(s: GameSessionAdapter): void {
  const pe = (s as unknown as { live?: { premiereEntrance?: { stage: string; nextAt?: number } } }).live?.premiereEntrance;
  const hour = s.inGameAbsHour();
  if (pe?.stage === "entrances" && hour !== undefined) pe.nextAt = Math.round(hour * 60);
}

export function advancePremiere(s: GameSessionAdapter): ReturnType<GameSessionAdapter["advanceGame"]> {
  productionMinuteHasCome(s);
  return s.advanceGame();
}
