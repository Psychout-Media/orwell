import { describe, it, expect } from "vitest";
import { PLAYER } from "../../src/domain/ids";
import { isPreJuryEvictee } from "../../src/engine/liveSeason";
import { playUntil, wfScan, type Stop } from "../realpath/playedSeason";
import { firstSeedWhere, NotReached } from "../support/firstSeedWhere";

/**
 * ORW-1788: a player who has left the house types the one-call wait (hangOut untilEvent, ORW-837) and the clock must run to the next scheduled event, as it does for a player in the house; before, the lever
 * refused (`no-game`), so the front end's production hold on "not due yet" only ended at its 150-message cap. Played, nothing set by hand: the house votes the player out and the player answers their cards.
 * Three players who have left: one who chose to WATCH, one voted out AFTER the jury formed (a juror, no spectator choice is ever offered), one who chose to SKIP. Roles only.
 */
type Left = { spectator?: { mode: string }; pending?: unknown; evictionOrder: string[]; active: string[]; jurorIds?: string[] };
const lv = (s: Stop): Left => s.sess.live as Left;
const decide = (mode: string) => (p: { kind: string; stances?: string[]; options?: Array<{ id: string }> }): Record<string, unknown> | undefined =>
  p.kind === "exit-interview" ? { kind: "exit-interview", vote: p.stances?.[0] ?? p.options?.[0]?.id, statement: "I gave it everything." }
  : p.kind === "spectator-choice" ? { kind: "spectator-choice", vote: mode } : undefined;
const dsOf = (s: Stop) => s.sess.getGameState().daySchedule as { due: boolean; minutesUntil: number; next?: string } | undefined;

/** The first season whose player has left in the way `kind` names and whose next event is not yet due after the player-less beats have run (an `advanceGame`, as the front end makes it) and four messages have passed: where the production hold waits. */
const leftSeason = (what: string, kind: (s: Stop) => boolean, mode: string, hint: number[], extra: object = {}) => firstSeedWhere(async (seed) => {
  const at = await playUntil(seed, (s) => kind(s) || !!s.sess.getGameState().finished, { user: `wf-${seed}`, maxMessages: 8000, decide: decide(mode), ...extra });
  if (!kind(at)) throw new NotReached(`seed ${seed}: the player did not leave that way`);
  await at.call("advanceGame", {});
  for (let i = 0; i < 4; i++) await at.call("noteMessage", { messageId: `left-${seed}-${i}` });
  const ds = dsOf(at);
  if (!ds || ds.due !== false || at.sess.getGameState().pending) throw new NotReached(`seed ${seed}: the next event is already due`);
  return at;
}, { ...wfScan(hint, what), to: 40, wide: { maxSeasons: 40, budgetMs: 3_000_000, reason: "the player leaving in this particular way is a minority of seasons (ORW-1007)" } });

const watching = (s: Stop): boolean => lv(s).spectator?.mode === "watch" && !lv(s).pending && lv(s).evictionOrder.includes(PLAYER);
const juror = (s: Stop): boolean => !lv(s).pending && !s.sess.getGameState().eviction && !lv(s).spectator && lv(s).evictionOrder.includes(PLAYER) && !isPreJuryEvictee(lv(s), PLAYER);
const skipping = (s: Stop): boolean => lv(s).spectator?.mode === "skip" && !lv(s).pending && lv(s).evictionOrder.includes(PLAYER);

async function waitReachesEvent(at: Stop, args: Record<string, unknown> = { untilEvent: true }, farAwayMinutes = 60): Promise<void> {
  const before = dsOf(at)!;
  const clock0 = at.sess.getGameState().clockLabel;
  expect(before.minutesUntil, "the event is a real wait away").toBeGreaterThan(farAwayMinutes);
  const r = await at.call("hangOut", args);
  expect(r?.ok, `the wait ran: ${JSON.stringify(r)}`).toBe(true);
  // no stop that belongs to a player in the house (an approach, a sighting, a production pull, bedtime): the only stop is the event
  expect(r.stopReason, `stopped on ${r.stopReason} (${before.minutesUntil} min away at ${clock0})`).toBe("event-due");
  expect(r.minutes, "the clock moved by about the wait").toBeGreaterThan(Math.min(before.minutesUntil, 600) * 0.5);
  expect(at.sess.getGameState().daySchedule?.due, "the clock reached the event in that one call").toBe(true);
}

const skipSeason = () => firstSeedWhere(async (seed) => {
  const at = await playUntil(seed, (s) => skipping(s) || !!s.sess.getGameState().finished, { user: `wf-${seed}`, maxMessages: 8000, decide: decide("skip") });
  if (!skipping(at)) throw new NotReached(`seed ${seed}: the player did not choose to skip`);
  return at;
}, { ...wfScan([16, 1, 2, 3, 4, 5], "a season where the player is voted out before the jury forms and chooses to skip"), to: 40, wide: { maxSeasons: 40, budgetMs: 3_000_000, reason: "the player leaving before the jury forms is a minority of seasons (ORW-1007)" } });

