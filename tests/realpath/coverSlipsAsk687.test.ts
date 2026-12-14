import { describe, it, expect } from "vitest";
import { PLAYER } from "../../src/domain/ids";
import { firstStop, wfScan, type Stop } from "./playedSeason";

/**
 * ORW-1634 (ORW-687, ORWELL_COVER_SLIPS), in a PLAYED season. A houseguest tells the player something (the narrator's view of that houseguest, `npcVoice`, decides the telling, as in play); the player then passes
 * the same story on to another houseguest in the room (`recordInteraction` with a `statement`, the player's own words). The listener may ask "who told you that?", decided by their trust in the player:
 * the narrator's view of the asker then carries `asksSource`, the claim in public names, never the teller. Nothing is hand-set. With the switch off (`ORWELL_COVER_SLIPS=0`) no question is ever recorded, so no
 * season reaches the stop. Roles only.
 */
type Claim = { id: string; speaker: string; listener: string; kind: string; subject: string; object?: string; origin?: string };
const triedBy = new WeakMap<object, Set<string>>(); // per played season
const passOn = async (s: Stop): Promise<boolean> => {
  const tried = triedBy.get(s.sess) ?? triedBy.set(s.sess, new Set<string>()).get(s.sess)!;
  const w = await s.call("whereabouts", {});
  const here = ((w?.present ?? []) as Array<{ id: string }>).map((p) => p.id).filter((id) => id !== PLAYER);
  for (const id of here) await s.call("npcVoice", { id }); // the narrator's view of each houseguest in the room: where a houseguest's telling is decided
  const told = ((s.sess.live.claims?.items ?? []) as Claim[]).filter((c) => c.listener === PLAYER && c.origin !== "player" && c.speaker !== PLAYER && c.subject !== PLAYER && (c.object === undefined || c.object !== PLAYER));
  for (const c of told) for (const l of here) {
    const key = `${c.id}|${l}`;
    if (tried.has(key) || l === c.speaker || l === c.subject || l === c.object) continue;
    tried.add(key);
    await s.call("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, l], content: "the player passes it on", kind: "gossip", statement: { to: l, about: c.subject, kind: c.kind, ...(c.object ? { object: c.object } : {}) } });
    if (((s.sess.live.sourceAsks ?? []) as unknown[]).length > 0) return true;
  }
  return false;
};
describe("a houseguest asks the player who told them (played)", () => {
  it("a claim the player was told and passes on can come back as the asker's question, with the teller never named", async () => {
    const at = await firstStop(passOn, wfScan(2, "a houseguest asks the player who told them"), { maxMessages: 450 });
    const ask = (at.sess.live.sourceAsks as Array<{ asker: string; source: string; claimId: string }>)[0]!;
    const v = await at.call("npcVoice", { id: ask.asker });
    expect(typeof v?.asksSource, "the narrator is handed the question").toBe("string");
    expect(JSON.stringify(v)).not.toContain(ask.source);
    expect(ask.source, "the engine's own record of who told the player").not.toBe(PLAYER);
  }, 600_000);
});
