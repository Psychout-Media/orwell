import { describe, it, expect } from "vitest";
import { PLAYER } from "../../src/domain/ids";
import { playUntil, wfScan, type Stop } from "../realpath/playedSeason";
import { firstSeedWhere, NotReached } from "../support/firstSeedWhere";

/**
 * ORW-1788: a player who has left the house and chose to WATCH the season types the one-call wait (hangOut untilEvent, ORW-837) and the clock must run to the next scheduled event, as it does for a player
 * in the house; before, the lever refused (`no-game`), so the front end's production hold on "not due yet" only ended at its 150-message cap. Played: the house votes the player out before the jury forms,
 * the player answers their two cards (exit interview, then WATCH), nothing is set by hand. Roles only.
 */
const watching = (s: Stop): boolean => { const l = s.sess.live as { spectator?: { mode: string }; pending?: unknown; evictionOrder: string[] }; return l.spectator?.mode === "watch" && !l.pending && l.evictionOrder.includes(PLAYER); };
const decide = (p: { kind: string; stances?: string[]; options?: Array<{ id: string }> }): Record<string, unknown> | undefined =>
  p.kind === "exit-interview" ? { kind: "exit-interview", vote: p.stances?.[0] ?? p.options?.[0]?.id, statement: "I gave it everything." }
  : p.kind === "spectator-choice" ? { kind: "spectator-choice", vote: "watch" } : undefined;

describe("ORW-1788 - a watching player's wait reaches the next event (played)", () => {
  it("hangOut untilEvent runs the clock to the scheduled event in one call", async () => {
    // the watched season's next event is not yet due once the engine has run the player-less beats (an `advanceGame`, as the front end makes it) and a few messages have passed: that is where the production hold waits
    const found = await firstSeedWhere(async (seed) => {
      const at = await playUntil(seed, (s) => watching(s) || !!s.sess.getGameState().finished, { user: `wf-${seed}`, maxMessages: 6000, decide: (p) => decide(p) });
      if (!watching(at)) throw new NotReached(`seed ${seed}: the player was not voted out before the jury forms`);
      await at.call("advanceGame", {});
      for (let i = 0; i < 4; i++) await at.call("noteMessage", { messageId: `left-${seed}-${i}` });
      const ds = at.sess.getGameState().daySchedule;
      if (!ds || ds.due !== false || at.sess.getGameState().pending) throw new NotReached(`seed ${seed}: the next event is already due`);
      return at;
    }, { ...wfScan([16, 1, 2, 3, 4, 5], "a season where the player is voted out before the jury forms, chooses to watch, and the next event is not yet due"), to: 40, wide: { maxSeasons: 40, budgetMs: 3_000_000, reason: "the house voting the player out before the jury forms is a minority of seasons (ORW-1007)" } });
    const at = found.at;
    const before = at.sess.getGameState().daySchedule as { due: boolean; minutesUntil: number };
    expect(before.minutesUntil, "the event is a real wait away").toBeGreaterThan(60);
    const r = await at.call("hangOut", { untilEvent: true });
    expect(r?.ok, `the wait ran: ${JSON.stringify(r)}`).toBe(true);
    expect(r.stopReason).toBe("event-due");
    expect(at.sess.getGameState().daySchedule?.due, "the clock reached the event in that one call").toBe(true);
  }, 3_600_000);
});
