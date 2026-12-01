import { describe, it, expect } from "vitest";
import { PLAYER, npc } from "../../src/domain/ids";
import type { EntityId } from "../../src/domain/ids";
import { SeededRandom } from "../../src/adapters/random/SeededRandom";
import { RelationshipModel } from "../../src/engine/relationships";
import type { Stats } from "../../src/engine/season";
import { newLiveSeason, advance, applyDecision, competitionPresentation, type LiveSeasonState, type SeasonCtx } from "../../src/engine/liveSeason";
import { drawCompetition } from "../../src/engine/competitionLibrary";

/**
 * ORW-1257 - the Head of Household competition is DRAWN when it becomes due (before the approach card is
 * raised), so the narrator announces the real one; the RESULT is still rolled only after the player commits.
 * The draw must not move any seeded stream: the live adapter hands every call a FRESH stream keyed by the
 * week and beat, so the early draw is a non-consuming read of the same first number the commit-time draw takes.
 * HARD rule: roles only - no names.
 */
function buildHouse(size: number, seed: number): { active: EntityId[]; ctx: SeasonCtx } {
  const rng = new SeededRandom(seed);
  const active: EntityId[] = [PLAYER, ...Array.from({ length: size - 1 }, (_, i) => npc(i + 1))];
  const stats = new Map<EntityId, Stats>();
  for (const id of active) stats.set(id, { physical: rng.next(), mental: rng.next(), social: rng.next() });
  const rel = new RelationshipModel(0.5);
  for (const a of active) for (const b of active) {
    if (a === b) continue;
    const e = rel.edge(a, b);
    e.trust = rng.next(); e.affinity = rng.next(); e.threat = rng.next(); e.confidence = 0.5;
  }
  return { active, ctx: { player: PLAYER, statsOf: (id) => stats.get(id)!, rel } };
}

/** The live adapter's pattern: every engine call gets a fresh stream keyed by (seed, week, beat). */
const beatRng = (seed: number, s: LiveSeasonState): SeededRandom => new SeededRandom(seed * 1000 + s.week * 10 + (s.beat === "hoh-competition" ? 1 : 2));

/** Drive to the raised HOH approach card; returns the state there. */
function toApproachCard(seed: number, size = 10): { s: LiveSeasonState; ctx: SeasonCtx } {
  const h = buildHouse(size, seed);
  const s = newLiveSeason(h.active);
  for (let g = 0; g < 200 && s.pending?.kind !== "comp-round"; g++) {
    if (s.pending) throw new Error(`unexpected pending ${s.pending.kind}`);
    advance(s, h.ctx, beatRng(seed, s));
  }
  expect(s.pending?.kind).toBe("comp-round");
  expect(s.pending && s.pending.kind === "comp-round" && s.pending.comp).toBe("hoh-competition");
  return { s, ctx: h.ctx };
}

describe("ORW-1257 - the HOH competition is drawn before the approach card", () => {
  for (const seed of [1, 7, 42, 99]) {
    it(`seed ${seed}: the state holds the drawn competition and its premise when the card is raised`, () => {
      const { s } = toApproachCard(seed);
      expect(s.hohComp, "the drawn competition id is kept in the season state").toBeTruthy();
      const pin = competitionPresentation(s);
      expect(pin, "the presentation carries the drawn competition before the result").not.toBeNull();
      expect(pin!.def.id).toBe(s.hohComp);
      expect(pin!.premise.trim().length).toBeGreaterThan(0);
    });

    it(`seed ${seed}: the competition staged after the commitment is the one announced, and the result is unchanged from the plain draw-then-roll order`, () => {
      const { s, ctx } = toApproachCard(seed);
      const announced = competitionPresentation(s)!.def;
      // The reference: what the draw-then-roll order gives on a fresh stream at the commit.
      const refDef = drawCompetition("hoh", s.week, beatRng(seed, s), s.compHistory?.hoh ?? [], ctx.expandedComps, ctx.moreComps);
      expect(announced.id, "the announced competition equals the commit-time draw").toBe(refDef.id);
      applyDecision(s, { kind: "comp-round", intent: "compete" }, ctx, beatRng(seed, s));
      expect(s.competition, "the commitment staged the competition").toBeDefined();
      expect(competitionPresentation(s)!.def.id).toBe(announced.id);
      expect(s.compHistory!.hoh.at(-1)).toBe(announced.id);
      expect(s.hohComp, "the held draw is cleared once it is staged").toBeUndefined();
    });
  }

  it("the early draw consumes no randomness from the stream it is given", () => {
    const h = buildHouse(10, 5);
    const s = newLiveSeason(h.active);
    const r = beatRng(5, s);
    let guard = 0;
    while (s.pending?.kind !== "comp-round" && guard++ < 200) advance(s, h.ctx, r);
    const probe = new SeededRandom(123);
    const twin = new SeededRandom(123);
    s.pending = undefined; s.hohComp = undefined; s.competition = undefined; s.compIntent = undefined;
    advance(s, h.ctx, probe); // raises the card again, drawing early
    expect(s.hohComp).toBeTruthy();
    expect(probe.position(), "the early draw did not move the stream").toBe(twin.position());
  });
});

describe("ORW-1257 review fix - the announced competition is the staged competition", () => {
  const commit = (seed: number, s: LiveSeasonState, ctx: SeasonCtx): SeededRandom => {
    const r = beatRng(seed, s);
    applyDecision(s, { kind: "comp-round", intent: "compete" }, ctx, r);
    return r;
  };
  const snapshot = (s: LiveSeasonState) => JSON.stringify({ c: s.competition, h: s.compHistory, a: s.active, p: s.pending });

  for (const seed of [1, 7, 42, 99, 123]) {
    it(`seed ${seed}: nothing changed between card and commitment - identical to the plain draw-then-roll order (competition, result, drops, history, stream)`, () => {
      const a = toApproachCard(seed);
      const b = toApproachCard(seed);
      b.s.hohComp = undefined; // the pre-change engine: no stored competition, draws at the commitment
      const ra = commit(seed, a.s, a.ctx);
      const rb = commit(seed, b.s, b.ctx);
      expect(snapshot(a.s)).toBe(snapshot(b.s));
      expect(ra.position()).toBe(rb.position());
      expect(ra.next()).toBe(rb.next());
    });

    it(`seed ${seed}: the pool setting flipped between the card and the commitment - the staged competition is the announced one, the stream still advances by one draw`, () => {
      const a = toApproachCard(seed);
      const b = toApproachCard(seed);
      const announced = a.s.hohComp!;
      const flipped = { ...a.ctx, expandedComps: true, moreComps: true };
      const ra = commit(seed, a.s, flipped);
      expect(competitionPresentation(a.s)!.def.id).toBe(announced);
      expect(a.s.compHistory!.hoh.at(-1)).toBe(announced);
      // the stream position equals the unflipped commit's (same number of draws)
      const rb = commit(seed, b.s, b.ctx);
      expect(ra.position()).toBe(rb.position());
    });

    it(`seed ${seed}: a save and restore between the card and the commitment keeps the stored competition`, () => {
      const a = toApproachCard(seed);
      const announced = a.s.hohComp!;
      const restored = JSON.parse(JSON.stringify(a.s)) as LiveSeasonState;
      expect(restored.hohComp).toBe(announced);
      commit(seed, restored, { ...a.ctx, expandedComps: true, moreComps: true });
      expect(competitionPresentation(restored)!.def.id).toBe(announced);
    });
  }
});
