import { describe, it, expect } from "vitest";
import { playedGame } from "../support/playedGame";

/**
 * ORW-1450: a player's one wait ("wait until the veto ceremony") crossed early morning to afternoon, and the ceremony then came about a day after the veto comp. REAL PATH: a played season,
 * the wait through the player's channel (`hangOut({ untilEvent })`, what the front end sends for that sentence). Pins what the engine does today: the wait runs to the NEXT scheduled event
 * (never past it, whichever event the player named), is billed in the engine's own minutes (which the reply is told), and the ceremony is held behind the night after the comp (pinned elsewhere)
 * (ORW-258, "every event gets its own day").
 */
type G = ReturnType<typeof playedGame>;
function playToMilestone(seed: number, next: string): G | null {
  const g = playedGame({ seed, user: `wuv-${seed}` });
  let msg = 0, playing = false;
  for (let i = 0; i < 3000; i++) {
    if (playing) g.s.noteMessage({ messageId: `m-${msg++}` });
    const v = g.s.advanceGame();
    if (!playing && v.started && v.status?.phase !== "premiere") { g.s.noteMessage({ messageId: `m-${msg++}` }); playing = true; }
    if (v.finished) return null;
    if (v.pending) { const req = g.answer(v.pending); if (req) g.s.submitDecision(req); continue; }
    if (v.held) {
      if (v.held.reason === "schedule" && v.held.next === next && (v.held.minutesUntil ?? 0) > 60) return g;
      if (v.held.reason === "schedule") { const h = g.s.hangOut(); if (!h.ok) g.s.turnIn(); } else g.s.turnIn();
    }
  }
  return null;
}

describe("a wait that names a later event stops at the next one (played)", () => {
  it("ORW-1450: untilEvent ends ON the next scheduled event, within the 10 h cap (the night-gate hold of the ceremony is pinned by nightGateNeutral)", () => {
    let checked = 0;
    // ORW-1319: the per-day approach reserve changes the played path, so a wait may now be ended by an approach on a given seed; the pin is that SOME seed in the range reaches the event-due stop, and none runs past the cap
    for (const seed of [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]) {
      const g = playToMilestone(seed, "veto-competition") ?? playToMilestone(seed, "veto-draw");
      if (!g) continue;
      const r = g.s.hangOut({ untilEvent: true } as never);
      expect(r.ok).toBe(true);
      console.log("ORW-1450 seed", seed, "stop", r.stopReason, "minutes", r.minutes, "beats", r.beats);
      expect(r.minutes).toBeLessThanOrEqual(600 + 30);
      if (r.stopReason === "event-due") checked++;
      if (checked >= 1) break;
    }
    expect(checked).toBeGreaterThanOrEqual(1);
  }, 150_000);
});
