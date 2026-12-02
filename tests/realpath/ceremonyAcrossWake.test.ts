import { describe, it, expect, afterEach } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { GameSessionRegistry } from "../../src/composition/registry";
import { answerPending } from "../../features/support/answerPending";

/**
 * ORW-840 (leftover of ORW-837): the other events that can be started near dawn and cross the 8am wake. A person plays (a message each turn, every decision answered, events advanced when due,
 * bed at night) up to the event coming due, then stays up past 7:30am and only then starts it. The event crosses the wake and must run to its end: no advance is `held` once it is under way.
 * A staged competition was held between rounds until noon (the clock read morning again, before its afternoon hour) and the board read "not due" while it was running.
 * Nothing set by hand. Roles only.
 */
afterEach(() => GameSessionAdapter.setTimeOfDayEnabled(null));

type Target = "hoh-competition" | "veto-competition" | "nominations" | "veto-ceremony";

function startedNearDawn(target: Target, seed: number) {
  GameSessionAdapter.setTimeOfDayEnabled(true);
  const s = new GameSessionRegistry().sandboxFor(`across-wake-${target}`).session as any; // eslint-disable-line @typescript-eslint/no-explicit-any
  s.createCharacter({ playerName: "The Player", seed });
  let m = 0, stayedUp = false;
  const message = () => s.noteMessage({ messageId: `m${m++}` });
  for (let i = 0; i < 8000 && !stayedUp; i++) {
    message();
    const live = s.snapshot().live, g = s.getGameState();
    if (g.pending && g.pending.kind !== "ceremony-step") { const r = answerPending(g.pending); if (r) s.submitDecision(r); continue; }
    if (!g.pending && g.daySchedule?.next === target && s.milestoneDue()) {
      if (live.nightDepth >= 31.5) stayedUp = true;
      continue;
    }
    if (s.milestoneDue() || g.pending) { const v = s.advanceGame(); if (v.held && ["night", "late-night"].includes(live.timeOfDay)) s.turnIn(); continue; }
    if (["night", "late-night"].includes(live.timeOfDay)) s.turnIn();
  }
  expect(stayedUp, `the player reached 7:30am with ${target} still due`).toBe(true);
  const day = s.snapshot().live.dayNumber ?? 1;
  const running = () => { const l = s.snapshot().live; return l.beat === target || !!l.ceremony; };
  let held = 0, notDueWhileRunning = 0, started = false;
  for (let i = 0; i < 2000 && running(); i++) {
    const g = s.getGameState();
    if (g.pending && g.pending.kind !== "ceremony-step") { const r = answerPending(g.pending); if (r) { s.submitDecision(r); started = true; } continue; }
    if (s.snapshot().live.competition && !g.daySchedule?.due) notDueWhileRunning++;
    const v = s.advanceGame();
    if (v.held) { if (started) held++; message(); continue; }
    started = true;
  }
  return { finished: !running(), crossed: (s.snapshot().live.dayNumber ?? 1) > day, held, notDueWhileRunning };
}

describe("an event started near dawn runs across the 8am wake (played)", () => {
  for (const target of ["hoh-competition", "veto-competition", "nominations", "veto-ceremony"] as const) {
    it(`${target}: it finishes with no schedule hold once under way`, () => {
      const r = startedNearDawn(target, 108);
      expect(r.crossed, "the event crossed the wake").toBe(true);
      expect(r.held, "no advance was held once the event was under way").toBe(0);
      expect(r.notDueWhileRunning, "the board never read a running competition as not due").toBe(0);
      expect(r.finished, "the event ran to its end").toBe(true);
    }, 120_000);
  }
});
