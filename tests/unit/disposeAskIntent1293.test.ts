import { describe, it, expect, afterEach } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { feelingAskAnswer, feelingWordOf, voteAskAnswer } from "../../src/engine/askAnswer";
import { PLAYER } from "../../src/domain/ids";
import type { EntityId } from "../../src/domain/ids";
import type { AskTopic, DisposeAskResult, MomentPromptView } from "../../src/ports/GameSession";
import { resolvePending } from "../../features/support/answerPending";

/**
 * ORW-1293 (TC-3.5): the player asks how a houseguest is voting, how they feel about someone, or what someone said. The ENGINE answers from that houseguest's own intent, read and what they were told, through the
 * player channel (`McpServer.callTool`); only where people stand, the block, the edges and the claims are planted. Roles only.
 */
afterEach(() => GameSessionAdapter.setTimeOfDayEnabled(null));

type Edge = { trust: number; affinity: number; threat: number };
type Hack = {
  presence: Map<EntityId, string>; awakeNow: () => Set<EntityId> | null; house: { npcs: Array<{ id: EntityId; name: string }> };
  live: { week: number; playedGame?: boolean; hoh?: EntityId; nominees?: EntityId[]; finalNominees?: EntityId[]; eviction?: unknown; claims?: { seq: number; items: unknown[] } };
  agendaCharacterOf: (id: EntityId) => unknown; rel: { edge: (a: EntityId, b: EntityId) => Edge };
  confidenceSignalsFor: (n: unknown) => unknown; declaredStanceFor: (id: EntityId) => string | undefined;
};

let n = 0;
/** The player in the kitchen with the asked one (A) and a bystander (B); the two nominees (S, T) and the HOH (H) elsewhere. */
function stage(seed = 3) {
  const reg = new GameSessionRegistry();
  const sb = reg.sandboxFor(`ask1293i-${n++}`);
  const s = sb.session;
  s.createCharacter({ playerName: "The Player", seed });
  for (let i = 0; i < 4000; i++) {
    const v = s.advanceGame();
    if (s.getGameState().phase === "nominations") break;
    if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req));
  }
  const h = s as unknown as Hack;
  h.live.playedGame = true;
  const npcs = s.livingIds().filter((id) => id !== PLAYER);
  const [A, B, S, T, H] = [npcs[0]!, npcs[1]!, npcs[2]!, npcs[3]!, npcs[4]!];
  h.live.hoh = H;
  h.live.nominees = [S, T];
  h.live.finalNominees = [S, T];
  delete h.live.eviction;
  const place = () => {
    h.presence = new Map<EntityId, string>([[PLAYER, "kitchen"], [A, "kitchen"], [B, "kitchen"], [H, "kitchen"], ...npcs.filter((id) => id !== A && id !== B && id !== H).map((id) => [id, "bedroom-c"] as [EntityId, string])]);
    h.awakeNow = () => new Set<EntityId>([PLAYER, A, B, H]);
  };
  const mcp = sb.mcp.player;
  let msg = 0;
  const ask = async (npcId: EntityId, topic: AskTopic, subject?: EntityId) => {
    const messageId = `m${++msg}`;
    await mcp.callTool("noteMessage", { messageId, worldFirst: true });
    place();
    const res = (await mcp.callTool("disposeAsk", { npcId, topic, ...(subject ? { subject } : {}) })) as DisposeAskResult | null;
    const settled = (await mcp.callTool("settleWorld", { messageId, worldFirst: true })) as { snapshotId: string };
    const mp = (await mcp.callTool("getMomentPrompt", { worldFirst: true, snapshotId: settled.snapshotId })) as MomentPromptView;
    const line = (mp.worldBlock ?? "").split("\n").find((l) => l.startsWith("Answer (must voice):")) ?? "";
    return { res, line };
  };
  place();
  const name = (id: EntityId) => h.house.npcs.find((x) => x.id === id)!.name;
  const edge = (a: EntityId, b: EntityId, e: Partial<Edge>) => void Object.assign(h.rel.edge(a, b), e);
  const sheet = (candid: boolean) => { h.agendaCharacterOf = () => (candid ? { archetype: "loyalist", strategyStyle: "emotional" } : { archetype: "villain", strategyStyle: "strategic" }); };
  const playerHeard = () => sb.engine.events.query({ witnessedBy: PLAYER }).map((e) => e.content);
  return { sb, s, h, mcp, A, B, S, T, H, ask, name, edge, sheet, playerHeard };
}

