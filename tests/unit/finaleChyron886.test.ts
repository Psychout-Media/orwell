import { describe, it, expect } from "vitest";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import type { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import type { AdvanceView, BeatAnnouncementView } from "../../src/ports/GameSession";
import { buildBeatAnnouncements, announcementHeadline } from "../../src/engine/beatAnnouncement";
import type { FinaleProgress, LiveSeasonState } from "../../src/engine/liveSeason";
import { resolvePending } from "../../features/support/answerPending";
import { npc } from "../../src/domain/ids";

/**
 * ORW-886 (Ryne 2026-12-06) - the finale's closed-set facts are announced by the game, the way evictions are: each jury vote
 * as it is revealed, then the crowned winner. Speeches and jury questions stay the narrator's. Roles only.
 */
interface Played { calls: AdvanceView[]; all: BeatAnnouncementView[] }

function playSeason(seed: number, fury = true): Played {
  const session: GameSessionAdapter = composeRuntime({ clock: new FakeClock() }).registry.sandboxFor(`orw886-${seed}`).session;
  session.createCharacter({ playerName: "P", seed });
  session.setTraitorsFuryEnabled(fury);
  session.noteMessage({ messageId: "m1" }); // a played game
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
  return { calls, all: calls.flatMap((c) => c.announcements ?? []) };
}

const memo = new Map<boolean, Played>();
const played = (fury: boolean): Played => memo.get(fury) ?? memo.set(fury, playSeason(886, fury)).get(fury)!;

describe("ORW-886 - a played finale announces the jury vote reveal and the crowned winner", () => {
  it("each revealed jury vote is announced once and agrees with the finale panel at every step", { timeout: 120_000 }, () => {
    // Both reveal orders: traitorsFury regroups it. The fury-off run also covers a spectator player, whose one advance carries several beats.
    for (const fury of [true, false]) {
      const { calls } = played(fury);
      const soFar: string[] = [];
      for (const c of calls) {
        for (const a of c.announcements ?? []) {
          if (a.kind !== "jury-vote") continue;
          expect(a.headline).toBe(`${a.detail!.by!.name} votes for ${a.subjects[0]!.name}.`);
          soFar.push(`${a.detail!.by!.id}>${a.subjects[0]!.id}`);
        }
        if (!c.finale) continue;
        // the finale panel shows the same votes the chyron has announced, no more and no other
        expect(c.finale.reveals.map((r) => `${r.juror.id}>${r.votedFor.id}`)).toEqual(soFar);
        if (!c.finished) expect(c.finale.winner).toBeNull();
      }
      expect(soFar).toHaveLength(9);
      for (const c of calls.filter((x) => x.event?.beat === "finale-reveal")) {
        const votes = (c.announcements ?? []).filter((a) => a.kind === "jury-vote");
        expect(votes).toHaveLength(1);
        expect([votes[0]!.detail!.by, ...votes[0]!.subjects]).toEqual(c.event!.participants);
      }
    }
    // seed 1's player is still there on finale night: one vote read per advance, each announced in that advance, up to the clinching vote (ORW-1766); the closing ballots are announced with the crowning
    const reveals = playSeason(1).calls.filter((c) => c.event?.beat === "finale-reveal");
    expect(reveals.length).toBeGreaterThanOrEqual(4);
    expect(reveals.length).toBeLessThanOrEqual(8);
    for (const c of reveals) expect((c.announcements ?? []).filter((a) => a.kind === "jury-vote")).toHaveLength(1);
  });

  it("the crowned winner is announced once, after the last vote, with the public count", { timeout: 120_000 }, () => {
    const { calls, all } = played(true);
    const winners = all.filter((a) => a.kind === "season-winner");
    expect(winners).toHaveLength(1);
    const call = calls.find((c) => c.announcements?.some((a) => a.kind === "season-winner"))!;
    expect(call.event?.beat).toBe("finale-result");
    expect(winners[0]!.subjects.map((s) => s.id)).toEqual([call.finale!.winner!.id]);
    const forWinner = call.finale!.reveals.filter((r) => r.votedFor.id === call.finale!.winner!.id).length;
    const other = call.finale!.reveals.length - forWinner;
    expect(winners[0]!.detail).toEqual({ juryVotes: { winner: forWinner, runnerUp: other } });
    expect(winners[0]!.headline).toBe(`By a vote of ${forWinner} to ${other}, ${call.finale!.winner!.name} wins the season.`);
    expect(all.indexOf(winners[0]!)).toBeGreaterThan(all.map((a) => a.kind).lastIndexOf("jury-vote"));
  });

  it("nothing hidden is in them: no winner or count early, speeches and questions unannounced, eviction ballots still anonymous", { timeout: 120_000 }, () => {
    const { calls, all } = played(true);
    for (const c of calls.filter((x) => x.event?.beat === "finale")) expect(c.announcements ?? []).toEqual([]);
    for (const a of all.filter((x) => x.kind === "jury-vote")) {
      expect(Object.keys(a).sort()).toEqual(["beatSeq", "detail", "headline", "id", "kind", "subjects", "week"]);
      expect(a.headline).not.toMatch(/\d/); // no running tally
    }
    const ballots = all.filter((a) => a.kind === "eviction-ballot");
    expect(ballots.length).toBeGreaterThan(0);
    for (const b of ballots) {
      expect(b.detail).toBeUndefined();
      expect(b.headline.split(". ").every((s) => s.startsWith("a vote to evict "))).toBe(true);
    }
  });

  it("a tied jury says who broke it", () => {
    const [a, b] = [npc(1), npc(2)];
    const f = { finalists: [a, b], jury: [npc(3), npc(4)], votes: { [npc(3)]: a, [npc(4)]: b } } as unknown as FinaleProgress;
    const s = { week: 12, finale: f, winner: b, finalTwo: [a, b] } as unknown as LiveSeasonState;
    const [fact] = buildBeatAnnouncements({ beat: "finale-result", content: "x", participants: [a, b] }, s);
    expect(fact).toEqual({ kind: "season-winner", week: 12, subjects: [b], detail: { juryVotes: { winner: 1, runnerUp: 1 }, tieBroken: true } });
    expect(announcementHeadline(fact!, (id) => id)).toBe(`By a vote of 1 to 1, ${b} wins the season after the last juror evicted broke the tie.`);
  });
});

describe("ORW-1768 - each reveal beat carries the running count of the ballots already read", () => {
  it("the count follows the revealed ballots only, grows by one per beat, differs every beat, and the last played beat is the one before the clinch", { timeout: 240_000 }, () => {
    for (const [seed, fury] of [[1, true], [886, true], [886, false]] as Array<[number, boolean]>) {
      const { calls } = playSeason(seed, fury);
      const reveals = calls.filter((c) => c.event?.beat === "finale-reveal");
      expect(reveals.length).toBeGreaterThanOrEqual(1);
      const seen = new Set<string>();
      reveals.forEach((c, i) => {
        const f = c.finale!;
        const count = f.count!;
        expect(count.ballotsRead).toBe(i + 1);
        expect(f.reveals).toHaveLength(i + 1);
        expect(count.jurySize).toBe(9); // the ballots the reveal reads are the whole jury, in every mode
        expect(count.toWin).toBe(Math.floor(count.jurySize / 2) + 1);
        expect(count.perFinalist.map((t) => t.finalist.id)).toEqual(f.finalists.map((x) => x.id));
        for (const t of count.perFinalist) expect(t.ballots).toBe(f.reveals.filter((r) => r.votedFor.id === t.finalist.id).length);
        expect(count.perFinalist.reduce((n, t) => n + t.ballots, 0)).toBe(i + 1);
        for (const t of count.perFinalist) expect(t.ballots).toBeLessThan(count.toWin); // a played beat is never the clinching one (ORW-1766)
        seen.add(JSON.stringify(count));
      });
      expect(seen.size).toBe(reveals.length);
      // the crowning beat: the leader has clinched, and the closing ballots are the rest of the jury
      const last = calls.find((c) => c.event?.beat === "finale-result")!.finale!;
      expect(last.count!.ballotsRead).toBe(9);
      expect(Math.max(...last.count!.perFinalist.map((t) => t.ballots))).toBeGreaterThanOrEqual(last.count!.toWin);
      expect(reveals[reveals.length - 1]!.finale!.count!.ballotsRead).toBeLessThan(9);
    }
  });
});
