import { resolvePending } from "../../features/support/answerPending";
import { endHeldNightSync } from "./heldNight";
import type { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";

/**
 * Play a created season to its crown through the session API only (advance, answer every pending, end a held night), up to `cap` advances. One driver for the unit test and the
 * BDD steps that play a season to its finale (review of #4335: the two copies had drifted, one skipping held nights). Returns whether the season finished.
 */
export function playToCrown(s: GameSessionAdapter, cap = 9000): boolean {
  for (let i = 0; i < cap; i++) {
    const v = s.advanceGame();
    if (v.held) endHeldNightSync(s);
    if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req));
    if (v.finished) return true;
  }
  return false;
}
