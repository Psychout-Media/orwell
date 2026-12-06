import { describe, it, expect } from "vitest";
import { PLAYER, npc } from "../../src/domain/ids";
import type { EntityId } from "../../src/domain/ids";
import { SeededRandom } from "../../src/adapters/random/SeededRandom";
import { RelationshipModel } from "../../src/engine/relationships";
import { seasonQuizFacts, quizFactForRound, quizLine } from "../../src/engine/seasonQuiz";
import { newLiveSeason, advance, applyDecision, type LiveSeasonState, type SeasonCtx, type BeatEvent } from "../../src/engine/liveSeason";

/**
 * ORW-642 (Ryne 2026-11-17): a quiz competition asks questions from this season's own PUBLIC record and gives the true answer; the outcome is untouched. Roles only.
 */
function house(size: number) {
  const active: EntityId[] = [PLAYER, ...Array.from({ length: size - 1 }, (_, i) => npc(i + 1))];
  const rel = (): RelationshipModel => new RelationshipModel(0.5);
  const statsOf = (id: EntityId) => ({ physical: 0.3 + (active.indexOf(id) % 5) * 0.12, mental: 0.5, social: 0.5 });
  return { active, rel, statsOf };
}
function play(ctx: SeasonCtx, active: EntityId[], seed: number) {
  const s: LiveSeasonState = newLiveSeason(active);
  const rng = new SeededRandom(seed);
  const drops: string[] = [];
  const order: string[] = [];
  const rec = (ev: BeatEvent | null) => {
    if (!ev) return;
    if (ev.beat === "comp-elimination") drops.push(ev.content);
    if (ev.lastDrops) drops.push(ev.lastDrops.content);
    if (ev.beat !== "comp-elimination") order.push(`${ev.beat}:${ev.content.replace(/\. The question was:.*$/, "")}`);
  };
  for (let g = 0; g < 20000 && !s.finished; g++) {
    if (s.pending) {
      const p = s.pending;
      let ev: BeatEvent | null = null;
      if (p.kind === "comp-round" || p.kind === "comp-intent") ev = applyDecision(s, { kind: p.kind, intent: "compete" }, ctx, rng);
      else if (p.kind === "nominations") ev = applyDecision(s, { kind: "nominations", choice: [p.options[0]!, p.options[1]!] }, ctx);
      else if (p.kind === "veto-decision") ev = applyDecision(s, { kind: "veto-decision", use: false }, ctx);
      else if (p.kind === "replacement") ev = applyDecision(s, { kind: "replacement", replacement: p.options[0]! }, ctx);
      else if (p.kind === "eviction-vote") ev = applyDecision(s, { kind: "eviction-vote", vote: p.nominees[0] }, ctx);
      else if (p.kind === "tie-break") ev = applyDecision(s, { kind: "tie-break", evict: p.nominees[0] }, ctx);
      else if (p.kind === "final-eviction") ev = applyDecision(s, { kind: "final-eviction", evict: p.options[0]! }, ctx);
      else if (p.kind === "houseguests-choice") ev = applyDecision(s, { kind: "houseguests-choice", pick: p.options[0]! }, ctx, rng);
      else if (p.kind === "goodbye-message") ev = applyDecision(s, { kind: "goodbye-message", tone: p.tones[0]! }, ctx);
      else if (p.kind === "exit-interview") ev = applyDecision(s, { kind: "exit-interview", stance: p.stances[0]! }, ctx);
      else if (p.kind === "finale-statement") ev = applyDecision(s, { kind: "finale-statement", statement: "" }, ctx);
      else if (p.kind === "finale-answer") ev = applyDecision(s, { kind: "finale-answer", appeal: p.appeals[0]! }, ctx);
      else if (p.kind === "juror-question") ev = applyDecision(s, { kind: "juror-question", question: "" }, ctx);
      else if (p.kind === "juror-vote") ev = applyDecision(s, { kind: "juror-vote", vote: p.finalists[0] }, ctx);
      else if (p.kind === "spectator-choice") ev = applyDecision(s, { kind: "spectator-choice", mode: "watch" }, ctx);
      else break;
      rec(ev);
    } else rec(advance(s, ctx, rng));
  }
  return { drops, order, winner: s.winner, evictions: [...s.evictionOrder] };
}

describe("ORW-642: quiz questions from the season's own record", () => {
  it("the pure facts: only completed weeks, true to the digests, a growing list, never the live week", () => {
    const d = (week: number) => ({ week, hoh: `h${week}`, nominees: [`a${week}`, `b${week}`], vetoHolder: `v${week}`, vetoUsed: week % 2 === 0, evictee: `e${week}`, juryCount: 0 });
    expect(seasonQuizFacts([], 3)).toEqual([]);
    expect(seasonQuizFacts(undefined, 3)).toEqual([]);
    const two = seasonQuizFacts([d(1), d(2), d(3)], 3);
    expect(two.length).toBe(10);
    expect(two.every((f) => !/week 3/.test(f.question))).toBe(true);
    expect(two.find((f) => f.question === "Who held the veto in week 2?")?.answer).toBe("v2");
    expect(two.find((f) => f.question === "Did the veto get used in week 1?")?.answer).toBe("no");
    expect(seasonQuizFacts([d(1), d(2), d(3), d(4)], 5).length).toBeGreaterThan(two.length);
    expect(quizFactForRound(two, 3, 2)).toEqual(quizFactForRound(two, 3, 2));
    expect(quizFactForRound([], 3, 2)).toBeUndefined();
    expect(quizLine({ question: "Q?", answer: "A" })).toBe(". The question was: Q? The answer: A");
  });
  it("on: the outcome is byte-identical to off; a quiz comp's drops ask a true question; off: none", () => {
    let asked = 0;
    for (const [size, seed] of [[12, 3], [14, 9], [16, 21], [12, 40]] as const) {
      const h = house(size);
      const off = play({ player: PLAYER, statsOf: h.statsOf, rel: h.rel() } as SeasonCtx, h.active, seed);
      const on = play({ player: PLAYER, statsOf: h.statsOf, rel: h.rel(), seasonQuiz: true } as SeasonCtx, h.active, seed);
      expect(on.winner).toBe(off.winner);
      expect(on.evictions).toEqual(off.evictions);
      expect(on.order).toEqual(off.order);
      expect(off.drops.some((d) => /The question was/.test(d))).toBe(false);
      asked += on.drops.filter((d) => /The question was: .*\? The answer: /.test(d)).length;
    }
    expect(asked).toBeGreaterThan(0);
  });
});
