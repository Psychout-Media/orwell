import { describe, it, expect } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { GameSessionRegistry } from "../../src/composition/registry";
import { resolvePending } from "../../features/support/answerPending";
import { freeBeds, roomOfBed, type BedsState } from "../../src/engine/beds";
import { planGoalSwap, tradeBeds, bedmateShare, type BedReader, type BedGoals } from "../../src/engine/bedClaims";
import { roomDisplayName } from "../../src/domain/house";

/** ORW-1157: two houseguests who each want the other's spot trade, only when both gain and both double-halves agree. Roles only. */
const reader = (warmth: (a: string, b: string) => number = () => 0): BedReader => ({ stats: () => ({ social: 0.5, mental: 0.5 }), warmth });
const none: BedGoals = { toward: [], away: [] };
const goalsFrom = (m: Record<string, BedGoals>) => (w: string): BedGoals => m[w] ?? none;
const plan = (state: BedsState, inHouse: Set<string>, goals: Record<string, BedGoals>, r = reader()) =>
  planGoalSwap(state, [...inHouse], inHouse, r, bedmateShare(r, 0.25), goalsFrom(goals));
const mk = (): { state: BedsState; inHouse: Set<string> } => ({
  state: { owner: { a: "bedroom-a#s1", b: "bedroom-b#s1", x: "bedroom-b#s2", y: "bedroom-a#s2" }, claims: [] },
  inHouse: new Set(["a", "b", "x", "y"]),
});

describe("bed trades between houseguests (ORW-1157)", () => {
  it("two occupied spots trade when each side moves in with someone they want: two owners change, two trade claims are appended", () => {
    const { state, inHouse } = mk();
    const p = plan(state, inHouse, { a: { toward: ["x"], away: [] }, b: { toward: ["y"], away: [] } })!;
    expect([p.a, p.b].sort()).toEqual(["a", "b"]);
    expect(tradeBeds(state, p, 3, inHouse)).toBe(true);
    expect(state.owner["a"]).toBe("bedroom-b#s1");
    expect(state.owner["b"]).toBe("bedroom-a#s1");
    expect(state.claims.map((c) => c.why)).toEqual(["trade", "trade"]);
  });

  it("one side only gaining is a steal, not a trade: nobody moves", () => {
    const { state, inHouse } = mk();
    expect(plan(state, inHouse, { a: { toward: ["x"], away: [] } })).toBeUndefined();
  });

  it("no goal behind it, no trade", () => {
    const { state, inHouse } = mk();
    expect(plan(state, inHouse, {})).toBeUndefined();
  });

  it("the sleeper in the other half of a double has a say: a cold half blocks the trade", () => {
    const state: BedsState = { owner: { a: "bedroom-a#s1", b: "bedroom-b#d1:1", h: "bedroom-b#d1:2", h2: "bedroom-b#s1", x: "bedroom-a#s2" }, claims: [] };
    const inHouse = new Set(["a", "b", "h", "h2", "x"]);
    const goals = { a: { toward: ["h", "h2"], away: [] }, b: { toward: ["x"], away: [] } };
    expect(plan(state, inHouse, goals, reader(() => 0)), "a cold half blocks it").toBeUndefined();
    expect(plan(state, inHouse, goals, reader((w, o) => (w === "h" && o === "a" ? 0.5 : 0))), "a warm half agrees").toBeDefined();
  });

  it("an evicted houseguest is never traded with", () => {
    const { state, inHouse } = mk();
    inHouse.delete("b");
    expect(plan(state, inHouse, { a: { toward: ["x"], away: [] }, b: { toward: ["y"], away: [] } })).toBeUndefined();
  });
});

type Live = { playedGame?: boolean; beds?: BedsState; evictionOrder: string[] };
const liveOf = (s: GameSessionAdapter) => (s as unknown as { live: Live }).live;
const phaseOf = (s: GameSessionAdapter) => (s as unknown as { phase: string }).phase;

