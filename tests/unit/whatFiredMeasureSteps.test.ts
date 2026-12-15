import { describe, expect, it } from "vitest";
import { playSeason, type SeasonRecord } from "../support/whatFired/player";

/**
 * ORW-1633 slice 3: the measuring player's early steps, played. A short seeded season, played the way the nightly plays a seed (measuring, surviving, roaming), shows each step it takes AND the engine
 * footprint the flag behind it leaves. Nothing is set by hand. Roles only. The late steps (the doze, the late-night walk-in, the drifted confrontation, the liar's ask, the couch, the post-crown read)
 * need a whole season and are proved by the nightly itself, which now says for each ZERO flag whether its step came up.
 */
// The nightly plays the game as shipped; the unit lane pins the premiere entrances and the bedtime gate off per file (tests/support/premiereTestDefault.ts, which sets them again for the next file).
// This file plays the shipped game, so its season is the nightly's (with the unit lane's event salt).
delete process.env.ORWELL_PREMIERE_ENTRANCES;
delete process.env.ORWELL_BEDTIME_GATE;

/** Through the premiere, the Day-1 social time and into week 2 (the heard-about-me scene waits for week 2). */
const MESSAGES = 360;

describe("ORW-1633 slice 3: a short measuring season takes the early steps, and the engine acts on them", () => {
  let rec: SeasonRecord;
  const seen = { heardBy: 0, toldTargets: 0 };
  it("plays the short season", async () => {
    rec = await playSeason({
      seed: 3, maxMessages: MESSAGES, survive: true, probeLevers: true, roams: true, measureMore: true, narratorView: false,
      after: ({ sess }) => {
        const live = sess.live ?? {};
        seen.heardBy = ((live.assurances?.items ?? []) as Array<{ heardBy?: unknown[] }>).filter((a) => Array.isArray(a.heardBy) && a.heardBy.length > 0).length;
      },
      // read on the message the scene is recorded (a later belief may take its place by the end of the window)
      watch: ({ sess, engine }) => {
        if (seen.toldTargets === 0 && engine.events.queryAll().some((e: { content?: string }) => e.content === "they tell the room what they heard about me")) seen.toldTargets = (JSON.stringify(sess.live?.beliefs ?? {}).match(/\|targets-me\|[^"]*\|told:/g) ?? []).length || -1;
        return false;
      },
    });
    expect(rec.messages).toBe(MESSAGES);
  }, 150_000);

  it("CASTING_PRONOUN_ASK: the casting interview is given before the season", () => expect(rec.steps?.["casting-interview"]).toBe(1));
  it("BOOTH_RECEIPTS / NPC_MEMORY_SPEECH: the narrator's reads are made on talk turns", () => expect(rec.steps?.["narrator-read"] ?? 0).toBeGreaterThan(0));
  it("CATCH_MISDIRECTION: the house is asked where someone out of view is", () => expect(rec.steps?.["whereabouts-search"] ?? 0).toBeGreaterThan(0));
  it("MORNING_APPROACH: the Day-1 social time after the toast (it runs into the next morning, until the HOH competition) is played open-ended", () => expect(rec.steps?.["open-morning"] ?? 0).toBeGreaterThan(0));
  it("MEMORY_PROMISES: an assurance is said with a second houseguest listening, and the ledger records who heard it", () => {
    expect(rec.steps?.["assurance-heard"] ?? 0).toBeGreaterThan(0);
    expect(seen.heardBy).toBeGreaterThan(0);
  });
  it("HEARD_ABOUT_ME: once, a houseguest tells the room what they heard about the player, and a listener now holds it as told", () => {
    expect(rec.steps?.["heard-about-me"]).toBe(1);
    expect(seen.toldTargets).toBeGreaterThan(0);
  });
  it("TIE_BEHAVIOR: a pushing pre-show tie (family, rival or old friend) held by the sitting NPC HOH is counted, so the `+tie` seed can pick this season", () => {
    expect(rec.steps?.["tie-touch"] ?? 0).toBeGreaterThan(0);
    expect(rec.tieTouches).toBe(rec.steps?.["tie-touch"]);
  });
});
