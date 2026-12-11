import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { answerPending } from "../../features/support/answerPending";

/**
 * ORW-927 (Fable's week-2 run): the head-of-household competition's early drops and the veto competition's were both lost when the player's approach press resolved rounds with no narrator turn. The sibling
 * played test stops at the first press; this one plays on until BOTH kinds have had a binding press and checks each: the drops the press ran are named as not yet told on the next message, once, with the
 * context of that competition's own moment. Played through the player channel (nothing set by hand). Roles only.
 */
describe("a comp-round press tells its drops on the next message, for the HOH comp and the veto comp (played)", () => {
  it("each kind of competition: the press drops someone untold; the next message names them; the one after does not", () => {
    GameSessionAdapter.setTimeOfDayEnabled(true);
    const s = new GameSessionRegistry().sandboxFor("comp-press-each-kind").session as any; // eslint-disable-line @typescript-eslint/no-explicit-any
    s.createCharacter({ playerName: "The Player", seed: 108 });
    const outNow = (): string[] => (s.getGameState().ceremony.competition?.out ?? []).map((p: { name: string }) => p.name);
    const checked = new Set<string>();
    let m = 0;
    for (let i = 0; i < 9000 && checked.size < 2; i++) {
      s.noteMessage({ messageId: `m${m++}` });
      const live = s.snapshot().live, g = s.getGameState();
      if (g.pending?.kind === "comp-round" && g.pending.binding !== false) {
        const kind = (g.ceremony?.veto?.players?.length ?? 0) > 0 && !g.ceremony?.veto?.holder ? "veto-competition" : "hoh-competition";
        const before = outNow().length;
        s.submitDecision(answerPending(g.pending));
        const comp = s.getGameState().ceremony.competition;
        const told = (comp?.justOut ?? []).map((p: { name: string }) => p.name);
        if (!checked.has(kind) && outNow().length - before > 0) {
          expect(told.length, `${kind}: the drops the press resolved are the not-yet-told ones`).toBe(outNow().length - before);
          s.noteMessage({ messageId: `m${m++}` });
          const text = String(s.getMomentPrompt({ moment: kind }).systemPrompt);
          const line = text.split("\n").find((l) => l.includes("NOT YET TOLD:"));
          expect(line, `${kind}: the context says they have not been voiced`).toBeDefined();
          for (const n of told) expect(line, `${kind}: ${n} is named in that line`).toContain(n);
          s.noteMessage({ messageId: `m${m++}` });
          expect(s.getGameState().ceremony.competition?.justOut, `${kind}: not repeated`).toBeUndefined();
          expect(String(s.getMomentPrompt({ moment: kind }).systemPrompt), `${kind}: the line is gone`).not.toMatch(/NOT YET TOLD/);
          checked.add(kind);
        }
        continue;
      }
      if (g.pending && g.pending.kind !== "ceremony-step") { const r = answerPending(g.pending); if (r) s.submitDecision(r); continue; }
      if (s.milestoneDue() || g.pending) {
        const v = s.advanceGame();
        if (v.held && ["night", "late-night"].includes(live.timeOfDay)) s.turnIn();
        continue;
      }
      if (["night", "late-night"].includes(live.timeOfDay)) s.turnIn();
    }
    expect([...checked].sort(), "both the HOH and the veto competition had a binding press that dropped someone, and each was checked").toEqual(["hoh-competition", "veto-competition"]);
  }, 240_000);
});
