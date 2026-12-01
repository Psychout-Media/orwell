import { describe, it, expect, afterEach } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER } from "../../src/domain/ids";

/** ORW-1160 / ORW-1251 (review fixes): the record of moves the narration made is kept in the saved game state, and a move counts as shown only when the reply that voiced it was delivered. Roles only. */
afterEach(() => GameSessionAdapter.setTimeOfDayEnabled(null));

type Priv = { presence: Map<string, string>; live: { shownMoves?: Record<string, string> } };
function setup() {
  GameSessionAdapter.setTimeOfDayEnabled(false);
  const sb = new GameSessionRegistry().sandboxFor(`narr-moves-${Math.random()}`);
  const g = sb.session;
  g.createCharacter({ playerName: "P", archetype: "floater", seed: 11 });
  g.advanceGame();
  const p = g as unknown as Priv;
  const npcs = g.livingIds().filter((i) => i !== PLAYER);
  for (const n of npcs) p.presence.set(n, "bathroom");
  p.presence.set(PLAYER, "living-room");
  g.noteMessage({ messageId: "m1" });
  return { g, p, npcs, nameOf: (id: string) => (g as unknown as { nameOf(i: string): string }).nameOf(id) };
}
const changed = (g: GameSessionAdapter, seen: unknown) => g.getMomentPrompt({ brief: { seen: seen as never } }).showBrief!.text;
const SHOW = /Show in this reply/;

describe("narrated moves: shown only when the reply that voiced them was delivered (ORW-1160 review)", () => {
  it("a move made by narration and not yet delivered is still announced next brief", () => {
    const { g, p, npcs } = setup();
    const [a] = npcs; p.presence.set(a!, "living-room");
    const first = g.getMomentPrompt({ brief: {} }).showBrief!;
    g.recordHouseguestMove(a!, "bathroom"); // the narration sent them out; the reply never reached the player
    expect(changed(g, first.seen)).toMatch(SHOW);
  });
  it("a delivered reply that names the houseguest makes the move shown (not announced again)", () => {
    const { g, p, npcs, nameOf } = setup();
    const [a] = npcs; p.presence.set(a!, "living-room");
    const first = g.getMomentPrompt({ brief: {} }).showBrief!;
    g.recordHouseguestMove(a!, "bathroom");
    g.noteReplyDelivered({ text: `${nameOf(a!)} gathers her things and heads out.` });
    expect(changed(g, first.seen)).not.toMatch(SHOW);
  });
  it("a regenerated reply that never names them does not hide the exit", () => {
    const { g, p, npcs } = setup();
    const [a] = npcs; p.presence.set(a!, "living-room");
    const first = g.getMomentPrompt({ brief: {} }).showBrief!;
    g.recordHouseguestMove(a!, "bathroom"); // attempt one voiced it, was replaced
    g.noteReplyDelivered({ text: "The room hums quietly and the afternoon drifts on." }); // the delivered reply omits it
    expect(changed(g, first.seen)).toMatch(SHOW);
  });
  it("the shown record is kept in the saved state and survives a restart; a pending one does not", () => {
    const { g, p, npcs, nameOf } = setup();
    const [a, b] = npcs; p.presence.set(a!, "living-room"); p.presence.set(b!, "living-room");
    const first = g.getMomentPrompt({ brief: {} }).showBrief!;
    g.recordHouseguestMove(a!, "bathroom");
    g.noteReplyDelivered({ text: `${nameOf(a!)} leaves.` });
    g.recordHouseguestMove(b!, "bathroom"); // pending: never delivered
    expect(p.live.shownMoves?.[a!]).toBe("out");
    expect(p.live.shownMoves?.[b!]).toBeUndefined();
    const g2 = new GameSessionAdapter(); // an engine restart: the saved state comes back, the memory-only pending record does not
    g2.restore(JSON.parse(JSON.stringify(g.snapshot())));
    expect((g2 as unknown as Priv).live.shownMoves?.[a!]).toBe("out");
    const t = changed(g2, first.seen);
    expect(t).not.toContain(`${nameOf(a!)} left`);
    expect(t).toContain(`${nameOf(b!)} left`);
  });
  it("the brief names the handed-over exits and entrances so the presence check can excuse them", () => {
    const { g, p, npcs, nameOf } = setup();
    const [a, b] = npcs; p.presence.set(a!, "living-room");
    const first = g.getMomentPrompt({ brief: {} }).showBrief!;
    p.presence.set(a!, "bathroom"); p.presence.set(b!, "living-room");
    const sb = g.getMomentPrompt({ brief: { seen: first.seen } }).showBrief as unknown as { handedOver?: { left: string[]; arrived: string[] } };
    expect(sb.handedOver?.left).toEqual([nameOf(a!)]);
    expect(sb.handedOver?.arrived).toEqual([nameOf(b!)]);
  });
});

describe("reading the shown moves is side-effect free within a turn (ORW-1160 round 4)", () => {
  it("building the brief twice in one turn announces the same, and the shown move stays hidden both times", () => {
    const { g, p, npcs, nameOf } = setup();
    const [a, b] = npcs; p.presence.set(a!, "living-room"); p.presence.set(b!, "living-room");
    const first = g.getMomentPrompt({ brief: {} }).showBrief!;
    g.recordHouseguestMove(a!, "bathroom");
    g.noteReplyDelivered({ text: `${nameOf(a!)} leaves.` });
    p.presence.set(b!, "bathroom");
    const one = changed(g, first.seen);
    expect(p.live.shownMoves?.[a!]).toBe("out"); // still saved after the first read
    const two = changed(g, first.seen);
    expect(two).toBe(one);
    expect(two).not.toContain(`${nameOf(a!)} left`);
    expect(two).toContain(`${nameOf(b!)} left`);
  });
  it("the previous turn's shown moves are cleared when the next reply is delivered", () => {
    const { g, p, npcs, nameOf } = setup();
    const [a] = npcs; p.presence.set(a!, "living-room");
    g.getMomentPrompt({ brief: {} });
    g.recordHouseguestMove(a!, "bathroom");
    g.noteReplyDelivered({ text: `${nameOf(a!)} leaves.` });
    expect(p.live.shownMoves?.[a!]).toBe("out");
    g.noteReplyDelivered({ text: "Nothing else happens." });
    expect(p.live.shownMoves ?? {}).toEqual({});
  });
});
