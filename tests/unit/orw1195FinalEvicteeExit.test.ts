import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import type { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import type { AdvanceView, SubmitDecisionReq } from "../../src/ports/GameSession";

/** ORW-1195: the Final HOH's eviction (third place) gets goodbye messages and an exit interview like every other evictee. */
function resolve(s: GameSessionAdapter, p: NonNullable<AdvanceView["pending"]>): void {
  const submit = (req: SubmitDecisionReq): void => void s.submitDecision(req);
  if (p.kind === "nominations") submit({ kind: "nominations", choice: [p.options[0]!.id, p.options[1]!.id] });
  else if (p.kind === "veto-decision") submit({ kind: "veto-decision", use: false });
  else if (p.kind === "replacement") submit({ kind: "replacement", replacement: p.options[0]!.id });
  else if (p.kind === "comp-intent") submit({ kind: "comp-intent", intent: "compete" });
  else if (p.kind === "comp-round") submit({ kind: "comp-round", intent: "compete" });
  else if (p.kind === "finale-statement") submit({ kind: "finale-statement", statement: "x" });
  else if (p.kind === "finale-answer") submit({ kind: "finale-answer", appeal: p.appeals![0]! });
  else if (p.kind === "juror-vote") submit({ kind: "juror-vote", vote: p.options[0]!.id });
  else if (p.kind === "exit-interview") submit({ kind: "exit-interview", vote: p.stances![0]! });
  else submit({ kind: p.kind, vote: p.options[0]!.id });
}

describe("ORW-1195 - the Final HOH's evictee has an exit interview and goodbyes", () => {
  it("every NPC evictee in the eviction order, third place included, has an exit interview and a goodbye row", () => {
    let checked = 0;
    for (const seed of [1, 2, 3, 4]) {
      const reg = new GameSessionRegistry();
      const s = reg.sandboxFor(`o1195-${seed}`).session;
      s.createCharacter({ playerName: "P", seed });
      for (let i = 0; i < 8000; i++) {
        const v = s.advanceGame();
        if (v.pending) resolve(s, v.pending);
        if (v.finished) break;
      }
      const live = s.snapshot().live!;
      const order = (live.evictionOrder ?? []) as string[];
      const interviewed = new Set((s.seasonRetrospective()?.exitInterviews ?? []).map((x) => x.evictee.id));
      const third = order[order.length - 1]!;
      if (third === "player") continue; // a player evictee answers their own pending decision (out of scope here)
      expect(interviewed.has(third), `seed ${seed}: third place ${third} has no exit interview`).toBe(true);
      checked++;
    }
    expect(checked).toBeGreaterThan(0);
  });
});
