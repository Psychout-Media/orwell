import { describe, it, expect } from "vitest";
import { playedGame } from "../support/playedGame";

/**
 * ORW-1320 (the crash predates it): the narrator's world block for a player who is out of the house. The front end's world-first sequence (announce the message world-first, settle the world, ask for the
 * moment's prompt with the snapshot the settle returned) used to throw "Cannot read properties of undefined (reading 'replace')" on the player's own goodbye stage (no room to name). Played, nothing set by hand:
 * the season is played to the goodbye stage of the player's own eviction, then each moment kind the front end may send is asked for. Roles only.
 */
/* eslint-disable @typescript-eslint/no-explicit-any */
/** ORW-702: the turn cap per season (was 600): the goal-hour ceiling moved the trajectories, and the first seed to reach the goodbye now needs about 1000 turns. */
const MAX_TURNS = 1600;
const SCAN_TO = 12; // the seasons are scanned in order until the player is evicted (`playedGame` plays the player passively)
/** Plays seasons until one is left, after a turn, at the goodbye stage of the player's own eviction; then the player sends a message there, announced world-first as the front end does. Returns the session and that message. */
function toGoodbye(): { s: any; messageId: string; seed: number } | null {
  for (let seed = 1; seed <= SCAN_TO; seed++) {
    const g = playedGame({ seed, user: `evicted-world-block-1320-${seed}` });
    const s = g.s as any;
    for (let i = 0; i < MAX_TURNS; i++) {
      if (g.turn().finished) break;
      const gs = s.getGameState();
      if (gs.player?.status === "evicted" && gs.eviction?.stage === "goodbye") {
        const messageId = `goodbye-${seed}`;
        s.noteMessage({ messageId, worldFirst: true });
        return { s, messageId, seed };
      }
    }
  }
  return null;
}

describe("the world-first prompt for an evicted player at the goodbye stage", () => {
  it("does not throw and returns a prompt, for the moment the engine names and for a social moment", () => {
    const at = toGoodbye();
    expect(at, `a season reached the player's own goodbye stage (seeds 1..${SCAN_TO})`).not.toBeNull();
    const { s, messageId } = at!;
    const gs = s.getGameState();
    expect(gs.player.status).toBe("evicted");
    expect(s.whereabouts(), "an evicted player has no room").toBeNull();
    const settled = s.settleWorld({ messageId, worldFirst: true });
    expect(settled.snapshotId, "the world settled for the message").toBeTruthy();
    for (const moment of [gs.moment, "evicted", "social"] as string[]) {
      const mp = s.getMomentPrompt({ moment, worldFirst: true, snapshotId: settled.snapshotId });
      expect(typeof mp.systemPrompt, `${moment}: a prompt came back`).toBe("string");
      expect(mp.systemPrompt.length).toBeGreaterThan(100);
    }
  }, 600_000);
});