/** A's own read puts S out: S is a threat to them, T a friend. */
const wantsOut = (g: ReturnType<typeof stage>) => {
  g.edge(g.A, g.S, { threat: 1, trust: 0, affinity: 0 });
  g.edge(g.A, g.T, { threat: 0, trust: 1, affinity: 1 });
};

describe("who are you voting for?", () => {
  it("a candid houseguest who trusts the player says the ballot they mean to cast, and the player then holds that it was said", async () => {
    const g = stage();
    g.sheet(true);
    wantsOut(g);
    g.edge(g.A, PLAYER, { trust: 1 });
    let straight = 0;
    for (let week = 1; week <= 12; week++) {
      g.h.live.week = week;
      const r = await g.ask(g.A, "vote");
      expect(r.res?.outcome).toBe("answered");
      expect(JSON.stringify(r.res), "the receipt carries no answer").not.toContain(g.name(g.S));
      if (r.line.includes(`voting to evict ${g.name(g.S)}`)) straight++;
    }
    expect(straight).toBeGreaterThanOrEqual(7);
    expect(g.playerHeard().some((c) => c.includes(`to evict ${g.name(g.S)}`))).toBe(true);
  });

  it("a guarded one who does not may name the other nominee or keep it back, and nothing says which answer is false", async () => {
    const g = stage();
    g.sheet(false);
    wantsOut(g);
    g.edge(g.A, PLAYER, { trust: 0 });
    const seen = new Set<string>();
    for (let week = 1; week <= 40; week++) {
      g.h.live.week = week;
      const { line } = await g.ask(g.A, "vote");
      expect(line).not.toMatch(/\blie[sd]?\b|mislead|false|\d\.\d/i);
      seen.add(line.includes(`evict ${g.name(g.T)}`) ? "other" : line.includes(`evict ${g.name(g.S)}`) ? "true" : "kept");
    }
    expect(seen).toContain("other");
    expect(seen).toContain("kept");
  });

  it("a houseguest with no vote says so, and with no block the engine answers nothing", async () => {
    const g = stage();
    expect((await g.ask(g.H, "vote")).line).toContain("no vote this week, as Head of Household");
    delete g.h.live.nominees;
    delete g.h.live.finalNominees;
    const r = await g.ask(g.A, "vote");
    expect(r.res).toMatchObject({ outcome: "refused", reason: "no-vote" });
    expect(r.line).toBe("");
  });

  it("to a player on the block, what they declare is what they say (ORW-737)", async () => {
    const g = stage();
    g.h.live.nominees = [PLAYER, g.T];
    g.h.live.finalNominees = [PLAYER, g.T];
    g.h.declaredStanceFor = () => "will-keep";
    expect((await g.ask(g.A, "vote")).line).toContain(`evict ${g.name(g.T)}`);
    g.h.live.week = 9;
    g.h.declaredStanceFor = () => "wont-commit";
    expect((await g.ask(g.A, "vote")).line).toContain("gives no straight answer");
  });
});

describe("how do you feel about them?", () => {
  it("says one word from their own read, never a number, and only theirs", async () => {
    const g = stage();
    g.sheet(true);
    g.edge(g.A, PLAYER, { trust: 1 });
    g.edge(g.A, g.S, { trust: 0.9, affinity: 0.9, threat: 0 });
    g.edge(g.B, g.S, { trust: 0, affinity: 0, threat: 0.9 });
    let close = 0;
    for (let week = 1; week <= 12; week++) {
      g.h.live.week = week;
      const { line } = await g.ask(g.A, "feeling", g.S);
      expect(line).toContain(`asked how they feel about ${g.name(g.S)}`);
      expect(line).not.toMatch(/\d/);
      expect(line).not.toContain("do not get on");
      if (line.includes(`they are close with ${g.name(g.S)}`)) close++;
    }
    expect(close).toBeGreaterThanOrEqual(7);
  });

  it("about the player: a cunning houseguest who cannot stand them may say they like them", async () => {
    const g = stage();
    g.sheet(false);
    g.edge(g.A, PLAYER, { trust: 0, affinity: 0, threat: 0.9 });
    let dressed = 0;
    for (let week = 1; week <= 40; week++) {
      g.h.live.week = week;
      if ((await g.ask(g.A, "feeling", PLAYER)).line.includes("they like the player")) dressed++;
    }
    expect(dressed).toBeGreaterThan(0);
  });
});

