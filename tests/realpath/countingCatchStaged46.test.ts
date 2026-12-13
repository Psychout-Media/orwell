import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { answerPending } from "../../features/support/answerPending";
import { watchVoteTalk, overclaims } from "./voteTalkPlay";
import type { Stop } from "./playedSeason";

/**
 * ORW-46 ("the numbers don't add up"; linked ORW-1566): after an eviction the voters tell each other how they voted, and when a listener believes more "I voted to keep them"
 * claims than the PUBLIC count has keep votes, they work out that some lied and hold a `lied-to-me` belief about the claimants. tests/unit/askAroundVote46.test.ts sets the vote
 * record by hand; a whole played season takes far too long. This is the STAGED real path: the season is driven through the session API only (a message a turn, every pending
 * answered, advance when due, turn in at night: the loop tests/realpath/evictionVoicedOnce928 uses, no scripted talker), so the eviction, its ballots and the vote talk are the
 * engine's own, and a few seconds reach the first evictions. Nothing is written by hand; the watcher only READS. There is no player lever for the vote talk (it runs inside the
 * eviction-result beat), so "asking around" is the engine's own step at the eviction. Roles only.
 */
const MAX_EVICTIONS = 8;

/** Plays `seed` through the real loop; returns the first eviction whose vote talk the count caught, as read the moment it landed. */
function playToCatch(seed: number): { seed: number; listener: string; caught: string[]; keepVotes: number; sess: Stop["sess"] } | undefined {
  const sess = new GameSessionRegistry().sandboxFor(`orw46-staged-${seed}`).session as any; // eslint-disable-line @typescript-eslint/no-explicit-any
  sess.createCharacter({ playerName: "The Player", seed });
  let found: { listener: string; caught: string[]; keepVotes: number } | undefined;
  const watch = watchVoteTalk((st, talk) => {
    const hit = overclaims(st, talk).find((o) => o.caught.length > 0);
    if (hit) found = { listener: hit.listener, caught: hit.caught, keepVotes: talk.tally.keepVotes };
    return !!hit;
  });
  let m = 0;
  for (let i = 0; i < 6000 && !found && (sess.live?.voteRecord ?? []).length < MAX_EVICTIONS; i++) {
    sess.noteMessage({ messageId: `m${m++}` });
    const live = sess.snapshot().live, g = sess.getGameState();
    if (g.pending && g.pending.kind !== "ceremony-step") { const r = answerPending(g.pending); if (r) sess.submitDecision(r); }
    else if (sess.milestoneDue() || g.pending) { const v = sess.advanceGame(); if (v.held && ["night", "late-night"].includes(live.timeOfDay)) sess.turnIn(); }
    else if (["night", "late-night"].includes(live.timeOfDay)) sess.turnIn();
    watch({ sess, msg: m } as unknown as Stop);
  }
  return found ? { seed, ...found, sess } : undefined;
}

describe("the counting catch through a staged real season (ORW-46)", () => {
  it("a listener told more keeps than the public count allows holds a lied-to-me belief about each caught claimant", () => {
    GameSessionAdapter.setTimeOfDayEnabled(true);
    const tried: number[] = [];
    let at: ReturnType<typeof playToCatch>;
    for (const seed of [3, 1, 2, 4, 5, 6, 7, 8]) { // the hint first (ORW-880), then ascending; a fixed order, so the same code picks the same seed
      tried.push(seed);
      at = playToCatch(seed);
      if (at) break;
    }
    expect(at, `an eviction's vote talk was caught by the count in a staged real season (seeds tried ${tried.join(" ")})`).toBeDefined();
    const lied = ((at!.sess.live?.beliefs?.[at!.listener] ?? []) as Array<{ kind: string; subject: string }>).filter((b) => b.kind === "lied-to-me").map((b) => b.subject);
    for (const claimant of at!.caught) expect(lied, "the listener holds lied-to-me about each caught claimant").toContain(claimant);
  }, 120_000);
});
