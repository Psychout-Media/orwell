import { describe, it, expect } from "vitest";
import { PLAYER, type EntityId } from "../../src/domain/ids";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { weighDenial, beliefToDeny, DENIAL } from "../../src/engine/denial";

/** ORW-1699 - the player can clear their name: a denial to a houseguest who holds a claim about them, weighed by trust, that can travel. Roles only: the holder, the source, an onlooker. */
type Belief = { id: string; holder: string; kind: string; subject: string; object?: string; value: boolean; origin: string; source?: string; confidence: number; week: number; refuted?: boolean };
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
  return { s, holder, source, onlooker, plant, trust, deny };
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
