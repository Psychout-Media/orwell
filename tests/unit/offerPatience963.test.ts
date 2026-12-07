import { describe, it, expect } from "vitest";
import { offerStance, chasesUnansweredOffer, type OfferStanceInput } from "../../src/engine/pitchPatience";
import { playedGame, type PlayedGame } from "../support/playedGame";
import { PLAYER, type EntityId } from "../../src/domain/ids";

/** ORW-963 item 3 (coordinator call 2026-12-06): an unanswered deal offer or vote pitch has no fixed expiry; the offerer, the stakes and the calendar decide. Roles only. */
const base: OfferStanceInput = { daysOpen: 0, patienceDays: 4, scope: "season", weekPassed: false, seasonOver: false, onTheLine: false, chases: false, chased: false };

describe("what an offerer does with an unanswered offer", () => {
  it("the calendar is the ceiling: a week's promise dies with its week, any offer with the season", () => {
    expect(offerStance({ ...base, scope: "week", weekPassed: true, patienceDays: 9 })).toBe("passed");
    expect(offerStance({ ...base, scope: "season", weekPassed: true })).toBe("wait");
    expect(offerStance({ ...base, seasonOver: true, onTheLine: true })).toBe("passed");
  });
  it("patience withdraws it, but not while the offerer's own place is on the line", () => {
    expect(offerStance({ ...base, daysOpen: 4 })).toBe("withdraw");
    expect(offerStance({ ...base, daysOpen: 3 })).toBe("wait");
    expect(offerStance({ ...base, daysOpen: 9, onTheLine: true, chased: true })).toBe("wait");
  });
  it("some chase once, some wait quietly; a nominee chases whatever their temperament", () => {
    expect(offerStance({ ...base, daysOpen: 2, chases: true })).toBe("chase");
    expect(offerStance({ ...base, daysOpen: 2, chases: true, chased: true })).toBe("wait");
    expect(offerStance({ ...base, daysOpen: 2 })).toBe("wait");
    expect(offerStance({ ...base, daysOpen: 1, onTheLine: true })).toBe("chase");
    expect(chasesUnansweredOffer("social")).toBe(true);
    expect(chasesUnansweredOffer("loyal")).toBe(false);
  });
});

interface Offer { id: string; from: EntityId; kind: string; terms: string; madeWeek: number; madeDay?: number; chasedDay?: number }
interface Inside {
  house: { npcs: { id: EntityId; character: { strategyStyle: string; archetype: string } }[] };
  live: { dayNumber?: number; week: number; dealOffer?: Offer; votePitch?: Offer; nominees?: EntityId[]; finalNominees?: EntityId[] };
  rel: { edge(a: EntityId, b: EntityId): { threat: number } };
  maybeLapseDealOffer(id: string | undefined): void;
  pitchPatienceOf(h: EntityId): number;
}

function setup(style: string, archetype: string, kind: string, slot: "dealOffer" | "votePitch" = "dealOffer") {
  const g: PlayedGame = playedGame({ seed: 2 });
  for (let i = 0; i < 4; i++) g.turn();
  const x = g.s as unknown as Inside;
  const npc = x.house.npcs[0]!;
  npc.character.strategyStyle = style; npc.character.archetype = archetype;
  x.live.nominees = undefined; x.live.finalNominees = undefined;
  const day = x.live.dayNumber ?? x.live.week;
  delete x.live.dealOffer; delete x.live.votePitch;
  x.live[slot] = { id: "offer:test", from: npc.id, kind, terms: "terms", madeWeek: x.live.week, madeDay: day };
  const step = (n: number): void => { x.live.dayNumber = day + n; x.maybeLapseDealOffer("offer:test"); };
  const said = (re: RegExp) => g.sb.engine.events.queryAll().filter((e) => re.test(e.content) && e.witnessSet.includes(PLAYER) && !e.hidden).length;
  return { g, x, npc, step, said };
}

describe("in a played game", () => {
  it("an impatient offerer reads silence as a no inside the week, openly, and cools on the player", () => {
    const { x, npc, step, said } = setup("aggressive", "hothead", "safety");
    const before = x.rel.edge(npc.id, PLAYER).threat;
    step(x.pitchPatienceOf(npc.id));
    expect(x.live.dealOffer).toBeUndefined();
    expect(said(/silence .* as a no/)).toBe(1);
    expect(x.rel.edge(npc.id, PLAYER).threat).toBeGreaterThan(before);
  });

  it("a patient offerer keeps a final-two offer open past the week it was made", () => {
    const { x, step } = setup("loyal", "loyalist", "final-two");
    x.live.week += 1;
    step(2);
    expect(x.live.dealOffer).toBeDefined();
  });

  it("a week's promise lapses with its week however patient the offerer is", () => {
    const { x, step, said } = setup("loyal", "loyalist", "safety");
    x.live.week += 1;
    step(1);
    expect(x.live.dealOffer).toBeUndefined();
    expect(said(/lapsed unanswered/)).toBe(1);
  });

  it("a nominated offerer chases once and does not withdraw, and the chase survives a restart", () => {
    const { g, x, npc, step, said } = setup("aggressive", "hothead", "vote", "votePitch");
    x.live.nominees = [npc.id, x.house.npcs[1]!.id];
    step(5);
    step(6);
    expect(x.live.votePitch).toBeDefined();
    expect(said(/offer up with .* again/)).toBe(1);
    const restored = playedGame({ seed: 2, user: "restored-963", from: g.s.snapshot() }).s as unknown as Inside;
    expect(restored.live.votePitch?.chasedDay).toBe(x.live.votePitch!.chasedDay);
    expect(restored.live.votePitch?.madeDay).toBe(x.live.votePitch!.madeDay);
  });

  it("an impatient camp withdraws its vote pitch before the vote", () => {
    const { x, npc, step, said } = setup("aggressive", "hothead", "vote", "votePitch");
    step(x.pitchPatienceOf(npc.id));
    expect(x.live.votePitch).toBeUndefined();
    expect(said(/silence .* as a no/)).toBe(1);
  });
});
