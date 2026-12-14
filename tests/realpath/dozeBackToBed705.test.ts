import { describe, it, expect } from "vitest";
import { WAKE_HOUR } from "../../src/engine/timeOfDay";
import { firstStop, wfScan } from "./playedSeason";

/**
 * ORW-1634 (ORW-705 PT-10, ORWELL_DOZE_BACK_TO_BED), in a PLAYED season. The player turns in on an early night through the scripted player's own bed (`turnIn`), wakes at their own hour before
 * the house, and calls `turnIn` again: the engine accepts it and lands the clock on the house's wake-up call (`WAKE_HOUR`), never later. Nothing is hand-set: the early wake is the scripted
 * player's own play. With the switch off (`ORWELL_DOZE_BACK_TO_BED=0`) the second `turnIn` is refused as not bedtime and the clock stays at the early hour. Roles only.
 */
const quiet = (s: { sess: any }): boolean => !s.sess.getGameState().pending && !s.sess.live?.ceremony;
describe("the player dozes back to bed after waking early (played)", () => {
  it("a second turnIn at the early hour is accepted and lands the clock on the house wake-up call", async () => {
    // precondition (flag-independent): the player is up at their own early hour, before the house, with nothing open
    const at = await firstStop((s) => { const l = s.sess.live; return quiet(s) && l.wakeHour !== undefined && l.timeOfDay === "morning" && l.playerRetired !== true && l.nightDepth >= 0 && l.nightDepth < WAKE_HOUR - 0.5; }, wfScan(1, "the player awake at an early hour before the house"));
    expect(at.sess.live.nightDepth).toBeLessThan(WAKE_HOUR);
    const r = await at.call("turnIn", {});
    expect(r?.held, "the lever is accepted, not held as 'not bedtime'").toBeUndefined();
    expect(at.sess.live.nightDepth).toBe(WAKE_HOUR);
    expect(at.sess.live.napWake?.doze).toBe(true);
  }, 300_000);
});
