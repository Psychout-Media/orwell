import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER } from "../../src/domain/ids";

/**
 * ORW-46: "the numbers don't add up". The evictee's closest friend asks the voters how they voted; when more say "I voted to keep them"
 * than the public count allows, the friend works out that some lied. Roles only.
 */
type Seam = {
  live: { playedGame?: boolean; week: number; voteRecord?: unknown; claims?: { items: Array<{ listener: string; speaker: string; object?: string }> }; beliefs?: Record<string, Array<{ kind: string; subject: string }>> };
  rel: { edge(a: string, b: string): { trust: number; affinity: number } };
  talkAboutTheVote(): unknown;
};

function house(seed: number, liking: number) {
  const sb = new GameSessionRegistry().sandboxFor(`ask-around-${seed}-${liking}`);
  sb.session.createCharacter({ playerName: "The Player", seed });
  const s = sb.session as unknown as Seam;
  s.live.playedGame = true;
  const npcs = sb.session.livingIds().filter((id) => id !== PLAYER);
  const [evictee, survivor, friend, ...rest] = npcs as [string, string, string, ...string[]];
  const voters = rest.slice(0, 8);
  s.live.voteRecord = [{ week: s.live.week, evictee, voteOf: Object.fromEntries(voters.map((v, i) => [v, i < 2 ? survivor : evictee])) }]; // two kept, six voted out
  for (const id of npcs) s.rel.edge(id, evictee).affinity = id === friend ? liking : 0.2;
  for (const v of voters) s.rel.edge(friend, v).trust = 0.95;
  s.talkAboutTheVote();
  const keeps = (s.live.claims?.items ?? []).filter((c) => c.listener === friend && c.object === evictee).length;
  const caught = (s.live.beliefs?.[friend] ?? []).filter((b) => b.kind === "lied-to-me").length;
  return { keeps, caught };
}

describe("the evictee's friend asks around (ORW-46)", () => {
  it("when more voters claim a keep than the count has, the friend catches some", () => {
    const runs = Array.from({ length: 12 }, (_, i) => house(i + 1, 0.9));
    const over = runs.filter((r) => r.keeps > 2);
    expect(over.length, "liars push the claims past the two real keeps").toBeGreaterThan(0);
    expect(over.some((r) => r.caught > 0)).toBe(true);
  });
  it("someone who didn't care for the evictee asks nobody", () => {
    for (let seed = 1; seed <= 6; seed++) expect(house(seed, 0.25).keeps).toBeLessThanOrEqual(2);
  });
});
