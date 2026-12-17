import { describe, it, expect } from "vitest";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { FileSaveStore } from "../../src/adapters/engine/FileSaveStore";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER } from "../../src/domain/ids";

/**
 * ORW-854 (played): the Diary Room moment, reached by PLAYING the season the way the front end drives it (createCharacter, the premiere
 * entrances, the premiere night to midnight, the player's turn-in, the morning after, then a message and an advance per tick up to the
 * noon Head of Household beat), never by setting `phase` / `live` by hand (diaryRoomMomentLive854.test.ts hand-sets them). Roles only.
 */
type Any = Record<string, any>;
const DR = "MOMENT — Diary Room.";

function playedToDayTwoMorning(seed = 7): { s: Any; say: () => void } {
  const reg = new GameSessionRegistry(new FileSaveStore(mkdtempSync(join(tmpdir(), "orwell-854p-"))));
  const s = (reg.sandboxFor("u") as unknown as Any).session as Any;
  s.createCharacter({ playerName: "The Player", seed });
  let n = 0;
  const say = (): void => { s.noteMessage({ messageId: `p854-${++n}` }); };
  say();
  for (let i = 0; i < 80; i++) { const e = s.premiereIntros()?.entrance; if (!e || e.stage === "done") break; s.advanceGame(); }
  for (let i = 0; i < 400; i++) { say(); if (/^12:\d\dam/.test(s.getGameState().clockLabel ?? "")) break; }
  for (let i = 0; i < 3; i++) s.advanceGame();
  s.turnIn();
  say();
  return { s, say };
}

describe("ORW-854 - the Diary Room moment in a played game", () => {
  it("on a single-lever beat the house gathers the player: a walk to the Diary Room does not take them, and the beat keeps its own moment (reached by play)", () => {
    const { s, say } = playedToDayTwoMorning();
    for (let i = 0; i < 400 && s.getGameState().phase !== "hoh-competition"; i++) { say(); s.advanceGame(); }
    const v = s.getGameState();
    expect(v.phase, "the played day reached the Head of Household beat").toBe("hoh-competition");
    expect(v.requiredLever).toBeTruthy();
    s.movePlayer("diary-room");
    expect(s.presence.get(PLAYER), "the gathered house holds the player at the beat").not.toBe("diary-room");
    const mp = s.getMomentPrompt({ moment: v.moment, brief: {} });
    expect(mp.moment).toBe("hoh-competition");
    expect(mp.systemPrompt).not.toContain(DR);
  });

  it("out of the Diary Room the played day's own moment stands", () => {
    const { s } = playedToDayTwoMorning();
    expect(s.presence.get(PLAYER)).not.toBe("diary-room");
    const v = s.getGameState();
    const mp = s.getMomentPrompt({ moment: v.moment, brief: {} });
    expect(mp.moment).toBe(v.moment);
    expect(mp.systemPrompt).not.toContain(DR);
  });

  it("on the morning after the premiere night the player can walk into the Diary Room (so the next case is about the moment, not the walk)", () => {
    const { s } = playedToDayTwoMorning();
    s.movePlayer("diary-room");
    expect(s.presence.get(PLAYER)).toBe("diary-room");
  });

  // FINDING (ORW-854 gap, not fixed here: the card forbids a behaviour change): the engine fix selects the Diary Room moment only when the
  // game's moment is "social" or "default" with no lever waiting. A played season never shows either: its moment follows the phase
  // ("premiere" until the first Head of Household, then a closed-set beat with a lever at every step), so on the morning after the premiere
  // night - no lever waiting, the player in the Diary Room - the producer moment is NOT selected and the house moment's board is what the
  // model reads. `it.fails` pins the intended behaviour: it passes (as "expected to fail") today and turns red the day the selection
  // covers a played moment, which is the cue to flip it to a plain `it`.
  it.fails("the player in the Diary Room on the morning after the premiere night, no lever waiting, gets the Diary Room moment", () => {
    const { s } = playedToDayTwoMorning();
    const v = s.getGameState();
    expect(v.requiredLever).toBeFalsy();
    s.movePlayer("diary-room");
    expect(s.presence.get(PLAYER)).toBe("diary-room");
    const mp = s.getMomentPrompt({ moment: v.moment, brief: {} });
    expect(mp.moment).toBe("diary-room");
    expect(mp.systemPrompt).toContain(DR);
  });
});
