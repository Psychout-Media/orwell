import { describe, it, expect } from "vitest";
import { generateDiversityLayer } from "../../src/engine/diversity";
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

  it("a gay or lesbian word that does not fit the gender presentation is counted unfit, whatever the roll did to it", () => {
    const npcs = NPCS(11);
    const gender = generateDiversityLayer(11, npcs, {});
    const proposed: Record<string, ProposedIdentityFacets> = {};
    for (const n of npcs) proposed[n.id] = { orientation: gender.public[n.id]!.genderPresentation === "woman" ? "gay" : "lesbian" } as ProposedIdentityFacets; // the wrong word for a woman / for everyone else
    const c = generateDiversityLayer(11, npcs, proposed).orientationProposals!;
    expect(c.proposed).toBe(npcs.length);
    expect(c.unfit).toBeGreaterThan(0);
    expect(c.unfit).toBeLessThanOrEqual(c.proposed);
  });

  it("a straight proposal is not a queer proposal", () => {
    const npcs = NPCS(9);
    const proposed: Record<string, ProposedIdentityFacets> = {};
    for (const n of npcs) proposed[n.id] = { orientation: "straight" } as ProposedIdentityFacets;
    expect(generateDiversityLayer(9, npcs, proposed).orientationProposals!.proposed).toBe(0);
  });
});
