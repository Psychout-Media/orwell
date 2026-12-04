import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { allianceOfferLine } from "../../src/engine/allianceOffer";

/** ORW-1474: a houseguest's pitch to the player reads as an offer, never as a membership already given. Roles only. */
describe("ORW-1474: the alliance pitch line is an offer", () => {
  it("names the pitcher, the player and the alliance, says pitches and joining, and never 'lets ... in'", () => {
    const line = allianceOfferLine("Role A", "Role P", "The Role Alliance");
    expect(line).toBe('Role A pitches Role P on joining the alliance "The Role Alliance"');
    expect(line).not.toMatch(/\blets\b|\bin on\b/);
  });
  it("the engine emits that line for the alliance-pitch event (the recap shows it as written), and the old wording is gone", () => {
    const src = readFileSync("src/adapters/engine/GameSessionAdapter.ts", "utf8");
    expect(src).toMatch(/allianceOfferLine\([^)]*\)[^;]*"alliance-pitch"/);
    expect(src).not.toMatch(/lets \$\{this\.nameOf\(PLAYER\)\} in on the alliance/);
  });
});
