import { describe, it, expect } from "vitest";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import type { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import type { AdvanceView } from "../../src/ports/GameSession";
import { MOMENT_PROMPTS } from "../../src/engine/momentPrompts";
import { FINALE_APPEALS } from "../../src/engine/jury";
import { resolvePending } from "../../features/support/answerPending";

/** ORW-1774 - the finale's questions stage hands the narrator Vault-free per-question facts. Roles only. */
function play(seed: number): AdvanceView[] {
  const session: GameSessionAdapter = composeRuntime({ clock: new FakeClock() }).registry.sandboxFor(`orw1774-${seed}`).session;
  session.createCharacter({ playerName: "P", seed });
  session.noteMessage({ messageId: "m1" });
  (session as unknown as { scheduleGateBypass: boolean }).scheduleGateBypass = true;
  const calls: AdvanceView[] = [];
  let view = session.advanceGame();
  calls.push(view);
  for (let i = 0; i < 9000 && !view.finished; i++) {
    if (view.pending && view.pending.kind !== "ceremony-step") {
      let next: AdvanceView | undefined;
      resolvePending(view.pending, (r) => { next = session.submitDecision(r); });
      view = next ?? session.advanceGame();
    } else if ((view as { held?: unknown }).held) {
      session.setBedtimeGateEnabled(false);
      view = session.turnIn();
    } else view = session.advanceGame();
    calls.push(view);
  }
  if (!view.finished) throw new Error("the season did not finish");
  return calls;
}

describe("ORW-1774 - finale question facts", () => {
  it("exist only in the questions stage, count correctly and carry no hidden field", { timeout: 120_000 }, () => {
    const calls = play(1774).filter((c) => c.finale);
    const inQ = calls.filter((c) => c.finale!.stage === "questions");
    expect(inQ.length).toBeGreaterThan(0);
    for (const c of calls) if (c.finale!.stage !== "questions") expect(c.finale!.question).toBeUndefined();
    let lastAnswered = 0;
    for (const c of inQ) {
      const q = c.finale!.question!;
      expect(q.count).toBeGreaterThan(0);
      if (q.next) {
        expect(q.next.index).toBeGreaterThanOrEqual(1);
        expect(q.next.index).toBeLessThanOrEqual(q.count);
        expect(Object.keys(q.next).sort()).toEqual(["finalist", "index", "juror"]);
      }
      if (q.answered) {
        expect(q.answered.index).toBe(q.next ? q.next.index - 1 : q.count);
        if (q.answered.appeal !== undefined) expect(FINALE_APPEALS).toContain(q.answered.appeal);
        expect(Object.keys(q.answered).every((k) => ["index", "juror", "finalist", "appeal"].includes(k))).toBe(true);
        lastAnswered = Math.max(lastAnswered, q.answered.index);
      }
      // the whole projection carries nothing but the public fields (Vault Wall)
      expect(Object.keys(q).every((k) => ["count", "next", "answered"].includes(k))).toBe(true);
    }
    expect(lastAnswered).toBeGreaterThan(0);
  });

  it("the appeal word reaches the beat content", { timeout: 120_000 }, () => {
    const beats = play(1774).filter((c) => c.event?.beat === "finale" && / answers /.test(c.event.content));
    expect(beats.length).toBeGreaterThan(0);
    for (const b of beats) expect(FINALE_APPEALS.some((a) => b.event!.content.includes(`(${a})`))).toBe(true);
  });

  it("the jury-finale prompt tells the narrator to voice every question from the facts", () => {
    expect(MOMENT_PROMPTS["jury-finale"]).toContain("When the player is only watching, voice each question and its answer from the `finale.question` facts");
  });
});
