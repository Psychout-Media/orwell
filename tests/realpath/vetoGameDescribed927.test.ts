import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { answerPending } from "../../features/support/answerPending";

/**
 * ORW-927 (Fable's week-2 run): the veto game was never described, so the player could not follow it. This pins the engine half for the first veto comp that reaches its approach card in a played season (any week); the week-2 replay itself is the owed measured check. Played through the player channel (nothing set by hand): when the veto competition's first
 * round is asked of the player, the narrator's context for that moment carries the drawn game's own name and its premise, so the first scene can say what the game is. Roles only.
 */
describe("the veto game is described on its first round (played)", () => {
  it("at the veto comp's first approach card the moment context names the game and gives its premise", () => {
    GameSessionAdapter.setTimeOfDayEnabled(true);
    const s = new GameSessionRegistry().sandboxFor("veto-game-described").session as any; // eslint-disable-line @typescript-eslint/no-explicit-any
    s.createCharacter({ playerName: "The Player", seed: 108 });
    let m = 0, done = false;
    for (let i = 0; i < 6000 && !done; i++) {
      s.noteMessage({ messageId: `m${m++}` });
      const live = s.snapshot().live, g = s.getGameState();
      const vetoRunning = g.ceremony?.veto?.players?.length > 0 && !g.ceremony?.veto?.holder;
      if (vetoRunning && g.pending?.kind === "comp-round" && g.pending.binding !== false) {
        const text = String(s.getMomentPrompt({ moment: "veto-competition" }).systemPrompt);
        const comp = s.whereabouts().houseEvent?.comp;
        const name = comp?.name;
        const premise = comp?.premise;
        expect(name, "the drawn game has a name").toBeTruthy();
        expect(text, "the context names the game").toContain(name);
        expect(premise, "the drawn game has a premise").toBeTruthy();
        expect(text, "and gives its premise").toContain(premise);
        done = true;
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
    expect(done, "a veto comp's first approach card was reached and checked").toBe(true);
  }, 120_000);
});