describe("a bed trade in a played season (ORW-1157)", () => {
  it("the day's roll trades two full-house spots, tells the house in a public event, and the two owners change", () => {
    const sb = new GameSessionRegistry().sandboxFor(`bedtrade-${Math.random()}`);
    const s = sb.session as GameSessionAdapter;
    s.createCharacter({ playerName: "P", seed: 7 });
    liveOf(s).playedGame = true;
    for (let i = 0; i < 40 && phaseOf(s) === "premiere"; i++) { const v = s.advanceGame(); if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req)); }
    s.setBedMoveChance(0);
    s.bedsTick();
    const living0 = new Set(s.livingIds());
    const room = roomOfBed(freeBeds(liveOf(s).beds!, living0)[0]!);
    s.resolvePlayerMove({ text: `I'll take a bed in ${roomDisplayName(room)}.`, bed: { kind: "claim", room: room } }); // the house is now full: no free spot to move into
    const beds = liveOf(s).beds!;
    expect(freeBeds(beds, new Set(s.livingIds()))).toHaveLength(0);
    const npcs = Object.keys(beds.owner).filter((o) => o !== "player");
    const a = npcs.find((o) => roomOfBed(beds.owner[o]!) === "bedroom-a")!;
    const b = npcs.find((o) => roomOfBed(beds.owner[o]!) === "bedroom-b")!;
    const roomMates = (r: string, not: string) => npcs.filter((o) => o !== not && roomOfBed(beds.owner[o]!) === r);
    const goals: Record<string, BedGoals> = { [a]: { toward: roomMates("bedroom-b", b), away: [] }, [b]: { toward: roomMates("bedroom-a", a), away: [] } };
    (s as unknown as { bedGoalsOf: (w: string) => BedGoals }).bedGoalsOf = (w) => goals[w] ?? none;
    const rel = (s as unknown as { rel: { applyImpactDirected: (...x: unknown[]) => void } }).rel;
    rel.applyImpactDirected = () => undefined;
    const warm = (s as unknown as { bedReader: () => BedReader }).bedReader;
    (s as unknown as { bedReader: () => BedReader }).bedReader = () => ({ ...warm.call(s), warmth: () => 0.5 });
    const spotA = beds.owner[a]!; const spotB = beds.owner[b]!;
    s.setBedMoveChance(1);
    s.bedsTick();
    expect(beds.owner[a], "off unless the live web tier opts in: a seeded season is main's").toBe(spotA);
    expect(beds.owner[b]).toBe(spotB);
    s.setBedTradesEnabled(true); // the web tier passes bedTrades:true on noteMessage; the unit test opts in explicitly
    s.bedsTick();
    expect(beds.owner[a]).toBe(spotB);
    expect(beds.owner[b]).toBe(spotA);
    const note = sb.engine.events.queryAll().filter((e) => e.type === "bed-claim" && e.content.includes("trade"));
    expect(note.length).toBe(1);
    expect(note[0]!.hidden).toBe(false);
  });

  it("ORW-1364: a trade that changes who shares the player's double says so in the public event", () => {
    const sb = new GameSessionRegistry().sandboxFor(`bedtrade-p-${Math.random()}`);
    const s = sb.session as GameSessionAdapter;
    s.createCharacter({ playerName: "P", seed: 7 });
    liveOf(s).playedGame = true;
    for (let i = 0; i < 40 && phaseOf(s) === "premiere"; i++) { const v = s.advanceGame(); if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req)); }
    s.setBedMoveChance(0);
    s.bedsTick();
    const beds = liveOf(s).beds!;
    const living = new Set(s.livingIds());
    const doubleFree = freeBeds(beds, living).find((b) => /#d\d+:\d$/.test(b));
    expect(doubleFree, "this seed leaves a double half free for the player").toBeDefined();
    s.resolvePlayerMove({ text: `I'll take the other half of the double in ${roomDisplayName(roomOfBed(doubleFree!))}.`, bed: { kind: "claim", room: roomOfBed(doubleFree!) } });
    while (freeBeds(beds, new Set(s.livingIds())).length > 0) { // fill the house so no free spot is left to move into
      const f = freeBeds(beds, new Set(s.livingIds()))[0]!; const who = s.livingIds().find((i) => !beds.owner[i] && i !== "player"); if (!who) break; beds.owner[who] = f;
    }
    const mate = (s as unknown as { bedReader: () => BedReader; livingIds(): string[] }).livingIds().find((o) => o !== "player" && beds.owner[o]!.split(":")[0] === beds.owner["player"]!.split(":")[0] && beds.owner[o] !== beds.owner["player"]);
    expect(mate, "the player has a double mate").toBeDefined();
    const other = s.livingIds().find((o) => o !== "player" && o !== mate && roomOfBed(beds.owner[o]!) !== roomOfBed(beds.owner["player"]!) && !/#d/.test(beds.owner[o]!))!;
    const otherRoomMates = s.livingIds().filter((o) => o !== other && o !== "player" && roomOfBed(beds.owner[o]!) === roomOfBed(beds.owner[other]!));
    const goals: Record<string, BedGoals> = { [mate!]: { toward: [other, ...otherRoomMates], away: ["player"] }, [other]: { toward: ["player"], away: [] } };
    (s as unknown as { bedGoalsOf: (w: string) => BedGoals }).bedGoalsOf = (w) => goals[w] ?? none;
    (s as unknown as { rel: { applyImpactDirected: (...x: unknown[]) => void } }).rel.applyImpactDirected = () => undefined;
    const warm = (s as unknown as { bedReader: () => BedReader }).bedReader;
    (s as unknown as { bedReader: () => BedReader }).bedReader = () => ({ ...warm.call(s), warmth: () => 0.5 });
    s.setBedMoveChance(1);
    s.setBedTradesEnabled(true);
    s.bedsTick();
    const note = sb.engine.events.queryAll().filter((e) => e.type === "bed-claim" && e.content.includes("traded beds"));
    expect(note.length).toBe(1);
    expect(note[0]!.content).toContain("other half of the player's double");
  });
});

