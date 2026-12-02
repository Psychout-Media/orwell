import { describe, it, expect } from "vitest";
import {
  FIRST_RETURN, firstImpressionOf, firstReturnOf, firstReturnImpact, firstReturnFavours, type FirstImpression,
} from "../../src/engine/firstImpressionReturn";
import { agendaRoll } from "../../src/engine/agenda";
import { grudgeKey } from "../../src/engine/grudges";
import { playedGame } from "../support/playedGame";
import { firstSeedWhereSync } from "../support/firstSeedWhere";
import { PLAYER, type EntityId } from "../../src/domain/ids";
import type { PresentKnowledgeView } from "../../src/ports/GameSession";

/**
 * ORW-1080 (Ryne 2026-11-26, ruling on ORW-763: build "first impressions that come back"; slice 8.1). A houseguest's first impression of the player, formed at the meeting, is
 * recorded; it comes back later (held, or they had the player wrong), colours how they treat the player, reaches what the narrator is handed, changes only with real
 * events, never cancels a grudge, and the retrospective shows it beside how it ended. Played games only. Built preconditions, no seed hunting. Roles only.
 */

type Edge = { trust: number; affinity: number; threat: number };
type Rec = { took: "warm" | "cool" | "threat" | "overlooked"; warmth: number; threat: number };
interface Inside {
  house: { npcs: { id: EntityId }[] };
  live: {
    dayNumber?: number; week: number; playedGame?: boolean;
    firstImpressions?: Record<string, Rec>;
    firstReturns?: Record<string, { day: number; took: string; held: boolean }>;
    grudges?: Record<string, unknown>;
  };
  gameSeed?: number;
  rel: { edge(a: EntityId, b: EntityId): Edge; peek(a: EntityId, b: EntityId): Edge };
  deepProfiles: Record<string, { dayOnePerception: { trustLean: number; affinityLean: number; threatLean: number } }>;
  livingIds(): EntityId[];
  returnFirstImpression(): void;
  npcVoice(id: EntityId): { dayOneBack?: { firstTook: string; held: boolean; openly: boolean } } | null;
  presentKnowledgeForPrompt(): PresentKnowledgeView[];
  producerVaultDump(): { hiddenStory: { type: string; content: string }[] } | null;
}

describe("the first impression and its verdict (pure)", () => {
  it("a day-one lean amounts to warm, cool, a threat, no threat at all, or no real view", () => {
    expect(firstImpressionOf({ trustLean: 0.4, affinityLean: 0.5, threatLean: -0.1 })).toBe("warm");
    expect(firstImpressionOf({ trustLean: -0.4, affinityLean: -0.4, threatLean: 0.2 })).toBe("cool");
    expect(firstImpressionOf({ trustLean: -0.2, affinityLean: 0, threatLean: 0.4 })).toBe("threat");
    expect(firstImpressionOf({ trustLean: 0, affinityLean: 0, threatLean: -0.4 })).toBe("overlooked");
    expect(firstImpressionOf({ trustLean: 0, affinityLean: 0, threatLean: 0 })).toBeNull();
  });

  it("changes only with real movement since the meeting: held while it stands, wrong only once moved back by a margin, unsettled between", () => {
    const rec: FirstImpression = { took: "warm", warmth: 0.6, threat: 0.1 };
    expect(firstReturnOf(rec, { trust: 0.3, affinity: 0.3, threat: 0.1 })).toEqual({ took: "warm", held: true });
    expect(firstReturnOf(rec, { trust: 0.28, affinity: 0.28, threat: 0.1 })).toBeNull();
    expect(firstReturnOf(rec, { trust: 0.25, affinity: 0.25, threat: 0.1 })).toEqual({ took: "warm", held: false });
    const low: FirstImpression = { took: "overlooked", warmth: 0.5, threat: 0.1 };
    expect(firstReturnOf(low, { trust: 0.25, affinity: 0.25, threat: 0.1 + FIRST_RETURN.wrongBy + 0.01 })).toEqual({ took: "overlooked", held: false });
  });

  it("settles them into how they see the player now, on the impression's own axis", () => {
    expect(firstReturnImpact({ took: "warm", held: true }).trust).toBeGreaterThan(0);
    expect(firstReturnImpact({ took: "cool", held: false }).affinity).toBeGreaterThan(0);
    expect(firstReturnImpact({ took: "cool", held: true }).trust).toBeLessThan(0);
    expect(firstReturnImpact({ took: "overlooked", held: false }).threat).toBeGreaterThan(0);
    expect(firstReturnImpact({ took: "threat", held: true }).trust).toBeUndefined();
    expect(firstReturnFavours({ took: "cool", held: false })).toBe(true);
    expect(firstReturnFavours({ took: "threat", held: false })).toBe(true);
    expect(firstReturnFavours({ took: "warm", held: false })).toBe(false);
  });
});

