import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import type { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { PLAYER } from "../../src/domain/ids";
import type { EntityId } from "../../src/domain/ids";
import { resolvePending } from "../../features/support/answerPending";
import { isOrdinaryTalk, isPrivateTalk, walkInSlipChance, WALK_IN_ORDINARY_RATE, type WalkInReaction } from "../../src/engine/walkIn";

/**
 * ORW-473 on Ryne's ruling of 2026-11-17 (option b): "people can try to play it off but they also might give themselves away". (1) A walk-in also fires on an ordinary private two-person talk at a seeded rate, so a walk-in alone
 * never proves a strategic talk. (2) When the talk WAS strategic the pair tries to play it off, and the chance someone gives themselves away follows the person (candor, closeness), engine-decided and seeded, never a fixed tell;
 * an innocent pair has nothing to hide. The view carries a manner flag only, never the talk's content. Roles only.
 */
type Ev = { id: string; ts: number; type: string; initiator: string; witnessSet: string[]; hidden: boolean; content: string; houseLife?: Record<string, unknown> };
type Hack = { presence: Map<EntityId, string>; awakeNow: () => Set<EntityId> | null; live: { playedGame?: boolean }; agendaCharacterOf: (id: EntityId) => unknown; rel: { edge: (a: EntityId, b: EntityId) => { affinity: number } }; walkIn: unknown; walkInDone: string[] };
type View = { with: Array<{ id: string }>; reactions: Array<{ id: string; line: string; slipped?: true; slip?: string }> };
const SECRET = "SECRET-TALK-CONTENT";

function stage(seed: number) {
  const s = new GameSessionRegistry().sandboxFor(`walkin473-${seed}`).session as GameSessionAdapter;
  s.createCharacter({ playerName: "P", seed });
  for (let i = 0; i < 400 && (s.whereabouts()?.houseEvent || s.getGameState().phase === "premiere"); i++) { const v = s.advanceGame(); if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req)); }
  const npcs = s.livingIds().filter((id) => id !== PLAYER);
  const [A, B] = [npcs[0]!, npcs[1]!];
  const h = s as unknown as Hack;
  h.live.playedGame = true;
  const base = (s as unknown as { record: { events: () => Ev[]; hidden: unknown } }).record;
  const seats = (): Array<[EntityId, string]> => [[PLAYER, "backyard"], [A, "kitchen"], [B, "kitchen"], ...npcs.slice(2).map((id): [EntityId, string] => [id, "bedroom-c"])];
  h.awakeNow = () => new Set<EntityId>([PLAYER, A, B]);
  /** One trial: a fresh hidden talk (its own event id and stretch), the player outside, then in. Returns the view or undefined. */
  const trial = (k: number, action: string, sheet: { arch: { archetype: string; strategyStyle: string }; ap: number; ao: number }): View | undefined => {
    h.presence = new Map(seats());
    h.walkIn = null; h.walkInDone = [];
    h.agendaCharacterOf = () => sheet.arch;
    h.rel = { edge: (_a: EntityId, o: EntityId) => ({ affinity: o === PLAYER ? sheet.ap : sheet.ao }) };
    const talk: Ev = { id: `offscreen:talk:${action}:${k}`, ts: 1, type: "talk", initiator: A, witnessSet: [A, B], hidden: true, content: SECRET, houseLife: { action, place: "kitchen", manner: "low", truthful: true, stretch: k, at: s.inGameAbsHour() } };
    s.setRecordProviders({ events: () => [...base.events(), talk] as never, hidden: base.hidden as never });
    s.movePlayer("kitchen");
    const w = s.getGameState().walkedIn as View | undefined;
    s.movePlayer("backyard");
    return w;
  };
  return { s, A, B, trial };
}
const CANDID = { arch: { archetype: "hothead", strategyStyle: "emotional" }, ap: 0.3, ao: 0.9 }; // open by nature, tied up with the other, not warm to the player: plays it off, slips often
const SECRETIVE = { arch: { archetype: "villain", strategyStyle: "strategic" }, ap: 0.3, ao: 0.1 }; // closed, loosely tied: plays it off, rarely slips