describe("ORW-1788 - a left player's wait reaches the next event (played)", () => {
  it("a player who chose to WATCH: hangOut untilEvent runs the clock to the scheduled event in one call", async () => {
    const { at } = await leftSeason("a season where the player is voted out before the jury forms, chooses to watch, and the next event is not yet due", watching, "watch", [16, 1, 2, 3, 4, 5]);
    // voted out at night, the next event is tomorrow's, over the old 10 h cap by the schedule's own count; the wait crosses midnight and the night, to the morning call
    await waitReachesEvent(at, { untilEvent: true }, 600);
  }, 3_600_000);

  it("a JUROR (voted out after the jury formed; no spectator choice is ever raised): the same wait reaches the event", async () => {
    const { at } = await leftSeason("a season where the player is voted out after the jury forms and the next event is not yet due", juror, "watch", [5, 1, 3, 4, 6], { survive: true });
    expect(lv(at).spectator, "a juror has no spectator mode").toBeUndefined();
    expect(lv(at).jurorIds?.includes(PLAYER) ?? true).toBe(true);
    await waitReachesEvent(at);
  }, 3_600_000);

  it("a bare \"next\" (bareNext) for a watching player waits the same way: no sighting or approach stops it, only the event", async () => {
    const { at } = await leftSeason("a season where the player is voted out before the jury forms, chooses to watch, and the next event is not yet due", watching, "watch", [16, 1, 2, 3, 4, 5]);
    await waitReachesEvent(at, { bareNext: true });
  }, 3_600_000);

  it("a player who chose to SKIP: the engine runs straight to the finale, which is due at once, so the wait is the same call with nothing to pass (event-due, no minutes)", async () => {
    const { at } = await skipSeason();
    const r0 = await at.call("hangOut", { untilEvent: true });
    expect(r0?.ok, `the wait ran: ${JSON.stringify(r0)}`).toBe(true);
    expect(r0.stopReason).toBe("event-due");
    expect(r0.minutes).toBe(0);
    await at.call("advanceGame", {}); // the player-less beats run to the finale
    const ds = dsOf(at);
    expect(ds?.due, "the finale is due the moment the skip has run").toBe(true);
    const r1 = await at.call("hangOut", { untilEvent: true });
    expect(r1?.ok, `the wait ran: ${JSON.stringify(r1)}`).toBe(true);
    expect(r1.stopReason).toBe("event-due");
    expect(r1.minutes).toBe(0);
  }, 3_600_000);

  it("a JUROR who says goodnight at the evening hold before the HOH competition: the night passes in one call (turnIn was a no-op, a stated wait stops at 3 h)", async () => {
    const found = await firstSeedWhere(async (seed) => {
      const at = await playUntil(seed, (s) => juror(s) || !!s.sess.getGameState().finished, { user: `wf-${seed}`, maxMessages: 8000, decide: decide("watch"), survive: true });
      if (!juror(at)) throw new NotReached(`seed ${seed}: the player did not leave as a juror`);
      for (let k = 0; k < 60; k++) { // play the juror's weeks as the front end does (an advanceGame, a few messages, the one-call wait) until the evening before an HOH competition that is tomorrow's
        const ds = dsOf(at);
        if (at.sess.getGameState().finished || at.sess.getGameState().pending) break;
        if (ds && ds.due === false && ds.next === "hoh-competition" && (ds as { tomorrow?: boolean }).tomorrow) return at;
        if (ds && ds.due === false) await at.call("hangOut", { untilEvent: true });
        await at.call("advanceGame", {});
        for (let i = 0; i < 2; i++) await at.call("noteMessage", { messageId: `jn-${seed}-${k}-${i}` });
      }
      throw new NotReached(`seed ${seed}: no evening hold before an HOH competition`);
    }, { ...wfScan([5, 1, 3, 4, 6], "a season where the player is a juror and reaches the evening before an HOH competition"), to: 40, wide: { maxSeasons: 40, budgetMs: 3_000_000, reason: "the player leaving as a juror is a minority of seasons (ORW-1007)" } });
    const at = found.at;
    const before = dsOf(at)!;
    expect(before.minutesUntil, "the competition is a night away").toBeGreaterThan(600);
    await at.call("turnIn", {});
    expect(at.sess.getGameState().daySchedule?.due, `the night passed and the competition is called (was ${before.minutesUntil} min away)`).toBe(true);
  }, 3_600_000);
});
