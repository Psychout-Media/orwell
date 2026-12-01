import { describe, it, expect } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER } from "../../src/domain/ids";

/** ORW-408: getGameState carries this week's house meeting the player heard (names and the answer only) as a standing fact for the front end's pre-display check. A pure read. Roles only. */
function season() {
  const s = new GameSessionRegistry().sandboxFor(`meet408-${Math.random()}`).session as GameSessionAdapter;
  s.setNpcBeliefsEnabled(true);
  s.createCharacter({ playerName: "The Player", seed: 7 });
  (s as unknown as { live: { playedGame?: boolean } }).live.playedGame = true;
  const [x, y] = s.livingIds().filter((id) => id !== PLAYER);
  return { s, x: x!, y: y! };
}

describe("getGameState.houseMeetingHeard (ORW-408)", () => {
  it("is absent until the player hears a meeting, then names the accused and the engine's fixed answer on every read", () => {
    const { s, x, y } = season();
    expect(s.getGameState().houseMeetingHeard).toBeUndefined();
    expect(s.holdHouseMeeting({ caller: y, accused: x, claim: { kind: "lying-about", subject: x } })).toBeDefined();
    const a = s.getGameState().houseMeetingHeard!;
    const b = s.getGameState().houseMeetingHeard!;
    expect(a).toEqual(b);
    expect(a.accused).toBe(s.getGameState().house.find((h) => h.id === x)!.name);
    expect(["deny", "admit", "redirect"]).toContain(a.answer);
    expect(a.caller).toBe(s.getGameState().house.find((h) => h.id === y)!.name);
  });

  it("never marks the meeting shown: the narrator's one-turn HOUSE MEETING line still arrives after any number of getGameState reads", () => {
    const { s, x, y } = season();
    s.noteMessage({ messageId: "m1" });
    s.holdHouseMeeting({ caller: y, accused: x, claim: { kind: "lying-about", subject: x } });
    for (let i = 0; i < 3; i++) s.getGameState();
    expect(s.getMomentPrompt({}).systemPrompt).toMatch(/HOUSE MEETING/);
  });

  it("carries only the names-only keys (no truth, intent, ids or outcomes)", () => {
    const { s, x, y } = season();
    s.holdHouseMeeting({ caller: y, accused: x, claim: { kind: "lying-about", subject: x } });
    const m = s.getGameState().houseMeetingHeard!;
    expect(Object.keys(m).every((k) => ["caller", "accused", "claim", "answer", "awaitingAnswer", "redirectTo"].includes(k))).toBe(true);
    expect(JSON.stringify(m)).not.toMatch(/isTrue|intent|"id"|outcome|belief|trust/i);
  });

  it("a meeting from an earlier week is not a standing fact", () => {
    const { s, x, y } = season();
    s.holdHouseMeeting({ caller: y, accused: x, claim: { kind: "lying-about", subject: x } });
    const live = (s as unknown as { live: { week: number } }).live;
    live.week += 1;
    expect(s.getGameState().houseMeetingHeard).toBeUndefined();
  });
});
