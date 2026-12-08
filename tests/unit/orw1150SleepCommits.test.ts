import { describe, it, expect, afterEach } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { GameSessionRegistry } from "../../src/composition/registry";
import { resolvePending } from "../../features/support/answerPending";

/** ORW-1150 (prod 2026-11-28, as a shape): the player asked for bed late on the first night with no bed claimed; the clock never moved. A turn-in commits: a bed is theirs and the clock is at morning. Roles only. */
afterEach(() => GameSessionAdapter.setTimeOfDayEnabled(false));
type Live = { timeOfDay?: string; nightDepth?: number; playedGame?: boolean; dayNumber?: number; beds?: { owner: Record<string, string | undefined> } };
const liveOf = (s: GameSessionAdapter) => (s as unknown as { live: Live }).live;

describe("a late-night turn-in is committed (ORW-1150)", () => {
  it("gives a player with no bed one, and moves the clock to the next morning", () => {
    GameSessionAdapter.setTimeOfDayEnabled(true);
    const s = new GameSessionRegistry().sandboxFor("sleep-commits-1150").session as GameSessionAdapter;
    s.createCharacter({ playerName: "P", seed: 7 });
    s.setPerConversationClockEnabled(true);
    liveOf(s).playedGame = true;
    for (let i = 0; i < 80 && liveOf(s).nightDepth === undefined; i++) { const v = s.advanceGame(); if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req)); }
    s.advanceGame();
    for (let i = 0; i < 600 && liveOf(s).timeOfDay !== "late-night"; i++) s.advanceClockPerConversation();
    (s as unknown as { ensureBeds(): unknown }).ensureBeds();
    delete liveOf(s).beds!.owner["player"]; // the reported state: no bed recorded for the player
    const day = liveOf(s).dayNumber ?? 1;
    const view = s.turnIn();
    expect(view.held, "the turn-in is not held").toBeUndefined();
    expect(liveOf(s).beds!.owner["player"], "a bed is the player's").toBeTruthy();
    expect(liveOf(s).timeOfDay).toBe("morning");
    expect(liveOf(s).dayNumber).toBe(day + 1);
  });
});
