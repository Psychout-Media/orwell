import { describe, it, expect } from "vitest";
import { PLAYER, type EntityId } from "../../src/domain/ids";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { weighDenial, beliefToDeny, denialsSuperset, DENIAL } from "../../src/engine/denial";

/** ORW-1699 - the player can clear their name: a denial to a houseguest who holds a claim about them, weighed by trust, that can travel. Roles only: the holder, the source, an onlooker. */
type Belief = { alsoClaims?: string[]; id: string; holder: string; kind: string; subject: string; object?: string; value: boolean; origin: string; source?: string; confidence: number; week: number; refuted?: boolean };
type Rel = { edge(a: EntityId, b: EntityId): { trust: number; affinity: number; threat: number } };
type Sess = { live: { playedGame?: boolean; week: number; beliefs?: Record<string, Belief[]> }; livingIds(): EntityId[]; rel: Rel; setNpcBeliefsEnabled(on: boolean): void };

async function house(seed = 3) {
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry;
  const user = `deny-${seed}`;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  await mcp.callTool("noteMessage", { messageId: "m0" });
  const s = reg.sandboxFor(user).session as unknown as Sess;
  s.setNpcBeliefsEnabled(true);
  s.live.playedGame = true;
  const [holder, source, onlooker] = s.livingIds().filter((id) => id !== PLAYER) as [EntityId, EntityId, EntityId];
  const plant = (who: EntityId, confidence: number, from: EntityId): Belief => {
    const b: Belief = { id: `${who}|targets-me|${PLAYER}|told:${from}|1`, holder: who, kind: "targets-me", subject: PLAYER, object: who, value: true, origin: "told", source: from, confidence, week: 1 };
    ((s.live.beliefs ??= {})[who] ??= []).push(b);
    return b;
  };
  const trust = (a: EntityId, b: EntityId, t: number): void => { s.rel.edge(a, b).trust = t; };
  const deny = (to: EntityId, kind?: string) => mcp.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, to], kind: "conflict", content: "the player answers it", statement: { to, denies: true, ...(kind ? { kind } : {}) } });
  return { s, mcp, holder, source, onlooker, plant, trust, deny };
}

describe("ORW-1699 - the weighing", () => {
  it("a trusted denial lowers the conviction; below the floor it lets the claim go", () => {
    const w = weighDenial({ trustInPlayer: 0.8, trustInSource: 0.4, conviction: 0.6, claimTrue: false });
    expect(w.outcome).toBe("persuaded");
    expect(w.confidence).toBeLessThan(0.6);
    expect(weighDenial({ trustInPlayer: 0.95, trustInSource: 0.2, conviction: 0.5, claimTrue: false }).refuted).toBe(true);
  });
  it("a distrusted denial moves nothing, or backfires on a holder already sure", () => {
    expect(weighDenial({ trustInPlayer: 0.4, trustInSource: 0.6, conviction: 0.4, claimTrue: false })).toMatchObject({ outcome: "unmoved", confidence: 0.4 });
    const b = weighDenial({ trustInPlayer: 0.2, trustInSource: 0.7, conviction: 0.7, claimTrue: false });
    expect(b.outcome).toBe("backfires");
    expect(b.confidence).toBeGreaterThan(0.7);
  });
  it("a true claim a sure holder hears denied is seen through", () => {
    expect(weighDenial({ trustInPlayer: 0.9, trustInSource: 0.3, conviction: DENIAL.seesThrough, claimTrue: true }).outcome).toBe("sees-through");
  });
  it("finds the surest live claim about the player, narrowed by the kind said", () => {
    const mk = (id: string, kind: string, confidence: number, refuted = false): Belief => ({ id, holder: "h", kind, subject: PLAYER, value: true, origin: "told", confidence, week: 1, ...(refuted ? { refuted } : {}) });
    const list = [mk("a", "targets-me", 0.5), mk("b", "lied-to-me", 0.8), mk("c", "targets-me", 0.9, true)] as never;
    expect(beliefToDeny(list, PLAYER, undefined)!.id).toBe("b");
    expect(beliefToDeny(list, PLAYER, "going-after")!.id).toBe("a");
    expect(beliefToDeny(list, PLAYER, "voted-against")).toBeUndefined();
  });
});

