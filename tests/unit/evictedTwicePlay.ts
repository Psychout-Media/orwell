import { GameSessionRegistry } from "../../src/composition/registry";
import { answerPending } from "../../features/support/answerPending";
import { PLAYER } from "../../src/domain/ids";

/**
 * ORW-1622: the played-season driver and read-only watcher for the evicted-twice check (see evictedTwiceAfterReturn1622.test.ts). Roles only.
 *
 * Lives in tests/unit, not tests/realpath (review of #4340): setting the sealed plan is staging, not play, and the real-path guard forbids it there.
 * STAGED: right after `createCharacter` the season's sealed twist plan is set (through the session's own snapshot/restore, as tests/unit/reactiveTwistsLive.test.ts
 * does) so the battle-back fires at the first juror and the double eviction is armed. Everything after is the engine's: a passive player sends a message while the
 * premiere runs, then answers every pending, advances, turns in at night and otherwise lets the day pass with a message. Who wins the battle-back, who is evicted and
 * when are all the season's own draws.
 */
export const FORCED_PLAN = { doubleEvictionAtActive: 8, doubleEvictionArmed: true, secretVetoStreak: 3, secretVetoArmed: false, battleBackAtJury: 1, battleBackArmed: true } as const;
export interface Return { id: string; step: number; twist: boolean; event: boolean; inHouse: boolean }
export interface Jury { jurorIds: string[]; seated: number; ballots?: number; finalJury?: string[] }
/** One seat per juror (the Coordinator's 2026-12 realism ruling): a returnee rejoins the jury, never adds a second seat. */
export interface Seen { reEvicted: string; first: number; second: number; returns: Return[]; unexplained: string[]; jury?: Jury }

export function playToSecondEviction(seed: number, user: string): Seen | undefined {
  const sb = new GameSessionRegistry().sandboxFor(user);
  const sess = sb.session as any; // eslint-disable-line @typescript-eslint/no-explicit-any
  sess.createCharacter({ playerName: "The Player", seed });
  const core = sess.snapshot();
  core.live.twistPlan = { ...FORCED_PLAN };
  sess.restore(core);
  const evictedAt = new Map<string, number[]>();
  const returns: Return[] = [];
  const unexplained: string[] = [];
  let order: string[] = [], fired = 0, evCount = 0, msgs = 0, finished = false;
  let found: Seen | undefined;
  let jury: Jury | undefined;
  for (let m = 0; m < 40000 && !finished; m++) {
    const g = sess.getGameState();
    if (g.phase === "premiere" || !sess.live?.evictionOrder) sess.noteMessage({ messageId: `m${msgs++}` });
    const r = g.pending && g.pending.kind !== "ceremony-step" ? answerPending(g.pending) : undefined;
    if (r) finished = !!sess.submitDecision(r)?.finished;
    else {
      const v = sess.advanceGame();
      finished = !!v.finished;
      if (v.held) { if (["night", "late-night"].includes(sess.live?.timeOfDay)) sess.turnIn(); else sess.noteMessage({ messageId: `m${msgs++}` }); }
    }

    const live = sess.live;
    if (!live) continue;
    const nowOrder: string[] = [...(live.evictionOrder ?? [])];
    const twists = (live.firedTwists ?? []) as Array<{ kind: string }>;
    const newBattleBack = twists.slice(fired).some((t) => t.kind === "battle-back");
    fired = twists.length;
    const events = sb.engine.events.queryAll() as Array<{ type?: string; hidden?: boolean; witnessSet?: readonly string[]; content?: string }>;
    const fresh = events.slice(evCount);
    evCount = events.length;
    // a houseguest who left the eviction order this message came back into the game
    for (const id of order.filter((h) => !nowOrder.includes(h))) {
      returns.push({ id, step: m, twist: newBattleBack, inHouse: (live.active ?? []).includes(id),
        event: fresh.some((e) => !e.hidden && (e.witnessSet ?? []).includes(id) && /re-enters/i.test(e.content ?? "")) });
    }
    // every eviction, read from the eviction order (review of #4340): the Final HOH's eviction at the Final 3 adds no vote record, so the vote record alone misses it
    found ??= watchEvictions(evictedAt, order, nowOrder, returns, unexplained, m);
    order = nowOrder;
    // after the second eviction keep playing to the finale, reading the jury seats and the ballots as the season fixes them
    if (found) {
      const ids: string[] = [...(live.jurorIds ?? [])];
      const fin = live.finale as { jury?: string[]; votes?: Record<string, string> } | undefined;
      jury = { jurorIds: ids, seated: ids.length, ballots: fin?.votes ? Object.keys(fin.votes).length : jury?.ballots, finalJury: fin?.jury ?? jury?.finalJury };
      if (!jury.finalJury && !finished) { found.jury = jury; continue; }
    }
    if (unexplained.length) return { reEvicted: "", first: -1, second: m, returns, unexplained };
    if (found) found.jury = jury;
  }
  return found;
}


/**
 * Read the evictions this step from the eviction order (any id that joined it since the last step, whatever evicted them: a vote, the Final HOH's choice, a double eviction)
 * and check each second eviction against the returns. Returns the first explained second eviction, if this step has one.
 */
export function watchEvictions(evictedAt: Map<string, number[]>, before: readonly string[], now: readonly string[], returns: readonly Return[], unexplained: string[], m: number): Seen | undefined {
  let found: Seen | undefined;
  // by occurrence count, not membership: an id appended a second time while still in the order (an eviction with no return between) is a new entry too
  const seenBefore = new Map<string, number>();
  for (const h of before) seenBefore.set(h, (seenBefore.get(h) ?? 0) + 1);
  const added = now.filter((h) => { const left = seenBefore.get(h) ?? 0; if (left > 0) { seenBefore.set(h, left - 1); return false; } return true; });
  for (const id of added) {
    const prior = evictedAt.get(id) ?? [];
    if (prior.length) {
      const back = returns.find((r) => r.id === id && r.step >= prior[prior.length - 1]! && r.step <= m);
      if (!back) unexplained.push(`${id === PLAYER ? "the player" : "a houseguest"} evicted again at step ${m} with no return since step ${prior[prior.length - 1]}`);
      else found ??= { reEvicted: id, first: prior[prior.length - 1]!, second: m, returns: [...returns], unexplained };
    }
    evictedAt.set(id, [...prior, m]);
  }
  return found;
}
