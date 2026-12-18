import { describe, it, expect } from "vitest";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { FileSaveStore } from "../../src/adapters/engine/FileSaveStore";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER } from "../../src/domain/ids";

/**
 * ORW-854: the Diary Room answered a question it could not answer by reciting the board in a flat system voice. The producer
 * rule ("declines in character, from the facts it has") lives in the "diary-room" moment, but nothing ever selected that
 * moment: the moment followed the phase, so a player in the Diary Room got the house moment. Driven the live way: the front
 * end passes the view's own moment (and a brief request) to getMomentPrompt. Roles only.
 */
type Any = Record<string, any>;
const DR = "MOMENT — Diary Room.";
const SOCIAL = "MOMENT — Social play.";

function boot(seed = 7): { s: Any } {
  const reg = new GameSessionRegistry(new FileSaveStore(mkdtempSync(join(tmpdir(), "orwell-854-"))));
  const s = (reg.sandboxFor("u") as unknown as Any).session as Any;
  s.createCharacter({ playerName: "The Player", seed });
  s.noteMessage({ messageId: "m1" });
  s.phase = "social";
  Object.assign(s.live, { champagneCircle: "done", pending: undefined, ceremony: undefined, competition: undefined, dayNumber: 2, nightDepth: 15, playedGame: true });
  return { s };
}
const liveCall = (s: Any) => s.getMomentPrompt({ moment: s.getGameState().moment, brief: {} });

describe("ORW-854 - the player in the Diary Room gets the Diary Room moment", () => {
  it("in the Diary Room on an ordinary stretch of the day: the producer moment, not the house moment", () => {
    const { s } = boot();
    expect(s.getGameState().moment).toBe("social");
    s.movePlayer("diary-room");
    expect(s.presence.get(PLAYER)).toBe("diary-room");
    const mp = liveCall(s);
    expect(mp.moment).toBe("diary-room");
    expect(mp.systemPrompt).toContain(DR);
    expect(mp.systemPrompt).toMatch(/asked, it declines in character, from the facts it has/);
    expect(mp.systemPrompt).not.toContain(SOCIAL);
    expect(s.getGameState().moment, "the game's own moment (read by the front end's belts) is untouched").toBe("social");
  });

  it("out of the Diary Room the house moment stands", () => {
    const { s } = boot();
    const here = s.presence.get(PLAYER);
    expect(here).not.toBe("diary-room");
    const mp = liveCall(s);
    expect(mp.moment).toBe("social");
    expect(mp.systemPrompt).toContain(SOCIAL);
    expect(mp.systemPrompt).not.toContain(DR);
  });

  it("a caller that names another moment keeps it; a waiting lever holds until the player steps out of the Diary Room", () => {
    const { s } = boot();
    s.movePlayer("diary-room");
    expect(s.getMomentPrompt({ moment: "re-entry" }).moment).toBe("re-entry");
    s.phase = "nominations";
    const v = s.getGameState();
    expect(v.requiredLever).toBeTruthy();
    expect(liveCall(s).moment).toBe("diary-room");  // ORW-854: the lever waits; the Diary Room does not
    s.movePlayer("kitchen");
    expect(liveCall(s).moment).toBe(v.moment);
  });

  for (const phase of ["hoh-competition", "veto-competition", "veto-ceremony", "eviction"]) {
    it(`a ${phase} beat waits: the player in the Diary Room gets the Diary Room moment, and the beat's own moment once they step out`, () => {
      const { s } = boot();
      s.movePlayer("diary-room");
      s.phase = phase;
      const v = s.getGameState();
      expect(v.moment).toBe(phase);
      expect(v.requiredLever, "a single-lever beat is waiting").toBeTruthy();
      const mp = liveCall(s);
      expect(mp.moment).toBe("diary-room");
      expect(mp.systemPrompt).toContain(DR);
      s.movePlayer("kitchen");
      expect(liveCall(s).moment).toBe(phase);
    });
  }
});
