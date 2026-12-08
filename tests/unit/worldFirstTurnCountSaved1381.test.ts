import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";

/**
 * ORW-1381 (S4b): the player's turn count belongs to the saved world-first memory. It was written only when a partner pull, a tether or a diary-away set the partner memory, so a game that had opted in
 * but had none of those reloaded with the count at 0: a tether, a held tell or a summons made after the reload counted its turns from a different number than the same game uninterrupted
 * (a twin run of seed 1, opted in, restarted after message 8, differed from the uninterrupted run at message 16 in exactly this field). Roles only.
 */
const play = (user: string, n: number) => {
  const s = new GameSessionRegistry().sandboxFor(user).session as any;
  s.createCharacter({ playerName: "The Player", seed: 1 });
  for (let i = 0; i < n; i++) { s.noteMessage({ messageId: `m${i}`, worldFirst: true }); s.settleWorld({ messageId: `m${i}`, worldFirst: true }); }
  return s;
};

describe("the player's turn count survives a save of an opted-in game", () => {
  it("is written and restored even with no partner pull, tether or diary-away", () => {
    const s = play("wf1381-a", 5);
    expect(s.convoTether.size).toBe(0);
    const save = JSON.parse(JSON.stringify(s.snapshot()));
    expect(save.worldFirst?.partner?.turnNo).toBe(s.playerTurnNo);
    expect(s.playerTurnNo).toBeGreaterThan(0);
    const t = new GameSessionRegistry().sandboxFor("wf1381-b").session as any;
    t.restore(save);
    expect(t.playerTurnNo).toBe(s.playerTurnNo);
    t.noteMessage({ messageId: "next", worldFirst: true });
    s.noteMessage({ messageId: "next", worldFirst: true });
    expect(t.playerTurnNo).toBe(s.playerTurnNo);
  });
  it("a game that never opted in writes no world-first key at all", () => {
    const s = new GameSessionRegistry().sandboxFor("wf1381-c").session as any;
    s.createCharacter({ playerName: "The Player", seed: 1 });
    for (let i = 0; i < 5; i++) s.noteMessage({ messageId: `m${i}` });
    expect(JSON.parse(JSON.stringify(s.snapshot())).worldFirst).toBeUndefined();
  });
});
