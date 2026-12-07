import { describe, it, expect } from "vitest";
import {
  FIRST_RETURN, PEER_FIRST, peerTemperament, formPeerImpressions, firstReturnOf, type FirstImpression,
} from "../../src/engine/firstImpressionReturn";
import { agendaRoll } from "../../src/engine/agenda";
import { grudgeKey } from "../../src/engine/grudges";
import { playedGame } from "../support/playedGame";
import { firstSeedWhereSync } from "../support/firstSeedWhere";
import { PLAYER, type EntityId } from "../../src/domain/ids";

/**
 * ORW-1367 (Ryne 2026-12-06: "yes"): houseguests form first impressions of EACH OTHER, and later behaviour confirms or overturns them. Behaviour varies by houseguest.
 * Hidden state: it moves what the holder thinks (every decision reads that), and unseals only in the post-season look back. Played games only. Roles only.
 */

type Edge = { trust: number; affinity: number; threat: number };
interface Inside {
  house: { npcs: { id: EntityId }[] };
  live: {
    dayNumber?: number; week: number; playedGame?: boolean;
    peerImpressions?: Record<string, Record<string, FirstImpression>>;
    peerReturns?: Record<string, { day: number; took: string; held: boolean }>;
    grudges?: Record<string, unknown>;
  };
  gameSeed?: number;
  seededRels: { ties: { a: EntityId; b: EntityId }[] };
  rel: { edge(a: EntityId, b: EntityId): Edge; peek(a: EntityId, b: EntityId): Edge };
  livingIds(): EntityId[];
  recordPeerImpressions(): void;
  returnPeerImpression(): void;
  producerVaultDump(): { hiddenStory: { type: string; content: string }[] } | null;
}

const BASE = { trust: 0.3, affinity: 0.3, threat: 0.2 };

describe("formed per houseguest (pure)", () => {
  const holders = Array.from({ length: 40 }, (_, i) => `npc:${i}`);

  it("how many people they size up, how stubborn they are and how often it comes back to them differ by houseguest, and are fixed per game", () => {
    const t = holders.map((h) => peerTemperament(7, h));
    expect(new Set(t.map((x) => x.keeps)).size).toBeGreaterThan(2);
    expect(new Set(t.map((x) => x.wrongBy)).size).toBeGreaterThan(10);
    expect(new Set(t.map((x) => x.recall)).size).toBeGreaterThan(10);
    for (const x of t) { expect(x.keeps).toBeGreaterThanOrEqual(0); expect(x.keeps).toBeLessThanOrEqual(PEER_FIRST.maxKept); expect(x.wrongBy).toBeGreaterThan(0); }
    expect(peerTemperament(7, "npc:1")).toEqual(peerTemperament(7, "npc:1"));
  });

  it("keeps only real views, no more than their own number, and records where their read stood", () => {
    const reads = [
      { target: "warm-one", trust: 0.42, affinity: 0.42, threat: 0.2 },
      { target: "cool-one", trust: 0.18, affinity: 0.18, threat: 0.2 },
      { target: "big-one", trust: 0.3, affinity: 0.3, threat: 0.6 },
      { target: "nobody", trust: 0.3, affinity: 0.3, threat: 0.2 },
    ];
    const holder = holders.find((h) => peerTemperament(7, h).keeps === PEER_FIRST.maxKept)!;
    const book = formPeerImpressions(7, holder, reads, BASE, 0.15);
    expect(book["warm-one"]).toEqual({ took: "warm", warmth: 0.84, threat: 0.2 });
    expect(book["cool-one"]!.took).toBe("cool");
    expect(book["big-one"]!.took).toBe("threat");
    expect(book).not.toHaveProperty("nobody");
    const none = holders.find((h) => peerTemperament(7, h).keeps === 0)!;
    expect(formPeerImpressions(7, none, reads, BASE, 0.15)).toEqual({});
    const one = holders.find((h) => peerTemperament(7, h).keeps === 1)!;
    expect(Object.keys(formPeerImpressions(7, one, reads, BASE, 0.15))).toHaveLength(1);
  });

  it("a stubborn houseguest needs more movement than a quick one before admitting they were wrong", () => {
    const rec: FirstImpression = { took: "warm", warmth: 0.6, threat: 0.1 };
    const now = { trust: 0.25, affinity: 0.25, threat: 0.1 };
    expect(firstReturnOf(rec, now, 0.05)).toEqual({ took: "warm", held: false });
    expect(firstReturnOf(rec, now, 0.2)).toBeNull();
  });
});

