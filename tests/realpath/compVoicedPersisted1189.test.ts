import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { answerPending } from "../../features/support/answerPending";

/**
 * ORW-1189 (follow-up to ORW-1182): the exits a competition reply voiced are marked in the ENGINE after that reply (`markCompetitionVoiced`), persisted with the competition.
 * (a) the exit released in the previous reply (out at the message that framed it) is named ALREADY VOICED on the next framing - the message snapshot alone lagged one reply;
 * (b) a restart mid-competition (snapshot -> restore into a fresh session) keeps the told list. Played through the player channel; nothing set by hand. Roles only.
 */
describe("a competition's voiced exits are marked after the reply and survive a restart (played)", () => {
  it("the mark names the just-voiced exits, and a restored session still has them", () => {
    GameSessionAdapter.setTimeOfDayEnabled(true);
    const sb = new GameSessionRegistry().sandboxFor("comp-voiced-1189");
    const s = sb.session as any; // eslint-disable-line @typescript-eslint/no-explicit-any
    s.createCharacter({ playerName: "The Player", seed: 108 });
    const line = (sess: any): string => String(sess.getMomentPrompt({ moment: "hoh-competition" }).systemPrompt).split("\n").find((l: string) => l.includes("ALREADY VOICED")) ?? ""; // eslint-disable-line @typescript-eslint/no-explicit-any
    const outNow = (sess: any): string[] => (sess.getGameState().ceremony.competition?.out ?? []).map((p: { name: string }) => p.name); // eslint-disable-line @typescript-eslint/no-explicit-any
    let m = 0, done = false;
    for (let i = 0; i < 6000 && !done; i++) {
      s.noteMessage({ messageId: `m${m++}` });
      const out = outNow(s);
      if (out.length) {
        const before = line(s);
        const r = s.markCompetitionVoiced();
        expect(r.marked.length, "every exit out right now is marked").toBe(out.length);
        const after = line(s);
        for (const n of out) expect(after, `${n} was voiced by the reply that just ended`).toContain(n);
        expect(after.length, "the mark adds to what was told").toBeGreaterThanOrEqual(before.length);
        const sb2 = new GameSessionRegistry().sandboxFor("comp-voiced-1189-restart");
        sb2.session.restore(JSON.parse(JSON.stringify(s.snapshot())) as never);
        const restored = line(sb2.session as any); // eslint-disable-line @typescript-eslint/no-explicit-any
        for (const n of out) expect(restored, `${n} stays voiced across a restart`).toContain(n);
        done = true; break;
      }
      const live = s.snapshot().live, g = s.getGameState();
      if (g.pending && g.pending.kind !== "ceremony-step") { const rr = answerPending(g.pending); if (rr) s.submitDecision(rr); continue; }
      if (s.milestoneDue() || g.pending) {
        const v = s.advanceGame();
        if (v.held && ["night", "late-night"].includes(live.timeOfDay)) s.turnIn();
        continue;
      }
      if (["night", "late-night"].includes(live.timeOfDay)) s.turnIn();
    }
    expect(done, "a staged competition with an exit was reached").toBe(true);
  }, 150_000);

  it("with no competition live the mark is a no-op", () => {
    const s = new GameSessionRegistry().sandboxFor("comp-voiced-1189-none").session as any; // eslint-disable-line @typescript-eslint/no-explicit-any
    s.createCharacter({ playerName: "The Player", seed: 108 });
    expect(s.markCompetitionVoiced()).toEqual({ marked: [] });
  });
});
