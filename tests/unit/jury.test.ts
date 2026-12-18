import { describe, it, expect } from "vitest";
import { juryLean, mannerLeanOf, castJuryVote, tallyJuryVote, runFinale, JURY_WEIGHTS, appealEffect, bestAppeal, finalePerformance, FINALE_APPEALS } from "../../src/engine/jury";
import { SeededRandom } from "../../src/adapters/random/SeededRandom";
import { npc } from "../../src/domain/ids";

const A = npc(20);
const B = npc(21);
const neutral = { trust: 0.5, affinity: 0.5, threat: 0.2 };

function voteRateForA(leanA: number, leanB: number, perfA = 0.5, perfB = 0.5, runs = 400): number {
  let a = 0;
  for (let s = 1; s <= runs; s++) {
    const v = castJuryVote([A, B], (f) => (f === A ? leanA : leanB), (f) => (f === A ? perfA : perfB), new SeededRandom(s));
    if (v === A) a++;
  }
  return a / runs;
}

describe("0014 — jury management drives the lean", () => {
  it("blindsided/betrayed/disrespected lowers the lean; respected raises it", () => {
    const base = juryLean(neutral, {});
    expect(juryLean(neutral, { respected: true })).toBeGreaterThan(base);
    expect(juryLean(neutral, { blindsided: true })).toBeLessThan(base);
    expect(juryLean(neutral, { betrayed: true })).toBeLessThan(juryLean(neutral, { blindsided: true }));
    expect(juryLean(neutral, { disrespected: true })).toBeLessThan(base);
  });

  it("a blindsided juror is less likely to vote for that finalist (vs respected)", () => {
    const respected = voteRateForA(juryLean(neutral, { respected: true }), juryLean(neutral, {}));
    const blindsided = voteRateForA(juryLean(neutral, { blindsided: true }), juryLean(neutral, {}));
    expect(blindsided).toBeLessThan(respected);
  });
});

describe("0014 — jury management dominates; finale sways the margin", () => {
  it("a strongly-managed finalist wins the clear majority of runs", () => {
    // A has strong jury relationships; B weak. A should win a strong majority.
    const leanA = juryLean({ trust: 0.85, affinity: 0.85, threat: 0.1 }, { respected: true });
    const leanB = juryLean({ trust: 0.35, affinity: 0.35, threat: 0.4 }, {});
    expect(voteRateForA(leanA, leanB)).toBeGreaterThan(0.85);
  });

  it("a strong finale rarely overturns a clear lead", () => {
    // A holds a clear lead; B brings the best possible finale, A the worst. A still wins almost always.
    const leanA = juryLean({ trust: 0.85, affinity: 0.85, threat: 0.1 }, { respected: true });
    const leanB = juryLean({ trust: 0.35, affinity: 0.35, threat: 0.4 }, {});
    expect(voteRateForA(leanA, leanB, 0.0, 1.0)).toBeGreaterThan(0.85);
  });

  it("the finale does sway close jurors (both outcomes occur)", () => {
    // Near-tied leans: the finale flips the result depending on performance + seed.
    const lean = juryLean(neutral, {});
    const aFavoured = voteRateForA(lean, lean, 1.0, 0.0);
    const bFavoured = voteRateForA(lean, lean, 0.0, 1.0);
    expect(aFavoured).toBeGreaterThan(bFavoured);
    expect(aFavoured).toBeGreaterThan(0.5);
    expect(bFavoured).toBeLessThan(0.5);
  });
});

