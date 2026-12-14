import { describe, it, expect } from "vitest";
import { generateDiversityLayer } from "../../src/engine/diversity";
import type { ProposedIdentityFacets } from "../../src/engine/diversity";
import { startNewGame } from "../../src/engine/characterFactory";

/** ORW-906: the layer counts the recognized non-straight orientation proposals and how many did not stand as proposed. Counts only; roles only. */
const NPCS = (seed: number) => startNewGame({ seed, playerName: "The Player" }).npcs;

describe("orientation proposals are counted, never named (ORW-906)", () => {
  it("no proposal: zero and zero", () => {
    const layer = generateDiversityLayer(5, NPCS(5), {});
    expect(layer.orientationProposals).toEqual({ proposed: 0, relabelled: 0 });
  });

  it("every proposal is counted, the relabelled are a subset, and the count carries no word or id", () => {
    const npcs = NPCS(7);
    const proposed: Record<string, ProposedIdentityFacets> = {};
    for (const n of npcs) proposed[n.id] = { orientation: "bisexual" } as ProposedIdentityFacets;
    const layer = generateDiversityLayer(7, npcs, proposed);
    const c = layer.orientationProposals!;
    expect(c.proposed).toBe(npcs.length);
    expect(c.relabelled).toBeGreaterThanOrEqual(0);
    expect(c.relabelled).toBeLessThanOrEqual(c.proposed);
    expect(Object.keys(c).sort()).toEqual(["proposed", "relabelled"]);
    expect(Object.values(c).every((v) => typeof v === "number")).toBe(true);
  });

  it("a straight proposal is not a queer proposal", () => {
    const npcs = NPCS(9);
    const proposed: Record<string, ProposedIdentityFacets> = {};
    for (const n of npcs) proposed[n.id] = { orientation: "straight" } as ProposedIdentityFacets;
    expect(generateDiversityLayer(9, npcs, proposed).orientationProposals!.proposed).toBe(0);
  });
});