/** A played game a few turns in, with helpers for nights an impression can come back to `holder`. */
function metHouse(seed: number) {
  const g = playedGame({ seed });
  for (let i = 0; i < 4; i++) g.turn();
  const x = g.s as unknown as Inside;
  const s = x.gameSeed ?? 0;
  const open = (d: number) => agendaRoll(s, "peer-return", `night:${d}`) < FIRST_RETURN.chance;
  const nightFrom = (from: number, holder: EntityId): number => {
    let d = from;
    while (!open(d) || agendaRoll(s, holder, `peer-recall:${d}`) >= peerTemperament(s, holder).recall) d++;
    return d;
  };
  const living = x.livingIds().filter((id) => id !== PLAYER);
  return { g, x, seed: s, nightFrom, living };
}

/** A cool first impression `a` has of `b` that `b` has since overturned. */
function overturned(x: Inside, a: EntityId, b: EntityId) {
  x.live.peerImpressions = { [a]: { [b]: { took: "cool", warmth: 0.3, threat: 0.1 } } };
  x.live.peerReturns = {};
  const e = x.rel.edge(a, b); e.trust = 0.5; e.affinity = 0.5;
}

describe("recorded at the meeting", () => {
  it("houseguests hold impressions of each other, of differing number, never of the player or a pre-show tie, and the record never moves", () => {
    const { g, x } = metHouse(2);
    const book = x.live.peerImpressions!;
    expect(book, "recorded when a person starts playing").toBeDefined();
    const sizes = x.house.npcs.map((n) => Object.keys(book[n.id] ?? {}).length);
    expect(sizes.reduce((a, b) => a + b, 0)).toBeGreaterThan(0);
    expect(new Set(sizes).size, "varies by houseguest").toBeGreaterThan(1);
    expect(book).not.toHaveProperty(PLAYER);
    for (const [a, of] of Object.entries(book)) {
      expect(of).not.toHaveProperty(PLAYER);
      expect(of).not.toHaveProperty(a);
      for (const t of x.seededRels.ties) { if (t.a === a) expect(of).not.toHaveProperty(t.b); if (t.b === a) expect(of).not.toHaveProperty(t.a); }
    }
    const before = JSON.parse(JSON.stringify(book));
    for (let i = 0; i < 20; i++) g.turn();
    expect(x.live.peerImpressions).toEqual(before);
    const restored = playedGame({ seed: 2, user: "peer-restored", from: g.s.snapshot() });
    expect((restored.s as unknown as Inside).live.peerImpressions).toEqual(before);
  }, 300_000);

  it("a season already under way gains none", () => {
    const { x } = metHouse(2);
    delete x.live.peerImpressions;
    x.live.dayNumber = PEER_FIRST.formByDay + 1;
    x.recordPeerImpressions();
    expect(x.live.peerImpressions).toBeUndefined();
  }, 300_000);
});

