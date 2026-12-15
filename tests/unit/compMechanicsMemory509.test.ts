import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { SeededRandom } from "../../src/adapters/random/SeededRandom";
import { COMPETITION_LIBRARY, COMPETITION_LIBRARY_PLUS, COMPETITION_LIBRARY_MORE, drawCompetition } from "../../src/engine/competitionLibrary";
import type { AdvanceView, GameSession } from "../../src/ports/GameSession";

/**
 * ORW-509 (competition mechanics, the last world list the card's acceptance names as still dealt): a season remembers the
 * mechanics it drew and the next season's draw CONTINUES the rolling shuffle from them, so it opens on the mechanics the last
 * season never played. Memory is an explicit input (a confirmed restart carries it, like the alliance names and themes); with
 * none the draw is byte-identical. Played through the adapter: two whole seasons on the live config. Roles only, no names.
 */

const poolSize = (phase: "hoh" | "veto"): number => [...COMPETITION_LIBRARY, ...COMPETITION_LIBRARY_PLUS, ...COMPETITION_LIBRARY_MORE].filter((d) => d.phase === phase).length;

function resolveLegally(s: Pick<GameSession, "submitDecision">, p: NonNullable<AdvanceView["pending"]>): void {
  if (p.kind === "nominations") s.submitDecision({ kind: "nominations", choice: [p.options[0]!.id, p.options[1]!.id] });
  else if (p.kind === "veto-decision") s.submitDecision({ kind: "veto-decision", use: false });
  else if (p.kind === "replacement") s.submitDecision({ kind: "replacement", replacement: p.options[0]!.id });
  else if (p.kind === "comp-round") s.submitDecision({ kind: "comp-round", intent: "compete" });
  else if (p.kind === "comp-intent") s.submitDecision({ kind: "comp-intent", intent: "compete" });
  else if (p.kind === "houseguests-choice") s.submitDecision({ kind: "houseguests-choice", vote: p.options[0]!.id });
  else if (p.kind === "goodbye-message") s.submitDecision({ kind: "goodbye-message", vote: p.options[0]!.id });
  else if (p.kind === "finale-statement") s.submitDecision({ kind: "finale-statement", statement: "x" });
  else if (p.kind === "finale-answer") s.submitDecision({ kind: "finale-answer", appeal: p.appeals![0]! });
  else if (p.options?.[0]) s.submitDecision({ kind: p.kind, vote: p.options[0].id, replacement: p.options[0].id } as never);
}

type Hist = { hoh: string[]; veto: string[] };
function playOut(s: GameSession & { snapshot(): { live?: { compHistory?: Hist } | null } }): Hist {
  for (let i = 0; i < 2000; i++) {
    const a = s.advanceGame();
    if (a.pending) resolveLegally(s, a.pending);
    if (a.finished) break;
  }
  const h = s.snapshot().live?.compHistory;
  return { hoh: [...(h?.hoh ?? [])], veto: [...(h?.veto ?? [])] };
}
const share = (prev: readonly string[], next: readonly string[]): number => { const a = new Set(prev); const b = [...new Set(next)]; return b.filter((x) => a.has(x)).length / Math.max(1, b.length); };

describe("ORW-509 competition mechanics: the draw continues across seasons (pure draw)", () => {
  const season = (seed: number, prior: string[] = []): string[] => {
    const rng = new SeededRandom(seed); const hist: string[] = [];
    for (let w = 1; w <= 14; w++) hist.push(drawCompetition("hoh", w, rng, hist, true, true, prior).id);
    return hist;
  };
  it("with no memory the draw is byte-identical to the six-argument call", () => {
    for (const seed of [1, 2, 3, 4]) {
      const rng = new SeededRandom(seed); const hist: string[] = [];
      for (let w = 1; w <= 14; w++) hist.push(drawCompetition("hoh", w, rng, hist, true, true).id);
      expect(season(seed, [])).toEqual(hist);
    }
  });
  it("the base pool ignores memory (byte-identical)", () => {
    const run = (prior: string[]): string[] => { const rng = new SeededRandom(9); const h: string[] = []; for (let w = 1; w <= 14; w++) h.push(drawCompetition("hoh", w, rng, h, false, false, prior).id); return h; };
    expect(run(COMPETITION_LIBRARY.map((d) => d.id))).toEqual(run([]));
  });
  it("a season opens on the mechanics last season never drew, and shares far less with it", () => {
    let withMem = 0, without = 0;
    for (const seed of [11, 12, 13, 14, 15, 16]) {
      const last = season(seed);
      const unused = poolSize("hoh") - new Set(last).size;
      const next = season(seed + 100, last);
      for (const id of next.slice(0, unused)) expect(last).not.toContain(id);
      withMem += share(last, next); without += share(last, season(seed + 100));
    }
    expect(withMem / 6).toBeLessThan(0.3);
    expect(without / 6).toBeGreaterThan(withMem / 6 + 0.2);
  });
});

describe("ORW-509 competition mechanics: a played season hands its mechanics to the next (live adapter)", () => {
  it("a confirmed restart carries the season's draws, and the next played season opens on unplayed mechanics", () => {
    const reg = new GameSessionRegistry();
    const user = "mech-mem";
    reg.sandboxFor(user).session.createCharacter({ playerName: "The Player", seed: 41 });
    const first = playOut(reg.sandboxFor(user).session as never);
    expect(first.hoh.length).toBeGreaterThan(8);

    reg.sandboxFor(user).session.createCharacter({ playerName: "The Player", seed: 42, confirmRestart: true });
    const s2 = reg.sandboxFor(user).session as unknown as { snapshot(): { worldAvoid?: { compMechanics?: string[] } } };
    const carried = s2.snapshot().worldAvoid?.compMechanics ?? [];
    for (const id of [...first.hoh, ...first.veto]) expect(carried).toContain(id);

    const second = playOut(reg.sandboxFor(user).session as never);
    const unusedHoh = poolSize("hoh") - new Set(first.hoh).size;
    for (const id of second.hoh.slice(0, unusedHoh)) expect(first.hoh, "the new season opens on mechanics the last one never drew").not.toContain(id);

    // The same seed with no memory (a fresh install) for comparison: memory lowers the share with the previous season.
    const fresh = new GameSessionRegistry();
    fresh.sandboxFor("mech-fresh").session.createCharacter({ playerName: "The Player", seed: 42 });
    const noMem = playOut(fresh.sandboxFor("mech-fresh").session as never);
    expect(share(first.hoh, second.hoh)).toBeLessThan(share(first.hoh, noMem.hoh));
  }, 120_000);
});
