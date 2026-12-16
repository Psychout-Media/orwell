import { describe, it, expect, vi } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { GameSessionRegistry } from "../../src/composition/registry";
import { resolvePending } from "../../features/support/answerPending";
import { freeBeds, roomOfBed, type BedsState } from "../../src/engine/beds";
import { parsePlayerBedIntent, bedroomNames } from "../../src/engine/bedClaims";
import { roomDisplayName } from "../../src/domain/house";

/**
 * ORW-1666 (slice 2a): the reading hands the engine a swap ask or a bed near a houseguest as a structured ask, by id: that IS the intent (the words are not read for one). Setup as ORW-1179.
 * Original header: the player's bed changes only on the player's own act (a claim, a trade they asked for and the owner agreed, the leftover at their first bedtime). A remark, a look, a seat, someone
 * else's trade or a question never moves them; a stray change is put back; every change writes a journal line. Roles only.
 */
type Live = { playedGame?: boolean; beds?: BedsState };
const liveOf = (s: GameSessionAdapter) => (s as unknown as { live: Live }).live;
const relOf = (s: GameSessionAdapter) => (s as unknown as { rel: { edge(a: string, b: string): { affinity: number; trust: number } } }).rel;
const phaseOf = (s: GameSessionAdapter) => (s as unknown as { phase: string }).phase;
const nameOf = (s: GameSessionAdapter, id: string) => s.getGameState().house.find((h) => h.id === id)!.name;

function seated() {
  const s = new GameSessionRegistry().sandboxFor(`orw1179-${Math.random()}`).session as GameSessionAdapter;
  s.createCharacter({ playerName: "P", seed: 7 });
  liveOf(s).playedGame = true;
  for (let i = 0; i < 40 && phaseOf(s) === "premiere"; i++) { const v = s.advanceGame(); if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req)); }
  s.setBedMoveChance(0);
  s.bedsTick();
  const living = new Set(s.livingIds());
  const room = roomOfBed(freeBeds(liveOf(s).beds!, living)[0]!);
  s.resolvePlayerMove({ text: `I'll take a bed in ${roomDisplayName(room)}.` });
  const beds = liveOf(s).beds!;
  expect(beds.owner["player"], "positive control: the player's own claim lands").toBeDefined();
  const owner = Object.keys(beds.owner).find((o) => o !== "player" && roomOfBed(beds.owner[o]!) === roomOfBed(beds.owner["player"]!))!;
  for (const o of Object.keys(beds.owner)) if (o !== "player") relOf(s).edge(o, "player").affinity = 0.95; // everyone would say yes to a swap
  return { s, beds, owner };
}


describe("ORW-1666: the reading's structured swap and near asks", () => {
  it("a swap ask by id swaps with an owner who agrees, with words that name no one", () => {
    const { s, beds, owner } = seated();
    const theirs = beds.owner[owner]!;
    s.resolvePlayerMove({ text: "mind if we trade?", bed: { kind: "swap", who: owner } });
    expect(beds.owner["player"]).toBe(theirs);
  });
  it("a swap with someone who is not a living houseguest changes nothing", () => {
    const { s, beds } = seated();
    const mine = beds.owner["player"];
    s.resolvePlayerMove({ text: "swap?", bed: { kind: "swap", who: "npc:999" } });
    expect(beds.owner["player"]).toBe(mine);
  });
  it("a bed near a houseguest puts the player in their room when a bed is free there, with words that name no one", () => {
    const { s, beds, owner } = seated();
    const room = roomOfBed(beds.owner[owner]!);
    s.resolvePlayerMove({ text: "put me by them", bed: { kind: "near", who: owner } });
    expect(roomOfBed(beds.owner["player"]!)).toBe(room);
  });
});
