import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { sessionCoreSupersetViolation } from "../../src/engine/sessionSnapshot";
import { PLAYER } from "../../src/domain/ids";

/**
 * ORW-1325 follow-up (the settle fault): in a world-first turn a waiting approach that is DROPPED (here: the player is not reachable) used to `delete live.approachAsked[id]`, a question the
 * save check forbids ever un-asking (ORW-709: "a asked question is never un-asked"). The settle's commit then refused the whole turn with "degradation" (`sessionCore.approachAsked`).
 * Roles only.
 */
describe("a dropped world-first approach never un-asks its question", () => {
  // FAILS today (the bug): `it.fails` keeps the suite green until the fix lands; then flip it to `it`. The fix is one line at GameSessionAdapter.ts L1650 (close the question, `answered = true`, instead of `delete`), which also needs worldFirstRepair.test.ts L363 to expect a closed question instead of none.
  it.fails("the save after the drop is a superset of the save before it", () => {
    const s = new GameSessionRegistry().sandboxFor("drop-1325").session as any;
    s.createCharacter({ playerName: "P", seed: 3 });
    s.live.playedGame = true;
    const npc = s.livingIds().find((x: string) => x !== PLAYER);
    const from = s.presence.get(npc);
    s.live.approachAsked = { [npc]: { q: "q", week: s.live.week, n: 1, shownAt: 0 } };
    s.presence.set(PLAYER, "diary-room"); // the player cannot be reached: the move is dropped
    s.worldFirstTurn = "m1";
    s.deferredRoomMoves = [{ id: npc, to: "kitchen", from, queuedAt: "x", cause: { category: "scheme", source: "approach" } }];
    const before = JSON.parse(JSON.stringify(s.snapshot()));
    s.flushDeferredRoomMoves();
    expect(s.deferredRoomMoves.length).toBe(0);
    const after = JSON.parse(JSON.stringify(s.snapshot()));
    expect(sessionCoreSupersetViolation(after, before)).toBeNull();
    expect(s.live.approachAsked[npc]).toBeDefined();
  });
});