describe("0014 — engine-decided tally with last-juror tie-break", () => {
  const jurors = [npc(1), npc(2), npc(3)];
  const evictionOrder = [npc(1), npc(2), npc(3)]; // npc(3) last-evicted

  it("most votes wins", () => {
    // All jurors lean A.
    const winner = tallyJuryVote(jurors, [A, B], () => 0, () => 0.5, evictionOrder, new SeededRandom(1),
      { relationship: 1, manner: 1, finale: 0, gameRespect: 0, reliability: 0 });
    // finale weight 0 + equal leans → deterministic A (>= tie goes to finalists[0]).
    expect(winner).toBe(A);
  });

  it("a 1-1-1 split tie resolves via the last-evicted juror", () => {
    // Make each juror's lean deterministic: npc(1)->A, npc(2)->B, npc(3)->A (last juror) => A wins 2-1.
    const leanOf = (j: string, f: string): number => {
      if (j === npc(1)) return f === A ? 1 : 0;
      if (j === npc(2)) return f === B ? 1 : 0;
      return f === A ? 1 : 0; // npc(3), last-evicted
    };
    const w = { relationship: 1, manner: 1, finale: 0, gameRespect: 0, reliability: 0 };
    expect(tallyJuryVote(jurors, [A, B], leanOf, () => 0, evictionOrder, new SeededRandom(1), w)).toBe(A);

    // Now a real 1-1 tie with two jurors; last-evicted (npc(2)) leans B → B wins.
    const two = [npc(1), npc(2)];
    const leanTie = (j: string, f: string): number => (j === npc(1) ? (f === A ? 1 : 0) : (f === B ? 1 : 0));
    expect(tallyJuryVote(two, [A, B], leanTie, () => 0, [npc(1), npc(2)], new SeededRandom(1), w)).toBe(B);
  });

  it("the tally is engine-deterministic and independent of any voicing", () => {
    const leanOf = (_j: string, f: string): number => (f === A ? 0.9 : 0.2);
    const a = tallyJuryVote(jurors, [A, B], leanOf, () => 0.5, evictionOrder, new SeededRandom(7));
    const b = tallyJuryVote(jurors, [A, B], leanOf, () => 0.5, evictionOrder, new SeededRandom(7));
    expect(a).toBe(b); // same seed + inputs → same winner; narration plays no part
  });
});

describe("0014 — Final 2 choreography", () => {
  it("one statement per finalist, EACH juror questions BOTH finalists, one-at-a-time reveal", () => {
    const jury = [npc(1), npc(2), npc(3), npc(4), npc(5), npc(6), npc(7), npc(8), npc(9)];
    const script = runFinale([A, B], jury);
    expect(script.statements).toEqual([A, B]);
    // 18 Q&A: every juror questions both finalists, so no (finalist, juror) pair is left unanswered (A6).
    expect(script.questions).toHaveLength(jury.length * 2);
    for (const j of jury) {
      const asked = script.questions.filter((q) => q.juror === j).map((q) => q.finalist).sort();
      expect(asked).toEqual([A, B].sort());
    }
    expect(script.revealOrder).toEqual(jury);
  });
});

describe("0037 — engine-legible finale appeals (anti-sycophancy)", () => {
  it("every appeal scores within [0,1] for any juror state", () => {
    for (const a of FINALE_APPEALS) {
      for (const manner of [{}, { betrayed: true }, { blindsided: true }, { respected: true }]) {
        for (const affinity of [0, 0.5, 1]) {
          const e = appealEffect(a, { trust: 0.5, affinity, threat: 0.3 }, manner);
          expect(e).toBeGreaterThanOrEqual(0);
          expect(e).toBeLessThanOrEqual(1);
        }
      }
    }
  });

  it("mend lands on a grievance and is wasted without one", () => {
    expect(appealEffect("mend", neutral, { betrayed: true })).toBeGreaterThan(appealEffect("mend", neutral, {}));
    expect(appealEffect("mend", neutral, { blindsided: true })).toBeGreaterThan(0.6);
  });

  it("connect scales with affinity; own-game backfires on the betrayed", () => {
    expect(appealEffect("connect", { trust: 0.5, affinity: 0.9, threat: 0.2 }, {}))
      .toBeGreaterThan(appealEffect("connect", { trust: 0.5, affinity: 0.1, threat: 0.2 }, {}));
    expect(appealEffect("own-game", neutral, { betrayed: true })).toBeLessThan(appealEffect("own-game", neutral, {}));
  });

  it("bestAppeal is a deterministic argmax that picks mend for a grievance juror", () => {
    expect(bestAppeal(neutral, { betrayed: true })).toBe("mend");
    // Stable across calls (pure).
    expect(bestAppeal({ trust: 0.5, affinity: 0.95, threat: 0.1 }, {}))
      .toBe(bestAppeal({ trust: 0.5, affinity: 0.95, threat: 0.1 }, {}));
  });

  it("the finale sway is BOUNDED: a perfect finale cannot overturn a clear relationship lead", () => {
    // B holds a clear accumulated lead; A plays a perfect finale, B a weak one.
    const leanA = juryLean(neutral, {});
    const leanB = juryLean(neutral, {}) + 1.0; // clear lead for B
    const perfA = 1.0, perfB = 0.0;
    let aWins = 0;
    for (let s = 1; s <= 400; s++) {
      const v = castJuryVote([A, B], (f) => (f === A ? leanA : leanB), (f) => (f === A ? perfA : perfB), new SeededRandom(s));
      if (v === A) aWins++;
    }
    // finale weight (0.3) is far below a 1.0 lead → A's perfect finale never flips it.
    expect(aWins).toBe(0);
  });

  it("the finale DOES sway a close juror", () => {
    const lean = juryLean(neutral, {});
    let aWins = 0;
    for (let s = 1; s <= 400; s++) {
      const v = castJuryVote([A, B], () => lean, (f) => (f === A ? 1.0 : 0.0), new SeededRandom(s));
      if (v === A) aWins++;
    }
    // Even split on relationship + A's strong finale → A wins clearly more than half.
    expect(aWins).toBeGreaterThan(260);
  });

  it("finalePerformance averages appeal qualities", () => {
    const parts = FINALE_APPEALS.map((a) => ({ quality: appealEffect(a, neutral, { betrayed: true }) }));
    const p = finalePerformance(parts);
    expect(p).toBeGreaterThan(0);
    expect(p).toBeLessThanOrEqual(1);
  });
});

