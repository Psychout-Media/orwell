import { describe, it, expect } from "vitest";
import { generateDiversityLayer, fitProposedOrientation } from "../../src/engine/diversity";
import { canBeDrawnTo } from "../../src/engine/attraction";
import type { ProposedIdentityFacets } from "../../src/engine/diversity";
import { startNewGame } from "../../src/engine/characterFactory";

/** ORW-906: the layer counts the recognized non-straight orientation proposals and how many did not stand as proposed. Counts only; roles only. */
const NPCS = (seed: number) => startNewGame({ seed, playerName: "The Player" }).npcs;

describe("orientation proposals are counted, never named (ORW-906)", () => {
  it("no proposal: zero and zero", () => {
    const layer = generateDiversityLayer(5, NPCS(5), {});
    expect(layer.orientationProposals).toEqual({ proposed: 0, unfit: 0, rateRefused: 0 });
  });

  it("every proposal is counted, the relabelled are a subset, and the count carries no word or id", () => {
    const npcs = NPCS(7);
    const proposed: Record<string, ProposedIdentityFacets> = {};
    for (const n of npcs) proposed[n.id] = { orientation: "bisexual" } as ProposedIdentityFacets;
    const layer = generateDiversityLayer(7, npcs, proposed);
    const c = layer.orientationProposals!;
    expect(c.proposed).toBe(npcs.length);
    expect(c.unfit + c.rateRefused).toBeLessThanOrEqual(c.proposed);
    expect(c.rateRefused).toBeGreaterThan(0); // under real rates most proposals are refused by the roll
    expect(Object.keys(c).sort()).toEqual(["proposed", "rateRefused", "unfit"]);
    expect(Object.values(c).every((v) => typeof v === "number")).toBe(true);
  });

  it("unfit counts only true contradictions: lesbian on a man or a nonbinary houseguest, never gay on a woman", () => {
    const npcs = NPCS(11);
    const gender = generateDiversityLayer(11, npcs, {});
    for (const [word, contradicts] of [["lesbian", (g: string) => g !== "woman"], ["gay", (g: string) => g === "nonbinary"]] as const) {
      const proposed: Record<string, ProposedIdentityFacets> = {};
      for (const n of npcs) proposed[n.id] = { orientation: word } as ProposedIdentityFacets;
      const c = generateDiversityLayer(11, npcs, proposed).orientationProposals!;
      expect(c.proposed).toBe(npcs.length);
      expect(c.unfit).toBe(npcs.filter((n) => contradicts(gender.public[n.id]!.genderPresentation)).length);
    }
  });

  it("a lesbian man is fitted to gay, and a gay woman stays gay and is drawn to women", () => {
    expect(fitProposedOrientation("lesbian", "man")).toBe("gay");
    expect(fitProposedOrientation("gay", "woman")).toBe("gay");
    expect(fitProposedOrientation("lesbian", "woman")).toBe("lesbian");
    expect(fitProposedOrientation("gay", "man")).toBe("gay");
    expect(fitProposedOrientation("gay", "nonbinary")).toBe("queer");
    expect(fitProposedOrientation("lesbian", "nonbinary")).toBe("queer");
    expect(fitProposedOrientation("bisexual", "man")).toBe("bisexual");
    expect(canBeDrawnTo("gay", "woman", "woman")).toBe(true);
    expect(canBeDrawnTo("gay", "woman", "man")).toBe(false);
  });

  it("a straight proposal is not a queer proposal", () => {
    const npcs = NPCS(9);
    const proposed: Record<string, ProposedIdentityFacets> = {};
    for (const n of npcs) proposed[n.id] = { orientation: "straight" } as ProposedIdentityFacets;
    expect(generateDiversityLayer(9, npcs, proposed).orientationProposals!.proposed).toBe(0);
  });
});