/** A played game a few turns in (the player has met the house), with the first night on or after `from` that a first impression may come back. */
function metHouse(seed: number) {
  const g = playedGame({ seed });
  for (let i = 0; i < 4; i++) g.turn();
  const x = g.s as unknown as Inside;
  const s = x.gameSeed ?? 0;
  const nightFrom = (from: number): number => { let d = from; while (agendaRoll(s, "first-return", `night:${d}`) >= FIRST_RETURN.chance) d++; return d; };
  const quietFrom = (from: number): number => { let d = from; while (agendaRoll(s, "first-return", `night:${d}`) < FIRST_RETURN.chance) d++; return d; };
  return { g, x, nightFrom, quietFrom };
}

/** A houseguest in the player's room (the player walks to one if none is). */
function presentNpc(s: ReturnType<typeof playedGame>["s"]): EntityId | null {
  for (let i = 0; i < 12; i++) {
    const wa = s.whereabouts();
    if (wa && wa.present.length) return wa.present[0]!.id;
    const dest = wa?.nearby.find((n) => n.present.length)?.room ?? wa?.nearby[0]?.room;
    if (!dest) return null;
    s.movePlayer(dest);
  }
  return s.whereabouts()?.present[0]?.id ?? null;
}

describe("recorded at the meeting", () => {
  it("each houseguest with a real day-one view has it recorded once, with their read of the player then, and the record never moves", () => {
    const { g, x } = metHouse(2);
    const book = x.live.firstImpressions;
    expect(book, "recorded when a person starts playing").toBeDefined();
    for (const n of x.house.npcs) {
      const took = firstImpressionOf(x.deepProfiles[n.id]!.dayOnePerception);
      if (took) expect(book![n.id]!.took).toBe(took); else expect(book![n.id]).toBeUndefined();
    }
    expect(Object.keys(book!).length).toBeGreaterThan(0);
    expect(book).not.toHaveProperty(PLAYER);
    const before = JSON.parse(JSON.stringify(book));
    for (let i = 0; i < 20; i++) g.turn();
    expect(x.live.firstImpressions).toEqual(before);
  }, 300_000);
});

describe("it comes back, colours how they treat the player, and reaches the narrator", () => {
  it("built: a houseguest the player won over after a cool first impression has it come back as wrong, warms a little more, and may tell the player", () => {
    const { x, nightFrom } = metHouse(3);
    const living = x.livingIds().filter((id) => id !== PLAYER);
    const a = living[0]!;
    // The built moment: a cool first impression at the meeting, and the player has since won them over (their view of the player moved up well past the margin).
    x.live.firstImpressions = { [a]: { took: "cool", warmth: 0.3, threat: 0.1 } };
    x.live.firstReturns = {};
    const e = x.rel.edge(a, PLAYER); e.trust = 0.5; e.affinity = 0.5;
    const day = nightFrom(FIRST_RETURN.fromDay);
    x.live.dayNumber = day;
    x.returnFirstImpression();
    expect(x.live.firstReturns![a]).toEqual({ day: day + 1, took: "cool", held: false });
    expect(x.rel.peek(a, PLAYER).trust + x.rel.peek(a, PLAYER).affinity, "the settle reaches their view (what every decision reads)").toBeGreaterThan(1.0);
    x.live.dayNumber = day;
    expect(x.npcVoice(a)?.dayOneBack, "not until the morning after").toBeUndefined();
    x.live.dayNumber = day + 1;
    const back = x.npcVoice(a)!.dayOneBack!;
    expect(back).toEqual({ firstTook: "cool", held: false, openly: true });
    expect(Object.keys(back).sort()).toEqual(["firstTook", "held", "openly"]);
    x.live.dayNumber = day + 1 + FIRST_RETURN.voicedDays;
    expect(x.npcVoice(a)?.dayOneBack, "brought up for a short while only").toBeUndefined();
    // Once each: it never comes back to them again.
    x.live.dayNumber = nightFrom(day + 1);
    x.returnFirstImpression();
    expect(x.live.firstReturns![a]!.day).toBe(day + 1);
  }, 300_000);

  it("the narrator's per-houseguest block carries it as words: what they took the player for and that they had them wrong, never a number", () => {
    const { g, x, nightFrom } = metHouse(3);
    const a = presentNpc(g.s);
    expect(a, "a houseguest is in the room with the player").not.toBeNull();
    x.live.firstImpressions = { [a!]: { took: "overlooked", warmth: 0.5, threat: 0.05 } };
    x.live.firstReturns = {};
    x.rel.edge(a!, PLAYER).threat = 0.4;
    const day = nightFrom(FIRST_RETURN.fromDay);
    x.live.dayNumber = day;
    x.returnFirstImpression();
    x.live.dayNumber = day + 1;
    const block = x.presentKnowledgeForPrompt().find((p) => p.id === a!);
    expect(block?.dayOneBack).toMatchObject({ firstTook: "overlooked", held: false });
    const prompt = g.s.getMomentPrompt({}).systemPrompt;
    const line = prompt.split("\n").find((l) => l.includes("first impression come back:"));
    expect(line, "the narrator is handed it").toBeDefined();
    expect(line).toContain("no threat, out early");
    expect(line).toContain("they had the player wrong");
    expect(line!.slice(line!.indexOf("first impression come back"))).not.toMatch(/\d/);
  }, 300_000);
});