// ── gameRespect (D4/E33 ruling 2026-06-11) ─────────────────────────────────────
import { gameRespectTerm, keptDealCount } from "../../src/engine/jury";
import { resumeOf } from "../../src/engine/liveSeason";
import { GAME_RESPECT } from "../../src/engine/juryConstants";
import { MANNER_LEAN } from "../../src/engine/juryConstants";

describe("gameRespectTerm — the jury weighs who actually played", () => {
  it("splits the pair's resume share, signed and bounded", () => {
    expect(gameRespectTerm(0, 0)).toBe(0);            // neither played: neutral
    expect(gameRespectTerm(4, 0)).toBeCloseTo(1 / 3);   // a clear lead over a blank resume
    expect(gameRespectTerm(0, 4)).toBeCloseTo(-1 / 3);  // the goat
    expect(gameRespectTerm(2, 2)).toBe(0);              // even resumes: neutral
    expect(gameRespectTerm(3, 1)).toBeCloseTo(1 / 6);   // bounded in (−0.5, 0.5)
    expect(Math.abs(gameRespectTerm(500, 0))).toBeLessThan(0.5);
  });
  it("ORW-1694: the size of the gap matters; one win over nothing is a small lean, not the same as eight", () => {
    expect(gameRespectTerm(1, 0)).toBeGreaterThan(0);
    expect(gameRespectTerm(1, 0)).toBeLessThan(gameRespectTerm(2, 0));
    expect(gameRespectTerm(2, 0)).toBeLessThan(gameRespectTerm(8, 0));
    expect(gameRespectTerm(1, 0)).toBeLessThan(gameRespectTerm(6, 1)); // a five-win gap beats a one-win gap
  });
  it("ORW-1694: a kept deal counts half a win, capped, and none without the provider", () => {
    const s = { resume: { a: 2 } } as unknown as Parameters<typeof resumeOf>[0];
    const ctx = (n: number) => ({ movesOf: () => n }) as unknown as Parameters<typeof resumeOf>[1];
    expect(resumeOf(s, {} as never, "a" as never)).toBe(2);
    expect(resumeOf(s, ctx(2), "a" as never)).toBe(3);
    expect(resumeOf(s, ctx(40), "a" as never)).toBe(2 + GAME_RESPECT.moveCredit * GAME_RESPECT.moveCap);
  });
  it("ORW-1694: a 1-0 resume gap is clearly smaller than a 4-0 gap", () => {
    expect(gameRespectTerm(1, 0)).toBeLessThan(gameRespectTerm(4, 0) * 0.6); // half the lean (it was identical before)
  });
  it("ORW-1694: with two thin resumes (1-0), the finalist with the better bonds takes the vote", () => {
    const close = { trust: 0.5, affinity: 0.5, threat: 0.2 };
    const warm = { trust: 0.8, affinity: 0.8, threat: 0.2 };
    const lean = (rel: typeof close, own: number, other: number): number =>
      juryLean(rel, {}) + JURY_WEIGHTS.gameRespect * gameRespectTerm(own, other);
    const withBonds = lean(warm, 0, 1); // better bonds, the one-win-lighter resume
    const withResume = lean(close, 1, 0);
    expect(withBonds).toBeGreaterThan(withResume);
    expect(voteRateForA(withBonds, withResume)).toBeGreaterThan(0.5);
  });
  it("ORW-1694: kept deals count, broken/open ones do not, and credit stops at the cap", () => {
    const d = (status: string, parties: string[]) => ({ status, parties });
    const deals = [d("kept", ["a", "b"]), d("kept", ["a", "c"]), d("broken", ["a", "b"]), d("active", ["a", "c"]), d("kept", ["b", "c"])];
    expect(keptDealCount(deals, "a")).toBe(2);
    expect(keptDealCount(deals, "b")).toBe(2);
    expect(keptDealCount([d("broken", ["a"]), d("broken", ["a"])], "a")).toBe(0);
    const s = { resume: {} } as unknown as Parameters<typeof resumeOf>[0];
    const credit = (n: number) => resumeOf(s, { movesOf: () => n } as never, "a" as never);
    expect(credit(3)).toBe(1.5);
    expect(credit(4)).toBe(2);
    expect(credit(5)).toBe(2); // stops counting at 4
    expect(credit(keptDealCount([d("broken", ["a"]), d("broken", ["a"])], "a"))).toBe(0);
  });
  it("a wronged jury can still outvote the resume (bitterness stays possible)", () => {
    // A full betrayal manner (MANNER_LEAN.betrayed × JURY_WEIGHTS.manner) must outweigh the
    // maximum gameRespect split (±0.5 × JURY_WEIGHTS.gameRespect). Bound to the constants so this
    // property holds across retunes — incl. the 2026-06-20 gameRespect 0.9→0.7 calibration drop,
    // which only widens the margin (gameRespect is now the THIRD-largest term, below manner).
    const fullBetrayal = Math.abs(MANNER_LEAN.betrayed) * JURY_WEIGHTS.manner;
    const maxRespectSplit = 0.5 * JURY_WEIGHTS.gameRespect;
    expect(fullBetrayal).toBeGreaterThan(maxRespectSplit);
  });
});