describe("ORW-1699 - through the real writers (recordInteraction -> the statement door)", () => {
  it("a trusted denial lowers the holder's conviction", async () => {
    const h = await house();
    const b = h.plant(h.holder, 0.6, h.source);
    h.trust(h.holder, PLAYER, 0.85); h.trust(h.holder, h.source, 0.4);
    await h.deny(h.holder, "going-after");
    expect(b.confidence).toBeLessThan(0.6);
  });
  it("a distrusted denial does not, and a holder already sure hardens", async () => {
    const h = await house(4);
    const b = h.plant(h.holder, 0.6, h.source);
    h.trust(h.holder, PLAYER, 0.2); h.trust(h.holder, h.source, 0.7);
    await h.deny(h.holder);
    expect(b.confidence).toBeGreaterThanOrEqual(0.6);
  });
  it("a denial to someone who holds nothing about the player changes nothing", async () => {
    const h = await house(5);
    const b = h.plant(h.holder, 0.6, h.source);
    await h.deny(h.onlooker);
    expect(b.confidence).toBe(0.6);
  });
  it("a persuaded holder's retelling weakens a third houseguest's copy, never the one who distrusts the holder", async () => {
    let weakened = 0, untouched = 0;
    for (let seed = 1; seed <= 12; seed++) {
      const h = await house(seed);
      h.plant(h.holder, 0.6, h.source);
      const copy = h.plant(h.onlooker, 0.6, h.source);
      h.trust(h.holder, PLAYER, 0.9); h.trust(h.holder, h.source, 0.3);
      h.trust(h.onlooker, h.holder, 0.95);
      await h.deny(h.holder);
      if (copy.confidence < 0.6) weakened++;
      const h2 = await house(seed);
      h2.plant(h2.holder, 0.6, h2.source);
      const cold = h2.plant(h2.onlooker, 0.6, h2.source);
      h2.trust(h2.holder, PLAYER, 0.9); h2.trust(h2.holder, h2.source, 0.3);
      h2.trust(h2.onlooker, h2.holder, 0.05);
      await h2.deny(h2.holder);
      if (cold.confidence === 0.6) untouched++;
    }
    expect(weakened).toBeGreaterThan(0);
    expect(untouched).toBe(12);
  });
});

describe("ORW-1699 - the meeting answer (the existing deny door) changes a listener's belief", () => {
  it("a denial at a house meeting moves a listener who trusts the accused more than the caller", () => {
    let moved = 0;
    for (let seed = 1; seed <= 24; seed++) {
      const reg = composeRuntime({ clock: new FakeClock(), seed }).registry;
      const user = `mt-${seed}`;
      const mcp = reg.resolver()("player", user); void mcp;
      const s = reg.sandboxFor(user).session as unknown as Sess & { createCharacter(r: unknown): unknown; holdHouseMeeting(r: unknown): { id: string } | undefined; submitDecision(d: unknown): unknown };
      s.createCharacter({ playerName: "The Player", seed });
      s.setNpcBeliefsEnabled(true); s.live.playedGame = true;
      const [caller, listener] = s.livingIds().filter((id) => id !== PLAYER) as [EntityId, EntityId];
      s.rel.edge(listener, caller).trust = 0.3; s.rel.edge(listener, PLAYER).trust = 0.9;
      const m = s.holdHouseMeeting({ caller, accused: PLAYER, claim: { kind: "going-after", subject: PLAYER, object: caller } });
      if (!m) continue;
      const before = JSON.stringify(s.live.beliefs?.[listener] ?? []);
      expect(before, "the accusation planted a belief the listener holds").not.toBe("[]");
      s.submitDecision({ kind: "meeting-answer", vote: "deny", statement: "That is not true." });
      if (JSON.stringify(s.live.beliefs?.[listener] ?? []) !== before) moved++;
    }
    expect(moved).toBeGreaterThan(0);
  });
});

