import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER } from "../../src/domain/ids";
import { HOUSE_LIFE } from "../../src/engine/houseLifeConstants";

/** ORW-1708: the get-them-out wedge reads how close the target is to their friends AS THE SCHEMER READS IT (scenes they were in or watched, what they were told), never the target's hidden affinities. Roles only. */
type Seam = {
  live: { playedGame?: boolean; active: string[]; pending?: unknown };
  rel: { applyImpactDirected(h: string, o: string, i: Record<string, number>, rng: { next(): number }): void; edge(a: string, b: string): { affinity: number } };
  closestBondBelieved(schemer: string, target: string): number;
  record?: { events(): unknown[] };
};
const flat = { next: () => 0.5 };
function house(seed: number) {
  const sb = new GameSessionRegistry().sandboxFor(`wedge-${seed}-${Math.random()}`);
  sb.session.createCharacter({ playerName: "The Player", archetype: "floater", seed });
  sb.session.advanceGame(); sb.session.advanceGame();
  const g = sb.session as unknown as Seam;
  g.live.playedGame = true; g.live.pending = undefined;
  const [schemer, target, friend] = g.live.active.filter((i) => i !== PLAYER) as [string, string, string];
  g.live.active = [PLAYER, schemer, target, friend];
  return { g, schemer, target, friend };
}
const bonding = (g: Seam, a: string, b: string, watchers: string[]) => {
  const scenes = [0, 1, 2, 3].map((k) => ({ id: `bs${k}`, ts: k, type: "bonding", initiator: a, witnessSet: [a, b], hidden: true, content: "", houseLife: { seenBy: watchers } }));
  g.record = { events: () => scenes };
};

describe("ORW-1708 - the wedge reads the believed bond", () => {
  it("a bond only the target's hidden edges hold is not one the schemer acts on", () => {
    const { g, schemer, target, friend } = house(41);
    for (let i = 0; i < 6; i++) g.rel.applyImpactDirected(target, friend, { trust: 0.3, affinity: 0.3 }, flat);
    expect(g.rel.edge(target, friend).affinity).toBeGreaterThanOrEqual(HOUSE_LIFE.closeBond); // the old read would wedge
    g.record = { events: () => [] }; // the schemer saw nothing between them
    expect(g.closestBondBelieved(schemer, target)).toBeLessThan(HOUSE_LIFE.closeBond);
  });
  it("a bond the schemer watched is one they wedge, whatever the hidden edge says", () => {
    const { g, schemer, target, friend } = house(42);
    expect(g.rel.edge(target, friend).affinity).toBeLessThan(HOUSE_LIFE.closeBond);
    const none = (g.record = { events: () => [] }, g.closestBondBelieved(schemer, target));
    bonding(g, target, friend, [schemer]);
    const seen = g.closestBondBelieved(schemer, target);
    expect(seen).toBeGreaterThan(none);
    expect(seen).toBeGreaterThanOrEqual(HOUSE_LIFE.closeBond);
  });
  it("a scene the schemer did not watch changes nothing", () => {
    const { g, schemer, target, friend } = house(43);
    g.record = { events: () => [] };
    const none = g.closestBondBelieved(schemer, target);
    bonding(g, target, friend, []);
    expect(g.closestBondBelieved(schemer, target)).toBe(none);
  });
});
