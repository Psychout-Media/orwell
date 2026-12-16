import { describe, it, expect } from "vitest";
import { markerRows, playSeason } from "../support/whatFired/player";

/**
 * ORW-1656: the what-fired report counts, per season, the overheard facts a houseguest holds with a `heardAbout` tag (`overheard-hunch`) and how many secret breaks that tag named the subject of
 * (`overheard-hunch-used`), so the tag can be seen working or dead. Counts only: no ids. Roles only.
 */
describe("ORW-1656: the heardAbout tag is counted", () => {
  it("the rows read the live counters, and are absent when nothing was counted", () => {
    expect(markerRows([], { heardHunches: { made: 4, used: 1 } })).toEqual({ "overheard-hunch": 4, "overheard-hunch-used": 1 });
    expect(markerRows([], {})).toEqual({});
  });

  it("REAL PATH: a played season holds overheard hunches, and the used count never passes the made count", async () => {
    let made = 0, used = 0;
    for (const seed of [3, 4, 5]) {
      const rec = await playSeason({ user: `wf-${seed}`, seed, maxMessages: 1500 });
      made += rec.eventTypes["overheard-hunch"] ?? 0;
      used += rec.eventTypes["overheard-hunch-used"] ?? 0;
      expect(rec.eventTypes["overheard-hunch-used"] ?? 0).toBeLessThanOrEqual(rec.eventTypes["overheard-hunch"] ?? 0);
    }
    expect(made, "a houseguest overheard a scene in at least one of three played seasons").toBeGreaterThanOrEqual(1);
  }, 900_000);
});
