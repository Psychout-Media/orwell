/**
 * ORW-323 - "did the live loop move?" for the orchestrator's off-screen tick decision (pure; no I/O).
 *
 * The orchestrator gives a commit that moved the live loop (a beat: an advance, a resolved decision) an un-debounced, always-ticking off-screen society tick, and a commit that did not
 * (a social / chat commit) a tick debounced to one per SOCIETY_TICK_HOURS of in-game time. To tell them apart it compares the live-loop state before and after the commit. Once the front
 * end announces player messages (`noteMessage`), the announcement itself moves chat-side bookkeeping on nearly EVERY message: the clock (`nightDepth`, `timeOfDay`) and the A8 desire clock
 * (`desireApproachedAt`, the standing `interruption`: a houseguest steps in, the cooldown starts, it clears). None of that is the loop progressing, so it is stripped from the comparison.
 * `nightTurns` (ORW-393) is the per-message night-lingering counter the clock bumps on every night message. Leaving the desire-clock keys in made ~35 of ~36 chat commits a game day read as beat commits (the BDD Auditor's ORW-306 baseline: ~109 scenes a game day in chat play against ~17 advance-only).
 */
export const CHAT_SIDE_LIVE_KEYS = ["nightDepth", "timeOfDay", "interruption", "approachHeld", "desireApproachedAt", "approachAsked", "approachStreak", "approachDay", "goalApproaches", "pitched", "nightTurns", "napHoursToday", "napWake", "lifeHour", "routines", "routineSightings", "npcRoutineSightings", "playerHaunts", "talkHold", "talkAsk", "compSilentOut", "compSilentSeen"] as const; // ORW-927: compSilentOut/compSilentSeen are the told-once bookkeeping of the exits a comp-round press resolved (written per message, never the loop progressing) // ORW-393: nightTurns counts every night message (the player lingering), so it is chat-side too // ORW-443: approachHeld is the per-turn cap-withheld narration flag the chat tick writes (not a game decision) // ORW-709: approachAsked is the asked-question bookkeeping of the same approaches (chat-side like desireApproachedAt) // ORW-727b: talkHold (the houseguest who agreed to a private word waits in the room, lapsing with the clock) and talkAsk (a houseguest's own ask for one) are chat-side bookkeeping of the same kind
// ORW-581: `lifeHour` (which stretch of this game hour house life is on) is written by house life alone, like `pitched`.
// 0148: a nap moves the clock + the nap credit (`napHoursToday`/`napWake`), none of which is the live loop progressing; the orchestrator lives the slept hours through `consumeNapHours`.

/** A stable string for the live-loop state; in message mode the chat-side keys are left out. */
export function loopFingerprint(live: object | null | undefined, messageMode: boolean): string {
  if (!live || !messageMode) return JSON.stringify(live ?? null);
  const rest: Record<string, unknown> = { ...(live as Record<string, unknown>) };
  for (const k of CHAT_SIDE_LIVE_KEYS) delete rest[k];
  return JSON.stringify(rest);
}

/**
 * ORW-1464: the same answer as `loopFingerprint(a, m) !== loopFingerprint(b, m)`, without building two ~1 MB strings per commit. Both inputs are snapshot captures (a `fastClone` of the live loop, so JSON-safe
 * with no undefined and a stable key order); this walks them side by side, leaves out the chat-side keys at the top level in message mode, and stops at the first difference (a beat commit, the case that
 * matters most, usually differs early). Order-sensitive on keys, exactly like the string compare, so the two never disagree.
 */
export function loopMoved(a: object | null | undefined, b: object | null | undefined, messageMode: boolean): boolean {
  if (!a || !b || !messageMode) return !sameJson(a ?? null, b ?? null, undefined);
  return !sameJson(a, b, CHAT_SIDE_SET);
}

const CHAT_SIDE_SET: ReadonlySet<string> = new Set(CHAT_SIDE_LIVE_KEYS);

function sameJson(x: unknown, y: unknown, skipTop: ReadonlySet<string> | undefined): boolean {
  if (x === y) return true;
  if (typeof x !== "object" || typeof y !== "object" || x === null || y === null) return false;
  if (Array.isArray(x) !== Array.isArray(y)) return false;
  if (Array.isArray(x)) {
    const ya = y as unknown[];
    if (x.length !== ya.length) return false;
    for (let i = 0; i < x.length; i++) if (!sameJson(x[i], ya[i], undefined)) return false;
    return true;
  }
  const xo = x as Record<string, unknown>;
  const yo = y as Record<string, unknown>;
  const xk = skipTop ? Object.keys(xo).filter((k) => !skipTop.has(k)) : Object.keys(xo);
  const yk = skipTop ? Object.keys(yo).filter((k) => !skipTop.has(k)) : Object.keys(yo);
  if (xk.length !== yk.length) return false;
  for (let i = 0; i < xk.length; i++) {
    const k = xk[i]!;
    if (k !== yk[i] || !sameJson(xo[k], yo[k], undefined)) return false;
  }
  return true;
}
