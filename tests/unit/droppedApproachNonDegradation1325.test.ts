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
  // ORW-1488 (the fix is one line at GameSessionAdapter.ts L1650 (keep the question, `withdrawn = true`, instead of `delete`), which also needs worldFirstRepair.test.ts L363 to expect a closed question instead of none.
  it("the save after the drop is a superset of the save before it", () => {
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
    s.flushDeferredRoomMoves(); // ORW-1518: an approach whose rule can pass is HELD (its question withdrawn at once), and dropped only when the bound runs out
    expect(s.deferredRoomMoves.length).toBe(1);
    expect(s.live.approachAsked[npc].withdrawn).toBe(true);
    expect(sessionCoreSupersetViolation(JSON.parse(JSON.stringify(s.snapshot())), before)).toBeNull();
    for (let i = 0; i < 3; i++) s.flushDeferredRoomMoves();
    expect(s.deferredRoomMoves.length).toBe(0);
    const after = JSON.parse(JSON.stringify(s.snapshot()));
    expect(sessionCoreSupersetViolation(after, before)).toBeNull();
    expect(s.live.approachAsked[npc]).toBeDefined();
    expect(s.live.approachAsked[npc].withdrawn).toBe(true); // closed as never put, and never marked answered (the goodbye record would say the player answered it)
    expect(s.live.approachAsked[npc].answered).toBeUndefined();
  });
});