describe("ORW-473 (Ryne 2026-11-17, option b): ordinary talks are walked in on, and a strategic pair may slip", () => {
  it("an ordinary spoken talk with a partner is ordinary; a strategic one, a silent one and a solo one are not", () => {
    for (const a of ["comfort", "debrief", "homesick-talk", "bed-talk", "tell-stories", "flirt", "cheer"]) expect(isOrdinaryTalk(a), a).toBe(true);
    for (const a of ["pitch", "gossip", "frame", "cook", "nap", "lie-low", "talk-to-cameras"]) expect(isOrdinaryTalk(a), a).toBe(false);
    for (const a of ["pitch", "gossip", "frame"]) expect(isPrivateTalk(a), a).toBe(true);
  });

  it("the slip chance follows the person: none for one who pulls the player in, more for a candid and close one, bounded, and it never sees the kind of talk", () => {
    const sheet = (candor: number, ao: number) => ({ candor, affinityToPlayer: 0.5, affinityToOther: ao });
    for (const r of ["goes-quiet", "carries-on-guarded", "moves-the-talk"] as WalkInReaction[]) {
      expect(walkInSlipChance(sheet(0.9, 0.9), r)).toBeGreaterThan(walkInSlipChance(sheet(0.1, 0.1), r));
      expect(walkInSlipChance(sheet(0.9, 0.2), r)).toBeGreaterThan(walkInSlipChance(sheet(0.1, 0.2), r));
      expect(walkInSlipChance(sheet(0.5, 0.9), r)).toBeGreaterThan(walkInSlipChance(sheet(0.5, 0.1), r));
      expect(walkInSlipChance(sheet(1, 1), r)).toBeLessThanOrEqual(0.8);
      expect(walkInSlipChance(sheet(0, 0), r)).toBeGreaterThan(0);
    }
    expect(walkInSlipChance(sheet(1, 1), "pulls-the-player-in")).toBe(0);
    expect(walkInSlipChance.length).toBe(2); // (sheet, reaction): no argument for the talk's kind
  });

  it("an ordinary talk is walked in on at about the seeded rate, and nobody on it ever slips", () => {
    const { trial } = stage(5);
    let walked = 0; const N = 80;
    for (let k = 0; k < N; k++) {
      const w = trial(k, "comfort", CANDID);
      if (w) { walked++; for (const r of w.reactions) expect(r.slipped, "an innocent pair has nothing to give away").toBeUndefined(); }
    }
    expect(walked / N).toBeGreaterThan(WALK_IN_ORDINARY_RATE - 0.2);
    expect(walked / N).toBeLessThan(WALK_IN_ORDINARY_RATE + 0.2);
  });

  it("a strategic talk is always walked in on; a candid pair slips more often than a secretive one, some never do, and no view carries the talk", () => {
    const { trial } = stage(5);
    const rate = (sheet: typeof CANDID) => {
      let slips = 0, seen = 0;
      for (let k = 0; k < 80; k++) {
        const w = trial(k, "pitch", sheet);
        expect(w, "a strategic talk is always walked in on").toBeDefined();
        const blob = JSON.stringify(w);
        expect(blob).not.toContain(SECRET);
        expect(blob).not.toMatch(/pitch|strategy|\d\.\d/i);
        for (const r of w!.reactions) { seen++; if (r.slipped) { slips++; expect(r.slip, "a slip says how to voice it, as a manner").toMatch(/never say what the talk was about/); } else expect(r.slip).toBeUndefined(); }
      }
      return slips / seen;
    };
    const candid = rate(CANDID), secretive = rate(SECRETIVE);
    expect(candid).toBeGreaterThan(secretive);
    expect(candid).toBeGreaterThan(0.05);
    expect(candid).toBeLessThan(0.95);
    expect(secretive).toBeLessThan(0.5);
  });

  it("the same game and the same talk give the same walk-in, slip or not (seeded, no rng)", () => {
    const a = stage(5), b = stage(5);
    for (let k = 0; k < 20; k++) expect(JSON.stringify(a.trial(k, "pitch", CANDID))).toBe(JSON.stringify(b.trial(k, "pitch", CANDID)));
    for (let k = 0; k < 20; k++) expect(JSON.stringify(a.trial(k, "comfort", CANDID))).toBe(JSON.stringify(b.trial(k, "comfort", CANDID)));
  });
});