describe("later behaviour confirms or overturns it", () => {
  it("built: overturned, the holder warms a little more; once only for that pair", () => {
    const { x, nightFrom, living } = metHouse(3);
    const [a, b] = living as [EntityId, EntityId];
    overturned(x, a, b);
    const day = nightFrom(FIRST_RETURN.fromDay, a);
    x.live.dayNumber = day;
    x.returnPeerImpression();
    expect(x.live.peerReturns![`${a}>${b}`]).toEqual({ day, took: "cool", held: false });
    const after = { ...x.rel.peek(a, b) };
    expect(after.trust + after.affinity, "the settle reaches what they think of them").toBeGreaterThan(1.0);
    x.live.dayNumber = nightFrom(day + 1, a);
    x.returnPeerImpression();
    expect(x.rel.peek(a, b)).toEqual(after);
  }, 300_000);

  it("built: confirmed, a threat read hardens", () => {
    const { x, nightFrom, living } = metHouse(3);
    const [a, b] = living as [EntityId, EntityId];
    x.live.peerImpressions = { [a]: { [b]: { took: "threat", warmth: 0.5, threat: 0.2 } } };
    x.live.peerReturns = {};
    x.rel.edge(a, b).threat = 0.5;
    x.live.dayNumber = nightFrom(FIRST_RETURN.fromDay, a);
    x.returnPeerImpression();
    expect(x.live.peerReturns![`${a}>${b}`]).toMatchObject({ took: "threat", held: true });
    expect(x.rel.peek(a, b).threat).toBeGreaterThan(0.5);
  }, 300_000);

  it("nothing before day 10, and nothing where their view has not moved at all", () => {
    const { x, nightFrom, living } = metHouse(4);
    const [a, b] = living as [EntityId, EntityId];
    overturned(x, a, b);
    const early = nightFrom(1, a);
    if (early < FIRST_RETURN.fromDay) { x.live.dayNumber = early; x.returnPeerImpression(); expect(x.live.peerReturns).toEqual({}); }
    const e = x.rel.peek(a, b);
    x.live.peerImpressions = { [a]: { [b]: { took: "warm", warmth: e.trust + e.affinity, threat: e.threat } } };
    x.live.dayNumber = nightFrom(FIRST_RETURN.fromDay, a);
    x.returnPeerImpression();
    expect(x.live.peerReturns).toEqual({});
  }, 300_000);

  it("a grudge is not softened by it", () => {
    const { x, nightFrom, living } = metHouse(5);
    const [a, b] = living as [EntityId, EntityId];
    overturned(x, a, b);
    const day = nightFrom(FIRST_RETURN.fromDay, a);
    x.live.dayNumber = day;
    x.live.grudges = { ...(x.live.grudges ?? {}), [grudgeKey(a, b)]: { kind: "vote-against", week: x.live.week, day, severity: 0.5, peak: 0.5, eased: 0, refKey: "test" } };
    const before = { ...x.rel.peek(a, b) };
    x.returnPeerImpression();
    expect(x.live.peerReturns![`${a}>${b}`]).toMatchObject({ held: false });
    expect(x.rel.peek(a, b)).toEqual(before);
  }, 300_000);

  it("stays hidden during play and unseals in the look back", () => {
    const { g, x, nightFrom, living } = metHouse(3);
    const [a, b] = living as [EntityId, EntityId];
    overturned(x, a, b);
    x.live.dayNumber = nightFrom(FIRST_RETURN.fromDay, a);
    x.returnPeerImpression();
    x.live.dayNumber!++;
    expect(g.s.getMomentPrompt({}).systemPrompt).not.toContain("first impression of");
    expect(JSON.stringify(g.s.getGameState())).not.toContain("peerImpressions");
    const rows = x.producerVaultDump()!.hiddenStory.map((r) => r.content);
    expect(rows.filter((r) => r.includes("first impression of") && r.includes("they had them wrong"))).toHaveLength(1);
  }, 300_000);
});

describe("in a played season", () => {
  it("impressions between houseguests come back on their own after day 10", () => {
    const { at: x } = firstSeedWhereSync((seed, sandbox) => {
      const g = playedGame({ seed, user: sandbox });
      const x = g.s as unknown as Inside;
      g.playUntil(() => Object.keys(x.live?.peerReturns ?? {}).length >= 2, 6000, "two peer impressions coming back");
      return x;
    }, { from: 1, to: 12, hint: 1, sandbox: (seed) => `pi-${seed}`, what: "two peer impressions coming back" });
    for (const [key, r] of Object.entries(x.live.peerReturns!)) {
      const [a, b] = key.split(">") as [EntityId, EntityId];
      expect(r.day).toBeGreaterThanOrEqual(FIRST_RETURN.fromDay);
      expect(x.live.peerImpressions![a]![b]!.took).toBe(r.took);
    }
  }, 600_000);
});
