import { describe, it, expect } from "vitest";
import type { AdvanceView } from "../../src/ports/GameSession";
import { playedGame } from "../support/playedGame";

/**
 * ORW-1766 and ORW-1768, reached by PLAYING a whole season (createCharacter, noteMessage, advanceGame, submitDecision, the held-night levers; no state set by hand, no gate bypass). Every
 * advance's view is kept and the finale is read back from them: each played reveal beat carries the running count of the ballots read so far (1768: grows by one a beat, follows the revealed
 * ballots only, nobody at the clinching number yet), the crowning is recorded at the CLINCHING vote (1766: the played beats leave no finalist with a strict majority, the first closing
 * ballot gives one, the winner is that finalist, and the closing ballots are announced with the crowning, every jury vote once), and no winner is on any view before it. Roles only.
 */
type Fin = NonNullable<AdvanceView["finale"]>;

describe("ORW-1766 / ORW-1768 - the finale's running count and the clinching vote, in a played season", () => {
  it("each reveal beat carries the ballots read so far with no clincher, the crowning comes at the clinching vote, and the closing ballots are announced once with it", () => {
    const g = playedGame({ seed: 1, user: "fc1766-1" });
    const views: AdvanceView[] = [];
    for (let i = 0; i < 20_000; i++) { const v = g.turn(); views.push(v); if (v.finished) break; }
    const last = views[views.length - 1]!;
    expect(last.finished, "the season reached its crown").toBe(true);
    const beats = views.filter((v) => v.event?.beat === "finale-reveal");
    const fin = last.finale as Fin;
    const jury = fin.reveals.length; // the closing view carries every ballot
    expect(jury).toBeGreaterThan(2);
    const toWin = Math.floor(jury / 2) + 1;
    // the clinching ballot, derived from the recorded ballots in reveal order: the first one that gives a finalist a strict majority
    const running = (n: number): number => { const m = new Map<string, number>(); for (const r of fin.reveals.slice(0, n)) m.set(r.votedFor.id, (m.get(r.votedFor.id) ?? 0) + 1); return Math.max(0, ...m.values()); };
    const clinchAt = Array.from({ length: jury }, (_, i) => i + 1).find((n) => running(n) >= toWin)!;
    expect(clinchAt, "some ballot clinches").toBeDefined();
    expect(beats.length, "reveal beats are played up to the ballot before the clinch, and no further").toBe(clinchAt - 1);
    beats.forEach((v, i) => {
      const f = v.finale as Fin;
      expect(f.winner, "no winner before the crowning").toBeNull();
      expect(f.count!.ballotsRead).toBe(i + 1);
      expect(f.count!.jurySize).toBe(jury);
      expect(f.count!.toWin).toBe(toWin);
      expect(f.reveals).toHaveLength(i + 1);
      for (const t of f.count!.perFinalist) {
        expect(t.ballots).toBe(f.reveals.filter((r) => r.votedFor.id === t.finalist.id).length);
        expect(t.ballots, "a played beat is never the clinching one").toBeLessThan(toWin);
      }
    });
    // the played beats are the first ballots in reveal order; the next one clinches
    const played = beats.length;
    const tally = (n: number): Map<string, number> => { const m = new Map<string, number>(); for (const r of fin.reveals.slice(0, n)) m.set(r.votedFor.id, (m.get(r.votedFor.id) ?? 0) + 1); return m; };
    expect(Math.max(...tally(played).values()), "no finalist has a strict majority after the played beats").toBeLessThan(toWin);
    const clincher = fin.reveals[played]!.votedFor.id;
    expect(tally(played + 1).get(clincher), "the next ballot clinches").toBeGreaterThanOrEqual(toWin);
    expect(fin.winner!.id, "the crowned winner is the finalist the clinching ballot was for").toBe(clincher);
    expect(tally(jury).get(clincher), "and the full count agrees").toBeGreaterThanOrEqual(toWin);
    // the engine's record: the closing ballots are the rest of the jury, the clinching ballot first
    const f = (g.s as any).live.finale as { closingJurors?: string[]; revealIx: number }; // eslint-disable-line @typescript-eslint/no-explicit-any
    expect(f.closingJurors!.length).toBe(jury - played);
    expect(f.closingJurors![0]).toBe(fin.reveals[played]!.juror.id);
    // the chyron: every jury vote is announced exactly once, the closing ones with the crowning, then the winner
    const ann = views.flatMap((v) => v.announcements ?? []);
    const votes = ann.filter((a) => a.kind === "jury-vote");
    expect(votes).toHaveLength(jury);
    expect(new Set(votes.map((a) => a.detail!.by!.id)).size).toBe(jury);
    const crowning = last.announcements ?? [];
    expect(crowning.filter((a) => a.kind === "jury-vote")).toHaveLength(jury - played);
    expect(crowning[crowning.length - 1]!.kind).toBe("season-winner");
    expect(ann.filter((a) => a.kind === "season-winner")).toHaveLength(1);
  }, 1_800_000);
});