describe("played games only, from day 10, at most one a night, and only when real events have settled it", () => {
  it("nothing before day 10, nothing on a quiet night, nothing for an unsettled read, and one at most on a night it can", () => {
    const { x, nightFrom, quietFrom } = metHouse(4);
    const living = x.livingIds().filter((id) => id !== PLAYER);
    const [a, b, c] = living as [EntityId, EntityId, EntityId];
    const now = (id: EntityId) => { const e = x.rel.peek(id, PLAYER); return { warmth: e.trust + e.affinity, threat: e.threat }; };
    // a and b held (their view stands where it was); c is unsettled (moved back a little, not past the margin).
    x.live.firstImpressions = {
      [a]: { took: "warm", ...now(a) },
      [b]: { took: "threat", ...now(b) },
      [c]: { took: "warm", warmth: now(c).warmth + FIRST_RETURN.wrongBy / 2, threat: now(c).threat },
    };
    x.live.firstReturns = {};
    const early = nightFrom(1);
    expect(early, "a night before day 10 on which one could come back").toBeLessThan(FIRST_RETURN.fromDay);
    x.live.dayNumber = early;
    x.returnFirstImpression();
    expect(Object.keys(x.live.firstReturns!)).toHaveLength(0);
    x.live.dayNumber = quietFrom(FIRST_RETURN.fromDay);
    x.returnFirstImpression();
    expect(Object.keys(x.live.firstReturns!)).toHaveLength(0);
    x.live.dayNumber = nightFrom(FIRST_RETURN.fromDay);
    x.returnFirstImpression();
    expect(Object.keys(x.live.firstReturns!)).toHaveLength(1);
    expect(x.live.firstReturns).not.toHaveProperty(c);
  }, 300_000);
});

describe("a grudge is not cancelled", () => {
  it("a first impression proved wrong in the player's favour is still voiced, but does not warm a houseguest who holds a grudge against the player", () => {
    const { x, nightFrom } = metHouse(5);
    const a = x.livingIds().filter((id) => id !== PLAYER)[0]!;
    x.live.firstImpressions = { [a]: { took: "cool", warmth: 0.3, threat: 0.1 } };
    x.live.firstReturns = {};
    const e = x.rel.edge(a, PLAYER); e.trust = 0.5; e.affinity = 0.5;
    const day = nightFrom(FIRST_RETURN.fromDay);
    x.live.dayNumber = day;
    x.live.grudges = { ...(x.live.grudges ?? {}), [grudgeKey(a, PLAYER)]: { kind: "vote-against", week: x.live.week, day, severity: 0.5, peak: 0.5, eased: 0, refKey: "test" } };
    const before = { ...x.rel.peek(a, PLAYER) };
    x.returnFirstImpression();
    expect(x.live.firstReturns![a]).toMatchObject({ took: "cool", held: false });
    expect(x.rel.peek(a, PLAYER)).toEqual(before);
  }, 300_000);
});

describe("the retrospective shows each first impression beside how it ended", () => {
  it("a recorded first impression's row in the hidden story says how it ended", () => {
    const { x } = metHouse(2);
    const book = x.live.firstImpressions!;
    const a = Object.keys(book)[0]! as EntityId;
    book[a] = { ...book[a]!, took: "cool", warmth: 0.2 };
    const e = x.rel.edge(a, PLAYER); e.trust = 0.5; e.affinity = 0.5;
    const rows = x.producerVaultDump()!.hiddenStory.filter((r) => r.type === "Hidden side");
    expect(rows.some((r) => r.content.includes("day-one read of you") && r.content.includes("by the end, they had you wrong"))).toBe(true);
  }, 300_000);
});

describe("in a played season", () => {
  it("first impressions come back on their own after day 10, once each, and reach what the houseguest says", () => {
    // ORW-880 / ORW-1198: the seed is scanned (seed 1 first, the one this was found on), never re-pinned: a gameplay change moves which season gets there (ORW-979/980 moved seed 1's).
    const { at: x } = firstSeedWhereSync((seed, sandbox) => {
      const g = playedGame({ seed, user: sandbox });
      const x = g.s as unknown as Inside;
      let voiced = false;
      g.playUntil(() => {
        for (const [id, r] of Object.entries(x.live?.firstReturns ?? {})) {
          expect(r.day).toBeGreaterThan(FIRST_RETURN.fromDay);
          const v = x.npcVoice(id as EntityId)?.dayOneBack;
          if (v) { voiced = true; expect(v.firstTook).toBe(r.took); expect(v.held).toBe(r.held); }
        }
        return voiced;
      }, 6000, "a first impression coming back and being voiced");
      return x;
    }, { from: 1, to: 12, hint: 1, sandbox: (seed) => `wf-${seed}`, what: "a first impression coming back and being voiced" });
    const all = Object.keys(x.live.firstReturns ?? {});
    expect(all).not.toContain(PLAYER);
    for (const id of all) expect(x.live.firstImpressions![id], "only a recorded first impression comes back").toBeDefined();
  }, 600_000);
});
