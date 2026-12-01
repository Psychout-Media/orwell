import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER } from "../../src/domain/ids";
import type { BeliefClaim } from "../../src/engine/beliefStore";
import { plantedBy } from "../../src/engine/beliefStore";
import { keepCredit } from "../../src/engine/voteTalk";

/**
 * ORW-1198: a unanimous count catches every believed "I voted to keep them" at once, and a credit it earned is taken back. This was a played-season search
 * (tests/uat/realPathVoteTalkSteers.test.ts, seven lucky things at one eviction, hints stale after every gameplay merge). Here the house is built at the
 * eviction, the vote record unanimous and the listeners fond of the evictee, and the engine's own vote talk is run over a range of game seeds (milliseconds each),
 * so the random parts (the speaker chooses to tell, it is a lie, it is believed) are found without playing a season. Roles only.
 */
type Impact = { trust?: number; affinity?: number };
type Seam = {
  live: { playedGame?: boolean; week: number; claims?: { seq: number; items: Array<{ id: string; listener: string; speaker: string; subject: string; object?: string; kind: string }> }; beliefs?: Record<string, BeliefClaim[]>; voteRecord?: Array<{ week: number; evictee: string; voteOf: Record<string, string> }> };
  rel: { edge(a: string, b: string): { trust: number; affinity: number } };
  talkAboutTheVote(): Array<{ id: string; listener: string; speaker: string; subject: string; object?: string }>;
};

function unanimousHouse(seed: number) {
  const sb = new GameSessionRegistry().sandboxFor(`votetalk-unanimous-${seed}`);
  sb.session.createCharacter({ playerName: "The Player", seed });
  const s = sb.session as unknown as Seam;
  s.live.playedGame = true;
  const npcs = sb.session.livingIds().filter((id) => id !== PLAYER);
  const evictee = npcs[0]!;
  const voters = npcs.slice(1, 9);
  s.live.voteRecord = [{ week: s.live.week, evictee, voteOf: Object.fromEntries(voters.map((v) => [v, evictee])) }]; // unanimous: no keep votes
  for (const l of npcs) {
    if (l === evictee) continue;
    s.rel.edge(l, evictee).affinity = 0.95; // every listener is fond of the evictee, so a believed keep earns credit
    for (const v of voters) if (v !== l) s.rel.edge(l, v).trust = 0.4; // room to earn credit (a credit is clamped at full trust)
  }
  return { sb, s, evictee, voters };
}

describe("a unanimous count catches every believed keep claim at once (ORW-1198, built directly)", () => {
  it("each believed 'I voted to keep them' is caught with a lied-to-me, and the credit it earned is taken back", () => {
    let proven = 0;
    for (let seed = 1; seed <= 200 && proven < 3; seed++) {
      const { sb, s, evictee, voters } = unanimousHouse(seed);
      const trustBefore = new Map<string, number>();
      for (const l of sb.session.livingIds()) for (const v of voters) if (l !== v) trustBefore.set(`${l}|${v}`, s.rel.edge(l, v).trust);
      const told = s.talkAboutTheVote().filter((c) => c.listener !== PLAYER && c.object === evictee && voters.includes(c.subject));
      for (const c of told) {
        const b = (s.live.beliefs?.[c.listener] ?? []).find((x) => plantedBy(x, c.id)) as (BeliefClaim & { refuted?: boolean; impact?: Impact }) | undefined;
        if (!b) continue; // not believed
        expect(b.refuted, "a claim the count rules out is caught").toBe(true);
        expect((s.live.beliefs![c.listener] as Array<{ kind: string; subject: string }>).some((x) => x.kind === "lied-to-me" && x.subject === c.speaker)).toBe(true);
        const credit = b.impact?.trust ?? 0;
        if (credit > 0) {
          proven++;
          expect(credit, "the credit is the keep credit for that liking").toBeLessThanOrEqual(keepCredit(0.95) + 1e-12);
          expect(s.rel.edge(c.listener, c.speaker).trust, "the credit is taken back").toBeLessThan(trustBefore.get(`${c.listener}|${c.speaker}`)! + credit);
        }
      }
    }
    expect(proven, "some seed tells, lies, is believed and earns a credit that the count then takes back").toBeGreaterThan(0);
  });
});
