import { describe, it, expect } from "vitest";
import { PLAYER, npc } from "../../src/domain/ids";
import type { EntityId } from "../../src/domain/ids";
import { SeededRandom } from "../../src/adapters/random/SeededRandom";
import { RelationshipModel } from "../../src/engine/relationships";
import { newLiveSeason, advance, applyDecision, effortLines, type CompEffort, type LiveSeasonState, type SeasonCtx, type BeatEvent } from "../../src/engine/liveSeason";

/**
 * ORW-655 (Ryne 2026-11-18, "4 sounds great"): a competition's play-by-play shows effort as behaviour. Words only; the outcome (winner, drop order, every ceremony) is untouched. Roles only.
 */
const EFFORTS: CompEffort[] = ["all-out", "steady", "light"];
const effortFor = (id: EntityId, _c: string, round: number): CompEffort => EFFORTS[(Number(/\d+$/.exec(id)?.[0] ?? 0) + round) % 3]!;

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
    if (ev.beat !== "comp-elimination") order.push(`${ev.beat}:${ev.content.replace(/ (fights it out to the last|goes down without much of a fight)[^;.]*/g, "")}`);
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
      else break;
      rec(ev);
    } else rec(advance(s, ctx, rng));
  }
  return { drops, order, winner: s.winner, evictions: [...s.evictionOrder] };
}

describe("ORW-655: effort shown on a competition's drop beats", () => {
  it("the pure lines: all-out and light are told in words, steady says nothing, at most two, no digits", () => {
    expect(effortLines(["a"], { a: "steady" })).toBe("");
    expect(effortLines(["a"], { a: "all-out" })).toMatch(/^\. a fights it out/);
    expect(effortLines(["a"], { a: "light" })).toMatch(/too easy/);
    const three = effortLines(["a", "b", "c"], { a: "all-out", b: "light", c: "all-out" });
    expect(three.split(";")).toHaveLength(2);
    expect(three).not.toMatch(/\d/);
  });
  it("on: the outcome is byte-identical to off, the drop beats carry the effort words; off: none", () => {
    let told = 0;
    for (const [size, seed] of [[6, 3], [9, 14]] as const) {
      const h = house(size);
      const off = play({ player: PLAYER, statsOf: h.statsOf, rel: h.rel(), compEffortFor: effortFor } as SeasonCtx, h.active, seed);
      const on = play({ player: PLAYER, statsOf: h.statsOf, rel: h.rel(), compEffortFor: effortFor, showCompEffort: true } as SeasonCtx, h.active, seed);
      expect(on.winner).toBe(off.winner);
      expect(on.evictions).toEqual(off.evictions);
      expect(on.order).toEqual(off.order);
      expect(off.drops.some((d) => /fights it out|too easy/.test(d))).toBe(false);
      told += on.drops.filter((d) => /fights it out|too easy/.test(d)).length;
    }
    expect(told).toBeGreaterThan(0);
  });
});