describe("what did they say?", () => {
  const plant = (g: ReturnType<typeof stage>) => {
    g.h.live.claims = { seq: 1, items: [{ id: "claim:1", speaker: g.S, listener: g.A, kind: "going-after", subject: g.T, object: PLAYER, week: 1, isTrue: false, intent: "mislead", origin: "engine" }] };
    g.h.confidenceSignalsFor = () => ({ npcTrust: 1, npcAffinity: 1, npcThreat: 0, playerTrust: 1, playerAffinity: 1, goodwill: 1, archetype: "floater" });
  };

  it("one who was told nothing by them has nothing, whatever someone else was told", async () => {
    const g = stage();
    plant(g);
    for (let week = 1; week <= 8; week++) {
      g.h.live.week = week;
      const { line } = await g.ask(g.B, "said", g.S);
      expect(line).toContain(`have heard nothing from ${g.name(g.S)}`);
      expect(line).not.toContain("going after");
    }
  });

  it("one who was told repeats it as that person's words, once", async () => {
    const g = stage();
    plant(g);
    const words = `${g.name(g.S)} told them that ${g.name(g.T)} is going after the player`;
    let told = false;
    for (let week = 1; week <= 12 && !told; week++) {
      g.h.live.week = week;
      const { line } = await g.ask(g.A, "said", g.S);
      told = line.includes(words);
      if (told) expect(line).not.toMatch(/mislead|false|\blie[sd]?\b/i);
    }
    expect(told).toBe(true);
    expect(g.playerHeard().some((c) => c.includes("is going after"))).toBe(true);
    g.h.live.week = 30;
    expect((await g.ask(g.A, "said", g.S)).line).toContain("nothing beyond what the player has already heard");
  });
});

describe("the boundary", () => {
  it("only a vote question may name nobody, and nothing but a feeling is about the player", async () => {
    const g = stage();
    await expect(g.mcp.callTool("disposeAsk", { npcId: g.A, topic: "feeling" })).rejects.toThrow(/subject/);
    expect((await g.ask(g.A, "said", PLAYER)).res).toMatchObject({ outcome: "refused", reason: "malformed" });
    expect((await g.ask(g.A, "feeling", g.A)).res).toMatchObject({ outcome: "refused", reason: "malformed" });
  });

  it("the choice turns on the houseguest's sheet and bond, and a lie has the shape of the truth", () => {
    const base = { audience: 0, intent: "x", other: "y" };
    expect(voteAskAnswer({ ...base, candor: 1, cunning: 0, trustInPlayer: 1, roll: 0.5 })).toMatchObject({ kind: "names", mode: "honest", evict: "x" });
    expect(voteAskAnswer({ ...base, candor: 0, cunning: 0.8, trustInPlayer: 0, roll: 0.2 })).toMatchObject({ kind: "names", mode: "lie", evict: "y" });
    expect(voteAskAnswer({ ...base, candor: 0, cunning: 0, trustInPlayer: 0, roll: 0.9 })).toEqual({ kind: "dodge", mode: "cover" });
    expect(feelingAskAnswer({ candor: 0, cunning: 0.8, trustInPlayer: 0, audience: 0, roll: 0.2, truth: "close", aboutPlayer: false })).toMatchObject({ mode: "lie", word: "unsure" });
    expect(feelingWordOf({ trust: 0.25, affinity: 0.25, threat: 0.1 })).toBe("unsure");
  });
});
