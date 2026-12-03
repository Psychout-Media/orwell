import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER, type EntityId } from "../../src/domain/ids";
import type { BeliefClaim } from "../../src/engine/beliefStore";
import type { Deal } from "../../src/domain/deal";

/**
 * ORW-686 (the victim recorded from the real event), the SECRET-BALLOT case, rebuilt on a CONSTRUCTED state (ORW-1401/ORW-1396: the played scan for a season where the player breaks a deal at the secret ballot and the
 * bystander hears the told rumor moved with every gameplay change and cost about 3 minutes). The deal is made and the player's eviction vote against its partner goes through the engine's own binding-action reconcile
 * (`vote-evict`, which seals the ballot); a houseguest then tells the room what they believe about the player (the real `recordInteraction` with `heardAboutMe`). A rumor with no public betrayal behind it names no victim,
 * and the told rumor still costs a bystander a small bounded distrust, folded by the week's claim fold. The deal is made and the house seated by hand; the break, the rumor and the fold are the engine's own. Roles only.
 */
type Seam = {
  live: { playedGame?: boolean; week: number; beliefs?: Record<string, BeliefClaim[]>; eviction?: unknown };
  deals: { make(parties: [string, string], kind: string, terms: string, madeEventId?: string, madeWeek?: number): Deal };
  reconcileDeals(a: { actor: string; kind: string; targets: string[] }): void;
  noteTargetsMeClaims(h: string): void;
  rel: { edge(a: string, b: string): { trust: number } };
  presence: Map<string, string>;
  presenceZone: Map<string, string>;
};
const rumorsOf = (s: Seam, holder: string): BeliefClaim[] => (s.live.beliefs?.[holder] ?? []).filter((c) => c.kind === "heard-rumor" && c.nature === "betrayal" && c.origin === "told");

describe("a deal the player broke at the secret ballot names no victim (constructed)", () => {
  it("the betrayed never learned who broke it, so the rumor stays victim-less, and the told rumor still costs a bystander a small bounded distrust", () => {
    let proved = 0;
    for (let seed = 1; seed <= 8 && !proved; seed++) {
      const sb = new GameSessionRegistry().sandboxFor(`orw686-secret-${seed}`);
      sb.session.createCharacter({ playerName: "The Player", seed });
      sb.session.advanceGame(); sb.session.advanceGame();
      sb.session.setHeardAboutMeEnabled(true);
      const s = sb.session as unknown as Seam;
      s.live.playedGame = true;
      const [v, o, t] = sb.session.livingIds().filter((id) => id !== PLAYER) as [EntityId, EntityId, EntityId];
      const deal = s.deals.make([PLAYER, v], "safety", "a safety deal", undefined, s.live.week) as Deal & { secretVote?: boolean };
      s.live.eviction = { voteOf: { [PLAYER]: v } }; // the staged ballot as it stands when the player's vote is cast: the engine seals a break only against a vote it holds
      s.reconcileDeals({ actor: PLAYER, kind: "vote-evict", targets: [v] }); // the real break: the player votes out the one they promised safety, in the secret ballot
      expect(deal.status).toBe("broken");
      expect(deal.brokenBy).toBe(PLAYER);
      expect(deal.secretVote, "the break was the player's secret ballot").toBe(true);
      s.presence = new Map<string, string>([[PLAYER, "backyard"], [v, "backyard"], [o, "backyard"], [t, "backyard"]]);
      s.presenceZone = new Map<string, string>([[PLAYER, "patio"], [v, "patio"], [o, "patio"], [t, "patio"]]); // one earshot zone (ORW-1167)
      sb.commands.recordInteraction({ initiator: PLAYER, witnessSet: [PLAYER, t, v, o], content: "one houseguest tells the others what they believe about the player", kind: "gossip", heardAboutMe: { nature: "betrayal", from: t } } as never);
      const toO = rumorsOf(s, o).find((c) => c.subject === PLAYER);
      if (!toO) continue; // whether a told rumor lands is the house's call (ORW-920); a mishearing is not this case
      for (const h of [v, o]) for (const c of rumorsOf(s, h)) expect(c.object, "no victim from a ballot the betrayed never saw").toBeUndefined();
      const before = s.rel.edge(o, PLAYER).trust;
      s.noteTargetsMeClaims(o); // the week's claim fold the commit runs: a told rumor with no victim takes its bounded distrust, once
      const drop = before - s.rel.edge(o, PLAYER).trust;
      expect(drop, "a bystander distrusts the betrayer").toBeGreaterThan(0);
      expect(drop).toBeLessThan(0.1);
      proved++;
    }
    expect(proved, "a seed where the bystander heard the told rumor").toBeGreaterThan(0);
  });
});
