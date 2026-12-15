import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { answerPending } from "../../features/support/answerPending";
import { firstSeedWhereSync } from "../support/firstSeedWhere";
import { watchVoteTalk, overclaims } from "./voteTalkPlay";
import type { Stop } from "./playedSeason";

/**
 * ORW-46 ("the numbers don't add up"; linked ORW-1566): after an eviction the voters tell each other how they voted, and when a listener believes "I voted to keep them"
 * claims the PUBLIC count rules out (or outnumbers), they work out that some lied and hold a `lied-to-me` belief about the claimants. tests/unit/askAroundVote46.test.ts sets the vote
 * record by hand; a whole played season takes far too long. This is the STAGED real path: the season is driven through the session API only (a message a turn, every pending
 * answered, advance when due, turn in at night: the loop tests/realpath/evictionVoicedOnce928 uses, no scripted talker), so the eviction, its ballots and the vote talk are the
 * engine's own, and a few seconds reach the first evictions. Nothing is written by hand; the watcher only READS. There is no player lever for the vote talk (it runs inside the
 * eviction-result beat), so "asking around" is the engine's own step at the eviction. Roles only.
 */
const MAX_EVICTIONS = 8;
const HINT = 3;

/** Plays `seed` through the real loop; returns the first eviction whose vote talk the count caught, as read the moment it landed. */
function playToCatch(seed: number, user: string): { seed: number; listener: string; caught: string[]; keepVotes: number; sess: Stop["sess"] } | undefined {
  const sess = new GameSessionRegistry().sandboxFor(user).session as any; // eslint-disable-line @typescript-eslint/no-explicit-any
  sess.createCharacter({ playerName: "The Player", seed });
  let found: { listener: string; caught: string[]; keepVotes: number } | undefined;
  const watch = watchVoteTalk((st, talk) => {
    // Measured (40 seeds, up to 14 evictions each, 213 evictions with keep votes): no listener ever believed more keep claims than the count has keep votes, because no houseguest reaches the friend liking (VOTE_TALK.askAroundLiking, 0.7; the highest seen was 0.56) in this loop. So the catch that fires here is the public count ruling a keep claim OUT (keepVotes 0, voteCountRulesOut), which runs in the same evictionCountPublic step; the keep-count (overclaimedKeeps) catch has no staged real-play case, see the PR.
    const hit = talk.tally.keepVotes === 0 ? overclaims(st, talk).find((o) => o.caught.length > 0) : undefined; // only the zero-keep catch is in scope (the keep-count catch has no staged case)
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

describe("the public-count catch through a staged real season (ORW-46)", () => {
  it("a listener told a keep the public count allows no room for holds a lied-to-me belief about each caught claimant", () => {
    GameSessionAdapter.setTimeOfDayEnabled(true);
    // ORW-880: the seed is scanned (hint first), never re-pinned; the scan is bounded (ORW-967: at most 5 seasons), each season is a few seconds, so a failing run is bounded too.
    const { at } = firstSeedWhereSync((seed, user) => playToCatch(seed, user), { from: 1, to: 12, hint: HINT, sandbox: (seed) => `orw46-staged-${seed}`, what: "an eviction whose vote talk the public count catches (ORW-46)" });
    const lied = ((at.sess.live?.beliefs?.[at.listener] ?? []) as Array<{ kind: string; subject: string }>).filter((b) => b.kind === "lied-to-me").map((b) => b.subject);
    expect(at.keepVotes, "the catch under test is the count ruling a keep claim out (no keep votes)").toBe(0);
    for (const claimant of at.caught) expect(lied, "the listener holds lied-to-me about each caught claimant").toContain(claimant);
  }, 120_000);
});