describe("SOC-NEW-1/5 — the manner read is dynamic, and a warm goodbye cannot launder a betrayal", () => {
  // The falsifier from the audit: a juror who TRUSTED a finalist (0.7) and was voted out by them,
  // then sent a warm goodbye, used to read at the ADDITIVE betrayed(-0.6)+respected(+0.4)=-0.2 — a
  // costless warm tone laundering ~40% of the betrayal. The dynamic model forbids it.
  const betrayedTrust07 = mannerLeanOf({ betrayed: true, intensity: 0.73 }); // graded for trust 0.7

  it("a warm goodbye SOFTENS a betrayal toward, but never across, zero (no laundering)", () => {
    const laundered = mannerLeanOf({ betrayed: true, intensity: 0.73, goodbye: "warm" });
    expect(laundered).toBeLessThan(0);                 // still a grievance, not flipped positive
    expect(laundered).toBeGreaterThan(betrayedTrust07); // softened (toward zero), as a goodbye should
    expect(laundered).toBeLessThan(-0.25);             // and NOT the old additive launder (~-0.2)
    // The softened lean stays below a respected clean cut — a betrayal+goodbye never reads as respect.
    expect(laundered).toBeLessThan(mannerLeanOf({ respected: true, intensity: 1 }));
  });

  it("betrayal severity is DYNAMIC: a deeply-trusted betrayal stings more than a marginal one", () => {
    const deep = mannerLeanOf({ betrayed: true, intensity: 1 });    // trust ≈ 1.0
    const marginal = mannerLeanOf({ betrayed: true, intensity: 0.55 }); // just over the threshold
    expect(deep).toBeLessThan(marginal); // more negative
    expect(marginal).toBeLessThan(0);    // still a real grievance — never trivialized to neutral
  });

  it("SOC-NEW-5: cutting a floater nobody feared reads ~neutral; a feared rival earns real respect", () => {
    const floater = mannerLeanOf({ respected: true, intensity: 0.17 }); // threat ≈ 0.5
    const rival = mannerLeanOf({ respected: true, intensity: 0.83 });   // threat ≈ 0.9
    expect(Math.abs(floater)).toBeLessThan(0.1);   // no longer a flat +0.4 lift for an unremarkable cut
    expect(rival).toBeGreaterThan(floater + 0.15); // a respected threat is genuinely rewarded
  });

  it("a grievance takes PRECEDENCE: a respected flag co-set with a betrayal is dropped, never summed", () => {
    // Defends against the legacy additive shape even if both flags somehow co-occur on a manner.
    expect(mannerLeanOf({ betrayed: true, respected: true })).toBe(mannerLeanOf({ betrayed: true }));
  });

  it("a cold send-off stings and is itself a mendable grievance", () => {
    expect(mannerLeanOf({ goodbye: "cold" })).toBeLessThan(0);
    expect(appealEffect("mend", { trust: 0.5, affinity: 0.4, threat: 0.3 }, { goodbye: "cold" }))
      .toBeGreaterThan(appealEffect("mend", { trust: 0.5, affinity: 0.4, threat: 0.3 }, {}));
  });
});
