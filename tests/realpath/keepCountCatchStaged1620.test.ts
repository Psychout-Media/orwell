import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { answerPending } from "../../features/support/answerPending";
import { firstSeedWhereSync } from "../support/firstSeedWhere";
import { watchVoteTalk, overclaims } from "./voteTalkPlay";
import type { Stop } from "./playedSeason";

/**
 * ORW-1620 (ORW-46 reachability): after an eviction the evictee's closest friend still in the house asks each voter how they voted. When more voters tell them
 * "I voted to keep them" than the PUBLIC count has keep votes (keep votes above zero, so the count alone rules no single claim out), the friend works out that
 * some lied and suspects the ones they trust least (`overclaimedKeeps`, CATCH BY COUNTING). With the old friend bar no houseguest in played seasons ever liked an
 * evictee enough to ask, so this catch never fired in play. This is the STAGED real path: the season is driven through the session API only (a message a turn,
 * every pending answered, advance when due, turn in at night), so the eviction, its ballots, the likings and the vote talk are the engine's own; the watcher only
 * READS. Nothing is set by hand. Roles only.
 */
const MAX_EVICTIONS = 12;
const HINT = 9;

/** Plays `seed` through the real loop; returns the first eviction with keep votes whose vote talk a listener caught by counting. */
function playToCountCatch(seed: number, user: string): { seed: number; listener: string; caught: string[]; claimants: string[]; keepVotes: number; trustBefore: Map<string, number>; sess: Stop["sess"] } | undefined {
  const sess = new GameSessionRegistry().sandboxFor(user).session as any; // eslint-disable-line @typescript-eslint/no-explicit-any
  sess.createCharacter({ playerName: "The Player", seed });
  let found: { listener: string; caught: string[]; claimants: string[]; keepVotes: number; trustBefore: Map<string, number> } | undefined;
  let before = new Map<string, Map<string, number>>(); // every houseguest's trust in every other, as it stood before the message that brings the catch (a catch drops the trust of those caught)
  const watch = watchVoteTalk((st, talk) => {
    if (talk.tally.keepVotes <= 0) return false; // a count with no keep votes is the rules-out catch (voteCountRulesOut), not this one
    const hit = overclaims(st, talk).find((o) => o.caught.length > 0);
    if (hit) found = { listener: hit.listener, caught: hit.caught, claimants: hit.claimants, keepVotes: talk.tally.keepVotes, trustBefore: before.get(hit.listener) ?? new Map() };
    return !!hit;
  });
  let m = 0;
  for (let i = 0; i < 9000 && !found && (sess.live?.voteRecord ?? []).length < MAX_EVICTIONS; i++) {
    const ids = sess.livingIds() as string[];
    before = new Map(ids.map((a) => [a, new Map(ids.filter((b) => b !== a).map((b) => [b, sess.rel.edge(a, b).trust]))]));
    sess.noteMessage({ messageId: `m${m++}` });
    const live = sess.snapshot().live, g = sess.getGameState();
    if (g.pending && g.pending.kind !== "ceremony-step") { const r = answerPending(g.pending); if (r) sess.submitDecision(r); }
    else if (sess.milestoneDue() || g.pending) { const v = sess.advanceGame(); if (v.held && ["night", "late-night"].includes(live.timeOfDay)) sess.turnIn(); }
    else if (["night", "late-night"].includes(live.timeOfDay)) sess.turnIn();
    watch({ sess, msg: m } as unknown as Stop);
  }
  return found ? { seed, ...found, sess } : undefined;
}

describe("the keep-count catch through a staged real season (ORW-1620)", () => {
  it("a friend of the evictee told more keeps than the count has keep votes suspects the claimants they trust least", () => {
    GameSessionAdapter.setTimeOfDayEnabled(true);
    // ORW-880: the seed is scanned (hint first), never re-pinned; the scan is bounded (ORW-967: at most 5 seasons).
    const { at } = firstSeedWhereSync((seed, user) => playToCountCatch(seed, user), { from: 1, to: 12, hint: HINT, sandbox: (seed) => `orw1620-staged-${seed}`, what: "an eviction with keep votes whose vote talk is caught by counting (ORW-1620)" });
    expect(at.keepVotes, "the count has keep votes, so no single claim is ruled out by it").toBeGreaterThan(0);
    expect(at.claimants.length, "more voters claimed a keep than the count has").toBeGreaterThan(at.keepVotes);
    const lied = ((at.sess.live?.beliefs?.[at.listener] ?? []) as Array<{ kind: string; subject: string }>).filter((b) => b.kind === "lied-to-me").map((b) => b.subject);
    for (const claimant of at.caught) expect(lied, "the listener holds lied-to-me about each suspected claimant").toContain(claimant);
    // the ones suspected are the claimants the listener trusted LEAST before the catch (ties by id), as many as the claims exceed the count
    const expected = [...at.claimants].sort((a, b) => (at.trustBefore.get(a) ?? 0) - (at.trustBefore.get(b) ?? 0) || (a < b ? -1 : a > b ? 1 : 0)).slice(0, at.claimants.length - at.keepVotes);
    expect([...at.caught].sort(), "the suspects are the least trusted claimants").toEqual([...expected].sort());
  }, 300_000);
});
