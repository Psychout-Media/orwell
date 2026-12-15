import { describe, it, expect } from "vitest";
import { playSeason } from "../support/whatFired/player";
import { PLAYER } from "../../src/domain/ids";
import { firstSeedWhere } from "../support/firstSeedWhere";

/**
 * ORW-1566: ORW-959 (a leverage demand on the player sours only once it was VOICED; the player's own words to the holder after hearing it are an answer) reached through a
 * PLAYED season (the scripted talking player of the nightly report, no model, seeded) and the player-channel levers a front end calls. Nothing is written to the live state:
 * the player walks to the holder (`searchForHouseguest`, follow), the narrator's prompt is built (`getMomentPrompt`), the reply that names the holder is delivered
 * (`noteReplyDelivered`), and on a later message the player refuses in words (`recordInteraction`). Roles only.
 *
 * ORW-1645: the demand is the houseguests', so the seasons are scanned with no hint; a season where no blunt demand lands on the player (or the player never reaches its holder) is skipped.
 */
interface Play { id: string; holder: string; target: string; manner: string; status: string; voicedDay?: number }
const openOnPlayer = (sess: any): Play | undefined => (sess.live?.leveragePlays as Play[] | undefined)?.find((p) => p.target === PLAYER && p.holder !== PLAYER && p.manner === "blunt" && p.status === "open" && p.voicedDay === undefined);

/** ORW-1568: together means the same room AND the same earshot (ORW-1167: in a zoned room the corner counts), so a refusal is one the holder heard. */
const together = (sess: any, holder: string): boolean => sess.presence.get(holder) === sess.presence.get(PLAYER) && sess.currentZone(holder) === sess.currentZone(PLAYER);

describe("ORW-959 REAL PATH: a demand is voiced, then answered", () => {
  it("a demand the narrator was handed and the reply named is voiced; the player's refusal on a later message closes it as answered", async () => {
    const tried: string[] = [];
    const found = await firstSeedWhere(async (seed, sandbox) => {
      let stage: string = "look";
      let play: Play | undefined, voicedBefore = true, prompt = "";
      await playSeason({
        user: sandbox, seed, maxMessages: 400,
        watch: async ({ sess, call, msg }) => {
          if (stage === "look") {
            const p = openOnPlayer(sess);
            if (!p) return false;
            if (sess.gameStatus().phase === "premiere") return false; // ORW-1645: the player takes it up once the arrivals are over (the premiere's own prompt carries no per-houseguest knowledge block); the demand is open for days
            await call("searchForHouseguest", { name: p.holder, follow: true }); // the player goes to them, as a player would
            await call("noteMessage", { messageId: `orw1566-a${msg}` });
            if (!together(sess, p.holder)) return false; // not together: try again on a later message (the demand is open for days)
            const built = JSON.stringify(await call("getMomentPrompt", {}));
            if (!built.includes("leansOnYou (blunt)")) return false; // ORW-1646: the holder is asleep or out of earshot, so the narrator is not handed the demand: try again on a later message
            play = p;
            prompt = built;
            voicedBefore = p.voicedDay !== undefined;
            await call("noteReplyDelivered", { text: `${sess.nameOf(p.holder)} leans in and makes the demand.` });
            stage = "refuse";
            return false;
          }
          // a later message: the player's own words to the holder
          await call("noteMessage", { messageId: `orw1566-b${msg}` });
          if (!together(sess, play!.holder)) return false; // ORW-1568: a walking or drifting holder may be out of earshot (the same room, another corner); words they could not hear are no answer, so try on a later message
          await call("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, play!.holder], content: "No. I will not do that.", kind: "conflict" });
          stage = "end";
          return true;
        },
      });
      tried.push(`${seed}:${stage}`);
      return stage === "end" ? { seed, voicedBefore, prompt, play: play! } : undefined;
    }, { from: 1, to: 12, sandbox: (s) => `orw1566-lev-${s}`, what: "a blunt demand on the player, voiced and then answered", wide: { maxSeasons: 8, budgetMs: 1_200_000, reason: "a blunt demand on the player is the houseguests' own and comes in some seasons only (the old fixed sample was five seasons)" } });
    const done: { seed: number; voicedBefore: boolean; prompt: string; play: Play } | undefined = found.at;
    expect(done, `a demand on the player was voiced and answered in a played season (seeds tried ${tried.join(" ")})`).toBeDefined();
    expect(done!.voicedBefore, "before the reply it had not been heard").toBe(false);
    expect(done!.prompt).toContain("leansOnYou (blunt)");
    const p = done!.play;
    expect(p.voicedDay, "the delivered reply that named the holder voiced it").toBeDefined();
    expect(p.status, "the player's own refusal closes it, never silence").toBe("answered");
  }, 1_800_000);
});