describe("ORW-1705 - a denial is said once per holder and claim per week", () => {
  it("five repeats move the holder once; every repeat costs a little trust and no certainty", async () => {
    const h = await house(6);
    const b = h.plant(h.holder, 0.9, h.source);
    h.trust(h.holder, PLAYER, 0.95); h.trust(h.holder, h.source, 0.3); // warm enough that the scene's own cost does not tip it into backfiring
    await h.deny(h.holder);
    const once = b.confidence;
    expect(once).toBeLessThan(0.9);
    const trustAfterFirst = h.s.rel.edge(h.holder, PLAYER).trust;
    for (let i = 0; i < 4; i++) await h.deny(h.holder);
    expect(b.confidence).toBe(once);
    expect(b.refuted).toBeFalsy();
    expect(h.s.rel.edge(h.holder, PLAYER).trust).toBeLessThan(trustAfterFirst);
    expect((h.s.live as { denials?: unknown[] }).denials).toHaveLength(1);
  });
  it("a new week is a new denial; and the saved record is never lost", async () => {
    const h = await house(7);
    const b = h.plant(h.holder, 0.9, h.source);
    h.trust(h.holder, PLAYER, 0.8); h.trust(h.holder, h.source, 0.3); // warm enough that the scene's own cost does not tip it into backfiring
    await h.deny(h.holder);
    const c1 = b.confidence;
    h.s.live.week += 1;
    await h.deny(h.holder);
    expect(b.confidence).toBeLessThan(c1);
    const acts = (h.s.live as { denials?: { holder: string; claimId: string; week: number }[] }).denials!;
    expect(acts).toHaveLength(2);
    expect(denialsSuperset(acts, acts.slice(0, 1))).toBe(true);
    expect(denialsSuperset(acts.slice(1), acts)).toBe(false);
  });
});

describe("ORW-1706 - a real caught lie, or a real vote, cannot be denied away", () => {
  it("a lied-to-me the engine wrote from a caught lie is seen through", async () => {
    const h = await house(8);
    (h.s as unknown as { payForCaughtLie(p: unknown): void }).payForCaughtLie({ holder: h.holder, liar: PLAYER, confidence: 0.9, origin: "witnessed" });
    const b = h.s.live.beliefs![h.holder]!.find((x) => x.kind === "lied-to-me")!;
    h.trust(h.holder, PLAYER, 0.8);
    const t0 = h.s.rel.edge(h.holder, PLAYER).trust;
    await h.deny(h.holder);
    expect(b.confidence).toBeGreaterThanOrEqual(0.9);
    expect(b.refuted).toBeFalsy();
    expect(h.s.rel.edge(h.holder, PLAYER).trust).toBeLessThan(t0);
  });
  it("a voted-against-me is seen through when the player really cast that ballot, and weighed when not", async () => {
    const run = async (cast: boolean) => {
      const h = await house(9);
      const b: Belief = { id: `${h.holder}|voted-against-me|${PLAYER}||1`, holder: h.holder, kind: "voted-against-me", subject: PLAYER, object: h.holder, value: true, origin: "told", source: h.source, confidence: 0.9, week: 1 };
      ((h.s.live.beliefs ??= {})[h.holder] ??= []).push(b);
      if (cast) ((h.s.live as { voteRecord?: unknown[] }).voteRecord ??= []).push({ week: 1, evictee: h.holder, voteOf: { [PLAYER]: h.holder } });
      h.trust(h.holder, PLAYER, 0.8); h.trust(h.holder, h.source, 0.3);
      await h.deny(h.holder);
      return b.confidence;
    };
    expect(await run(true)).toBeGreaterThanOrEqual(0.9);
    expect(await run(false)).toBeLessThan(0.9);
  });
  it("a true planted claim a holder lets go of is kept on the record as the player's lie", async () => {
    const h = await house(10);
    const b = h.plant(h.holder, 0.5, h.source);
    (h.s.live as { claims?: { items: unknown[] } }).claims = { items: [{ id: "c1", speaker: h.source, listener: h.holder, kind: "targets-you", subject: PLAYER, isTrue: true, origin: "engine", week: 1, day: 1 }], next: 2 } as never;
    b.id = `${h.holder}|targets-me|${PLAYER}|told:${h.source}|c1`;
    h.trust(h.holder, PLAYER, 0.95); h.trust(h.holder, h.source, 0.2);
    await h.deny(h.holder);
    expect(b.confidence).toBeLessThan(0.5);
    expect((h.s.live as { denials?: { lie?: true }[] }).denials![0]!.lie).toBe(true);
  });
});

