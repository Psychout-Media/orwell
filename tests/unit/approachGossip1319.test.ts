import { describe, it, expect, afterEach } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { resolvePending } from "../../features/support/answerPending";
import { newsWorthBringing, BRING, type NewsScene } from "../../src/engine/claimsToPlayer";
import { DESIRE } from "../../src/engine/desireClock";
import type { BeliefClaim } from "../../src/engine/beliefStore";
import { PLAYER, type EntityId } from "../../src/domain/ids";

/**
 * ORW-1319 (TC-6.2): one of a houseguest's own reasons to come to the player is bringing them something they heard, when trust or a stake (an ally, a target, a debt) makes passing it on worth it.
 * Only what the houseguest themself holds can be brought. Roles only.
 */
const holder = "npc:1" as EntityId, other = "npc:2" as EntityId;
const belief = (over: Partial<BeliefClaim> = {}): BeliefClaim => ({ id: "b1", holder, kind: "targets-me", subject: other, value: true, origin: "told", confidence: 0.8, week: 1, ...over });
const scene = (over: Partial<NewsScene> = {}): NewsScene => ({ holder, player: PLAYER, trustInPlayer: 0.5, candor: 0.5, allied: false, owes: false, against: new Set(), known: new Set(), roll: 0, ...over });

describe("what makes news worth bringing (pure)", () => {
  it("a houseguest who holds nothing brings nothing", () => {
    expect(newsWorthBringing([], scene({ trustInPlayer: 1, allied: true, owes: true }))).toBeUndefined();
  });

  it("middling trust with no stake is not enough; high trust, an ally, a debt or a target each are", () => {
    expect(newsWorthBringing([belief()], scene())).toBeUndefined();
    for (const why of [{ trustInPlayer: BRING.trustBar }, { allied: true }, { owes: true }, { against: new Set([other]) }]) {
      expect(newsWorthBringing([belief()], scene(why)), JSON.stringify(Object.keys(why))).toMatchObject({ kind: "going-after", subject: other });
    }
  });

  it("a houseguest who avoids the player brings them nothing, stake or not", () => {
    expect(newsWorthBringing([belief()], scene({ trustInPlayer: BRING.avoidBelow - 0.01, allied: true, owes: true }))).toBeUndefined();
  });

  it("what the player has already heard is not news", () => {
    expect(newsWorthBringing([belief()], scene({ allied: true, known: new Set([`going-after|${other}|${holder}`]) }))).toBeUndefined();
  });

  it("it varies by houseguest: a forthcoming one passes on what a closed one keeps", () => {
    const roll = BRING.base;
    expect(newsWorthBringing([belief()], scene({ allied: true, candor: 1, roll }))).toBeDefined();
    expect(newsWorthBringing([belief()], scene({ allied: true, candor: 0, roll }))).toBeUndefined();
  });
});

type Seam = {
  livingIds(): EntityId[];
  desireApproach(ids: EntityId[]): { npc: EntityId; desire: string; capped?: true; q?: string } | null;
  noteApproach(npc: EntityId, desire?: string, capped?: boolean, q?: string): void;
  claimsToPlayerFor(id: EntityId): { kind: string; subject: string; certainty: string } | undefined;
  rel: { edge(a: EntityId, b: EntityId): { trust: number } };
  disclosureEpoch: number;
  live: { playedGame?: boolean; week: number; dayNumber?: number; hoh?: string; beliefs?: Record<string, BeliefClaim[]>; claims?: { items: Array<{ speaker: string; listener: string; subject: string }> }; desireApproachedAt?: Record<string, number>; approachDay?: { day: number; n: number }; goalApproaches?: Record<string, unknown> };
};

function parked(seed: number): { s: Seam; ids: EntityId[] } {
  GameSessionAdapter.setTimeOfDayEnabled(true);
  const a = new GameSessionRegistry().sandboxFor(`orw1319g-${seed}`).session as GameSessionAdapter;
  a.createCharacter({ playerName: "P", seed });
  a.setPerConversationClockEnabled(true); a.setDesireClockEnabled(true);
  const s = a as unknown as Seam;
  for (let i = 0; i < 600; i++) {
    const v = a.advanceGame();
    if (v.pending) resolvePending(v.pending, (req) => void a.submitDecision(req));
    const st = a.getGameState() as { daySchedule?: { due: boolean }; pending?: unknown };
    if (st.daySchedule && st.daySchedule.due === false && !st.pending && s.live.hoh !== undefined) break;
  }
  s.live.playedGame = true;
  s.live.beliefs = {}; s.live.goalApproaches = {};
  return { s, ids: s.livingIds().filter((i) => i !== PLAYER) };
}
/** Give one houseguest (not the HOH) a thing they heard and full trust in the player; everyone else has just approached, so only the teller is rested. */
function withNews(seed: number): { s: Seam; teller: EntityId; about: EntityId; ids: EntityId[] } | undefined {
  const { s, ids } = parked(seed);
  const now = ((s.live.dayNumber ?? 1) - 1) * 24 + ((s.live as unknown as { nightDepth?: number }).nightDepth ?? 9);
  for (const teller of ids.filter((i) => i !== s.live.hoh)) {
    const about = ids.find((i) => i !== teller)!;
    s.live.beliefs = { [teller]: [belief({ holder: teller, subject: about, week: s.live.week })] };
    s.live.desireApproachedAt = Object.fromEntries(ids.filter((i) => i !== teller).map((i) => [i, now]));
    s.rel.edge(teller, PLAYER).trust = 0.95;
    if (s.desireApproach(ids)?.desire === "gossip") return { s, teller, about, ids };
  }
  return undefined;
}
afterEach(() => GameSessionAdapter.setTimeOfDayEnabled(false));

describe("a houseguest brings the player what they heard (engine)", () => {
  const found = (): NonNullable<ReturnType<typeof withNews>> => {
    for (const seed of [3, 5, 8, 11, 13]) { const f = withNews(seed); if (f) return f; }
    throw new Error("no houseguest came with their news");
  };

  it("they come for it, and what they tell is what they hold, logged as told by them", () => {
    const { s, teller, about, ids } = found();
    const hit = s.desireApproach(ids)!;
    expect(hit.npc).toBe(teller);
    s.noteApproach(hit.npc, hit.desire, hit.capped, hit.q);
    s.disclosureEpoch++;
    const told = s.claimsToPlayerFor(teller);
    expect(told).toMatchObject({ kind: "going-after" });
    expect(s.live.claims!.items.filter((c) => c.listener === PLAYER && c.speaker === teller && c.subject === about)).toHaveLength(1);
    expect(JSON.stringify(told)).not.toMatch(/isTrue|intent|trust|confidence/);
    expect(s.desireApproach(ids)?.desire, "once told it is not brought again").not.toBe("gossip");
  });

  it("nobody who holds nothing ever comes with gossip", () => {
    const { s, ids } = parked(3);
    for (const id of ids) s.rel.edge(id, PLAYER).trust = 0.95;
    expect(s.desireApproach(ids)?.desire).not.toBe("gossip");
  });

  it("past the day's most, the next houseguest is held back rather than shown", () => {
    const { s, ids } = found();
    s.live.approachDay = { day: s.live.dayNumber ?? 1, n: DESIRE.perDay.max };
    expect(s.desireApproach(ids)?.capped).toBe(true);
  });
});
