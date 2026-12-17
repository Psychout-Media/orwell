import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import type { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import type { ResolvePlayerMoveResult } from "../../src/ports/GameSession";
import { resolvePending } from "../../features/support/answerPending";
import { advancePremiere } from "../support/premiereAdvance";
import { freeBeds, roomOfBed, type BedsState } from "../../src/engine/beds";
import { roomDisplayName } from "../../src/domain/house";
import { PLAYER } from "../../src/domain/ids";

/**
 * ORW-1688 / ORW-1300: the reading's typed `search`, bed `swap` and bed `near` asks, dispatched through `McpServer.callTool` on the player channel (the boundary the front end uses): the argument must
 * survive the dispatch and have its effect, and a bad shape is refused there. The words name no one, so only the typed argument can cause the effect. Roles only.
 */
type Live = { playedGame?: boolean; beds?: BedsState };

async function game(user: string, seed: number) {
  const reg = new GameSessionRegistry();
  const mcp = reg.resolver()("player", user);
  const s = reg.sandboxFor(user).session as GameSessionAdapter;
  // the played premiere: the house arrives, then plays on until no gathering holds the whole house, so the houseguests are spread through it
  s.setPremiereEntrancesEnabled(true);
  s.setBedRushEnabled(false);
  await mcp.callTool("createCharacter", { playerName: "P", seed });
  const live = (s as unknown as { live: Live & { premiereEntrance?: { stage?: string } } }).live;
  live.playedGame = true;
  const step = (): void => {
    const v = advancePremiere(s);
    if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req));
  };
  for (let i = 0; i < 80 && live.premiereEntrance?.stage !== "done"; i++) step();
  for (let i = 0; i < 60 && s.whereabouts()?.houseEvent; i++) step();
  expect(s.whereabouts()?.houseEvent, "no gathering is in session").toBeUndefined();
  await mcp.callTool("noteMessage", { messageId: "settle" });
  const npcs = (s as unknown as { house: { npcs: { id: string }[] } }).house.npcs.map((n) => n.id);
  const roomOf = (id: string): string | undefined => (s as unknown as { presence: Map<string, string> }).presence.get(id);
  const ask = async (args: Record<string, unknown>) => (await mcp.callTool("resolvePlayerMove", { decidedBy: "reading", ...args })) as ResolvePlayerMoveResult;
  return { s, mcp, live, npcs, roomOf, ask };
}

/** A game where the player has claimed a bed through the same boundary and another houseguest sleeps in the same room. */
async function bedded(user: string) {
  const g = await game(user, 7);
  g.s.setBedMoveChance(0);
  g.s.bedsTick();
  const living = new Set(g.s.livingIds());
  const room = roomOfBed(freeBeds(g.live.beds!, living)[0]!);
  await g.ask({ text: `I'll take a bed in ${roomDisplayName(room)}.`, bed: { kind: "claim", room } });
  expect(g.live.beds!.owner[PLAYER], "positive control: the player's claim lands").toBeDefined();
  return g;
}

describe("ORW-1300 typed search through McpServer.callTool", () => {
  it("walks to the named houseguest, with words that name no one", async () => {
    const g = await game("orw1688-search", 41);
    await g.mcp.callTool("moveTo", { room: "backyard" });
    const here = g.roomOf(PLAYER)!;
    const id = g.npcs.find((n) => g.roomOf(n) !== undefined && g.roomOf(n) !== here)!;
    const r = await g.ask({ text: "hmm", search: { who: id }, skip: ["move", "bed"], maxLegs: 30 });
    expect(r.search?.target?.id).toBe(id);
    expect(r.search?.outcome).toBe("found");
    expect(g.roomOf(PLAYER)).not.toBe(here);
    expect(g.roomOf(PLAYER)).toBe(g.roomOf(id));
  });

  it("the same words without the argument search for no one and move nobody", async () => {
    const g = await game("orw1688-search-control", 41);
    await g.mcp.callTool("moveTo", { room: "backyard" });
    const here = g.roomOf(PLAYER);
    const r = await g.ask({ text: "hmm", skip: ["move", "bed"], maxLegs: 30 });
    expect(r.search).toBeUndefined();
    expect(g.roomOf(PLAYER)).toBe(here);
  });

  it("a bad shape is refused and nothing happens", async () => {
    const g = await game("orw1688-search-bad", 41);
    await g.mcp.callTool("moveTo", { room: "backyard" });
    const here = g.roomOf(PLAYER);
    for (const search of ["npc:1", {}, { who: "" }, { who: 3 }, null]) {
      await expect(g.ask({ text: "hmm", search, skip: ["move", "bed"] }), JSON.stringify(search)).rejects.toThrow(/search/);
    }
    expect(g.roomOf(PLAYER)).toBe(here);
  });
});

