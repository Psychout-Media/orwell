import { describe, it, expect } from "vitest";
import { playedGame } from "../support/playedGame";
import { dueTomorrow } from "../../src/engine/daySchedule";

/** ORW-1584: "I wait for production to call it" after the day's events were done ran the afternoon to late night. REAL PATH: a played season, the lever on the player's channel. Roles only. */
function playToDoneForTheDay(seed: number): ReturnType<typeof playedGame> | null {
  const g = playedGame({ seed, user: `w1584-${seed}` });
  let msg = 0, playing = false;
  for (let i = 0; i < 1500; i++) {
    if (playing) g.s.noteMessage({ messageId: `m-${msg++}` });
    const v = g.s.advanceGame();
    if (!playing && v.started && v.status?.phase !== "premiere") { playing = true; continue; }
    if (v.finished) return null;
    if (v.pending) { const req = g.answer(v.pending); if (req) g.s.submitDecision(req); continue; }
    const live = (g.s as any).live; // eslint-disable-line @typescript-eslint/no-explicit-any
    if (playing && dueTomorrow(live) && ["morning", "afternoon", "evening"].includes(live.timeOfDay)) return g;
    if (v.held) {
      if (v.held.reason === "schedule") { const h = g.s.hangOut(); if (!h.ok) g.s.turnIn(); } else g.s.turnIn();
    }
  }
  return null;
}

describe("a wait for a call that only comes tomorrow does not run the day away (played)", () => {
  it("stays a short hang-out", () => {
    let checked = 0, longest = 0;
    for (const seed of [1, 2, 3]) {
      const g = playToDoneForTheDay(seed);
      if (!g) continue;
      // a houseguest with their own want still comes over and ends a wait; wait again until the day is out, and no single wait may swallow it
      for (let k = 0; k < 20; k++) {
        const live = (g.s as any).live; // eslint-disable-line @typescript-eslint/no-explicit-any
        if (!dueTomorrow(live) || live.timeOfDay === "night" || live.timeOfDay === "late-night") break;
        const r = g.s.hangOut({ untilEvent: true } as never);
        if (!r.ok) break;
        checked++;
        longest = Math.max(longest, r.minutes);
      }
    }
    expect(checked, "waits made on a day with nothing more scheduled").toBeGreaterThan(0);
    expect(longest, "the longest single wait, in minutes").toBeLessThanOrEqual(240); // an ordinary hang-out is about three hours; the old wait ran 550 minutes to bedtime
  });
});
