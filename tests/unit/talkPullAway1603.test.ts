import { describe, it, expect } from "vitest";
import { partnerGoesWith, pullsPartnerAway } from "../../src/engine/talkWalkIn";

describe("ORW-1603 pure rules", () => {
  const worried = { bondToPartner: 0.85, threatFromPlayer: 0.8, affinityToPlayer: 0.4, boldness: 0.6 };
  it("needs both a bond and a worry about the talk", () => {
    expect(pullsPartnerAway(worried)).toBe(true);
    expect(pullsPartnerAway({ ...worried, bondToPartner: 0.25 })).toBe(false);
    expect(pullsPartnerAway({ ...worried, threatFromPlayer: 0.4, affinityToPlayer: 0.7 })).toBe(false);
  });
  it("a timid one with a mild bond and mild worry does not", () => {
    expect(pullsPartnerAway({ bondToPartner: 0.6, threatFromPlayer: 0.6, affinityToPlayer: 0.5, boldness: 0.15 })).toBe(false);
  });
  it("the partner with the stronger bond to the player stays; the one closer to the asker goes", () => {
    expect(partnerGoesWith({ toPuller: 0.4, toPlayer: 0.8 })).toBe(false);
    expect(partnerGoesWith({ toPuller: 0.8, toPlayer: 0.4 })).toBe(true);
    expect(partnerGoesWith({ toPuller: 0.55, toPlayer: 0.55 })).toBe(false); // the talk under way tips a tie to staying
  });
  it("slice 3: the player's words asking them to stay tip a close case to staying, bounded: a partner far closer to the asker still goes", () => {
    expect(partnerGoesWith({ toPuller: 0.7, toPlayer: 0.55 })).toBe(true);
    expect(partnerGoesWith({ toPuller: 0.7, toPlayer: 0.55, askedToStay: true })).toBe(false);
    expect(partnerGoesWith({ toPuller: 0.95, toPlayer: 0.4, askedToStay: true })).toBe(true);
    expect(partnerGoesWith({ toPuller: 0.55, toPlayer: 0.55, askedToStay: true })).toBe(false); // ties still stay
  });
});