describe("ORW-1300 typed bed swap and near through McpServer.callTool", () => {
  it("swap: the player gets the bed of a houseguest who agrees, and they get the player's", async () => {
    let swapped = false;
    // consent is the owner's own read of the player: ask each owner in turn (public dispatch only) until one says yes
    const g = await bedded("orw1688-swap");
    for (const who of g.npcs) {
      const theirs = g.live.beds!.owner[who];
      const mine = g.live.beds!.owner[PLAYER]!;
      if (theirs === undefined || theirs === mine) continue;
      await g.ask({ text: "mind if we trade?", bed: { kind: "swap", who } });
      if (g.live.beds!.owner[PLAYER] === mine) continue;
      expect(g.live.beds!.owner[PLAYER]).toBe(theirs);
      expect(g.live.beds!.owner[who]).toBe(mine);
      swapped = true;
      break;
    }
    expect(swapped, "some owner agreed to the swap").toBe(true);
  });

  it("near: the player, with no bed yet, gets one only in the named houseguest's room", async () => {
    const g = await game("orw1688-near", 7);
    g.s.setBedMoveChance(0);
    g.s.bedsTick();
    expect(g.live.beds!.owner[PLAYER]).toBeUndefined();
    const free = new Set(freeBeds(g.live.beds!, new Set(g.s.livingIds())).map(roomOfBed));
    const roomsBed = (n: string) => { const b = g.live.beds!.owner[n]; return b === undefined ? undefined : roomOfBed(b); };
    const inFull = g.npcs.find((n) => { const r = roomsBed(n); return r !== undefined && !free.has(r); });
    const inFree = g.npcs.find((n) => { const r = roomsBed(n); return r !== undefined && free.has(r); });
    expect(inFull, "a houseguest sleeping in a full room").toBeDefined();
    expect(inFree, "a houseguest sleeping in a room with a free bed").toBeDefined();
    // the same words with no typed ask, and the ask for someone whose room is full, both give no bed
    await g.ask({ text: "put me by them" });
    await g.ask({ text: "put me by them", bed: { kind: "near", who: inFull } });
    expect(g.live.beds!.owner[PLAYER]).toBeUndefined();
    await g.ask({ text: "put me by them", bed: { kind: "near", who: inFree } });
    expect(roomOfBed(g.live.beds!.owner[PLAYER]!)).toBe(roomsBed(inFree!));
  });

  it("a bad shape is refused and no bed changes", async () => {
    const g = await bedded("orw1688-bed-bad");
    const before = JSON.stringify(g.live.beds!.owner);
    const who = g.npcs[0]!;
    for (const bed of ["swap", {}, { kind: "swap" }, { kind: "near", who: "" }, { kind: "near", who: 4 }, { kind: "steal", who }, null]) {
      await expect(g.ask({ text: "x", bed }), JSON.stringify(bed)).rejects.toThrow(/bed/);
    }
    await expect(g.ask({ text: "x", bed: { kind: "swap", who }, decidedBy: "words" })).rejects.toThrow(/decidedBy/);
    expect(JSON.stringify(g.live.beds!.owner)).toBe(before);
  });
});
