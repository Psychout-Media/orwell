import { describe, it, expect } from "vitest";
import { PLAYER } from "../../src/domain/ids";
import type { BeliefClaim } from "../../src/engine/beliefStore";
import { type Stop, firstStop, wfScan, withinEarshot } from "./playedSeason";

/**
 * ORW-686 (the victim recorded from the real event), in a PLAYED season (ORW-813: before, the deal was made and broken through private seams, the house was seated in the kitchen
 * by hand and the season marked played). Seed 3, the scripted talking player: the player makes deals as they talk, and at the first eviction they vote against the houseguest
 * they hold a deal with (their own choice through the `decide` hook), which breaks it through the real binding-action reconcile. Then, in a room with that houseguest and two
 * others, a houseguest tells the room what they believe about the player (the narrator's `recordInteraction` with `heardAboutMe`). A rumor names WHO WAS BETRAYED only when the
 * betrayal is on the public record; a secret-ballot break, and a rumor with no betrayal behind it, name no victim. The public-break case was not reached in play (the todo). Roles only.
 */
// ORW-1159: the conversation tether moved the played trajectories again: seed 4 reaches the secret-ballot precondition first now.
const HINT = 3; // ORW-880: a seed tried early; each test scans from here (wfScan). ORW-999: the bed rush now resolves on player messages, which moved the played trajectories: seed 8 reaches the precondition first, then 5 and 3.
type Deal = { status: string; brokenBy?: string; parties: string[] };
const dealsOf = (s: Stop): Deal[] => s.sess.deals.forParty(PLAYER) as Deal[];
/** Who is in the room with the player, and awake, for a scene recorded now: the engine's own witness roster (the room as it was when the player last spoke). */
const room = (s: Stop): string[] => {
  const occ = (s.sess.sendTimeOccupancy() ?? s.sess.presence) as Map<string, string>; const here = occ.get(PLAYER); const awake = s.sess.awakeNow() as Set<string> | null;
  const hear = withinEarshot(s); // ORW-1167: a listener in the far zone of the yard is no witness
  return [...occ].filter(([id, r]) => r === here && id !== PLAYER && hear.has(id) && (!awake || awake.has(id))).map(([id]) => id); // awake: a scene's named listeners must be up to hear it
};
const quiet = (s: Stop): boolean => !s.sess.getGameState().pending && !s.sess.live?.ceremony;
/** The player's vote: against a nominee they hold an open deal with (their choice), else the script's own. */
const rumorsOf = (s: Stop, holder: string): BeliefClaim[] => ((s.sess.live.beliefs?.[holder] ?? []) as BeliefClaim[]).filter((c) => c.kind === "heard-rumor" && c.nature === "betrayal" && c.origin === "told");
async function tellTheRoom(s: Stop, v: string): Promise<{ o: string; t: string }> {
  const [t, o] = room(s).filter((id) => id !== v);
  await s.call("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, t!, v, o!], content: "one houseguest tells the others what they believe about the player", kind: "gossip", heardAboutMe: { nature: "betrayal", from: t } });
  return { o: o!, t: t! };
}

describe("a betrayal rumor records its victim from the real betrayal event (played)", () => {
  // ORW-686 / ORW-1401: the secret-ballot case (a deal the player broke at the secret ballot names no victim; the told rumor still costs a bystander a bounded distrust) is rebuilt on a constructed state: tests/unit/orw686SecretBallotConstructed.test.ts.

  // ORW-813: not reached in play. A victim is named only for a PUBLIC break (a nomination or a replacement by the player as HOH; a ballot break stays sealed). In 18 played seasons
  // (seeds 1-18, the scripted talking player nominating any houseguest it holds a safety deal with) the player was never HOH before week 8 or their eviction, so no public break happened.
  it.todo("real path: a deal the player broke in public names the betrayed on a later betrayal rumor; the betrayed folds 'targets me', a bystander a bounded distrust; it survives a save - not reached: the player never held HOH in 18 played seasons (ORW-686)");

  it("a rumor with no recorded betrayal behind it stays victim-less", async () => {
    const at = await firstStop((s) => quiet(s) && s.sess.getGameState().phase !== "premiere" && dealsOf(s).every((d) => d.status !== "broken") && room(s).length >= 3, wfScan(HINT));
    const [v] = room(at);
    const { o } = await tellTheRoom(at, v!);
    for (const h of [v!, o]) for (const c of rumorsOf(at, h)) expect(c.object).toBeUndefined();
    expect(rumorsOf(at, v!).length + rumorsOf(at, o).length, "non-vacuous: the rumor landed").toBeGreaterThan(0);
  }, 120_000);
});