describe("ORW-1707 - a persuaded lie is caught when the holder later learns the truth", () => {
  const lieFor = async (seed: number) => {
    const h = await house(seed);
    const b = h.plant(h.holder, 0.5, h.source);
    (h.s.live as { claims?: { items: unknown[] } }).claims = { items: [{ id: "c1", speaker: h.source, listener: h.holder, kind: "targets-you", subject: PLAYER, isTrue: true, origin: "engine", week: 1, day: 1 }], next: 2 } as never;
    b.id = `${h.holder}|targets-me|${PLAYER}|told:${h.source}|c1`;
    h.trust(h.holder, PLAYER, 0.95); h.trust(h.holder, h.source, 0.2);
    await h.deny(h.holder);
    const act = (h.s.live as { denials?: { lie?: true; seen?: number; caught?: true; kind?: string }[] }).denials![0]!;
    const tick = (): void => (h.s as unknown as { denialLiesTick(): void }).denialLiesTick();
    const another = (): void => { ((h.s.live.beliefs ??= {})[h.holder] ??= []).push({ id: `${h.holder}|targets-me|${PLAYER}|told:${h.onlooker}|1`, holder: h.holder, kind: "targets-me", subject: PLAYER, object: h.holder, value: true, origin: "told", source: h.onlooker, confidence: 0.7, week: 1 }); };
    return { h, b, act, tick, another };
  };
  it("a persuaded lie records what it denied and how much the holder held then", async () => {
    const { act } = await lieFor(20);
    expect(act.lie).toBe(true); expect(act.kind).toBe("targets-me"); expect(act.seen).toBe(1);
  });
  it("nothing is caught while the holder has learned nothing new, or only heard the same source again", async () => {
    const { h, b, act, tick } = await lieFor(21);
    tick(); expect(act.caught).toBeUndefined();
    b.alsoClaims = ["again"]; // the same source's retelling folds in as one piece, never two
    tick(); expect(act.caught).toBeUndefined();
    expect(h.s.rel.edge(h.holder, PLAYER).trust).toBeGreaterThan(0.5);
  });
  it("another houseguest's telling catches it once, at the usual cost, and no one is told", async () => {
    const { h, act, tick, another } = await lieFor(22);
    const before = h.s.rel.edge(h.holder, PLAYER).trust;
    another(); tick();
    expect(act.caught).toBe(true);
    const after = h.s.rel.edge(h.holder, PLAYER).trust;
    expect(after).toBeLessThan(before);
    expect((h.s.live.beliefs![h.holder] ?? []).some((c) => c.kind === "lied-to-me" && c.subject === PLAYER)).toBe(true);
    tick(); expect(h.s.rel.edge(h.holder, PLAYER).trust).toBe(after); // paid once
  });
  it("a denial that was honest is never caught, and the caught mark is never lost on save", async () => {
    const h = await house(23);
    h.plant(h.holder, 0.5, h.source);
    h.trust(h.holder, PLAYER, 0.95); h.trust(h.holder, h.source, 0.2);
    await h.deny(h.holder);
    const act = (h.s.live as { denials?: { lie?: true }[] }).denials![0]!;
    expect(act.lie).toBeUndefined();
    expect(denialsSuperset([{ holder: "h", claimId: "c", week: 1, lie: true, caught: true }], [{ holder: "h", claimId: "c", week: 1, lie: true, caught: true }])).toBe(true);
    expect(denialsSuperset([{ holder: "h", claimId: "c", week: 1, lie: true }], [{ holder: "h", claimId: "c", week: 1, lie: true, caught: true }])).toBe(false);
    expect(denialsSuperset([{ holder: "h", claimId: "c", week: 1 }], [{ holder: "h", claimId: "c", week: 1, lie: true }])).toBe(false);
  });
  it("nothing of it reaches the player's own views", async () => {
    const { h, another, tick } = await lieFor(24);
    another(); tick();
    for (const tool of ["getGameState", "gameStatus", "whereabouts"]) {
      const out = JSON.stringify(await h.mcp.callTool(tool, {}));
      expect(out).not.toMatch(/denial|caught|lied-to-me|seen/);
    }
  });
});
