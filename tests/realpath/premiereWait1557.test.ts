import { describe, it, expect, afterEach } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PREMIERE_ARRIVAL_EVERY_MINUTES } from "../../src/engine/premiereEntrances";

/**
 * ORW-1557 (dev rehearsal 2026-12-08): a wait during the premiere ran to the next scheduled event (tomorrow), skipping thirteen entrances. A premiere wait ends at the next arrival
 * (Ryne, ORW-1089: a fast-forward ends "as soon as a new person enters"), and the champagne circle is never skipped. Roles only.
 */
afterEach(() => GameSessionAdapter.setTimeOfDayEnabled(null));
type Sess = Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any

function start(seed: number): Sess {
  GameSessionAdapter.setTimeOfDayEnabled(true);
  const s = new GameSessionRegistry().sandboxFor(`wait1557-${seed}`).session as Sess;
  s.createCharacter({ playerName: "The Player", seed });
  s.noteMessage({ messageId: "walk-in" });
  return s;
}
const minute = (s: Sess): number => Math.round(s.inGameAbsHour() * 60);
const pe = (s: Sess) => s.live.premiereEntrance;

describe("ORW-1557: waiting during the premiere", () => {
  for (const req of [{ untilEvent: true }, { bareNext: true }, { maxMinutes: 180 }, { untilBandEnd: true }, {}]) {
    it(`${JSON.stringify(req)} brings in at most the next arrival, never the whole premiere`, () => {
      const s = start(7);
      for (let i = 0; i < 4 && pe(s).arrived < pe(s).order.length; i++) {
        const arrived = pe(s).arrived;
        const at = minute(s);
        const r = s.hangOut(req);
        expect(r.ok).toBe(true);
        expect(minute(s) - at).toBeLessThanOrEqual(PREMIERE_ARRIVAL_EVERY_MINUTES);
        expect(pe(s).arrived - arrived).toBeLessThanOrEqual(1);
        if (i > 0) {
          expect(pe(s).arrived - arrived, "the wait ends with somebody walking in").toBe(1);
          const who = pe(s).order[pe(s).arrived - 1];
          const here = (s.presence as Map<string, string>).get(who) === (s.presence as Map<string, string>).get("player");
          expect(r.detail?.kind === "someone-entered", "said to walk in only when they are in the player's room").toBe(here);
        }
        expect(pe(s).stage).toBe("entrances");
      }
    });
  }

  it("waits one after another bring everyone in, one each, and then the circle is not skipped", () => {
    const s = start(7);
    for (let i = 0; i < 60 && pe(s).stage === "entrances"; i++) s.hangOut({ untilEvent: true });
    expect(pe(s).stage).toBe("toast");
    const at = minute(s);
    const r = s.hangOut({ untilEvent: true });
    expect(r.ok).toBe(false);
    expect(minute(s)).toBe(at);
    expect(pe(s).stage).toBe("toast");
  });
});
