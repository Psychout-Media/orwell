import { describe, it, expect, afterEach } from "vitest";
import { TOAST_BATCH } from "../../src/engine/premiereEntrances";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER } from "../../src/domain/ids";

/**
 * ORW-1175 (Ryne prod 11-28): the champagne circle gathered nobody. The narrator voiced the whole house in one ring while the engine had most of them in other rooms.
 * When the circle convenes the engine moves every active houseguest and the player into the living room and holds them there until the circle closes.
 */
afterEach(() => GameSessionAdapter.setTimeOfDayEnabled(null));
type Internals = { presence: Map<string, string>; live: { champagneCircle?: string; premiereEntrance?: { stage: string } } };
const SCATTER = ["kitchen", "bathroom", "bedroom-a", "bedroom-b", "backyard", "lounge", "hoh-room", "storage-room"];

function circleSession() {
  GameSessionAdapter.setTimeOfDayEnabled(false);
  const sb = new GameSessionRegistry().sandboxFor(`circle-1175-${Math.random()}`);
  sb.session.setPremiereEntrancesEnabled(true);
  sb.session.createCharacter({ playerName: "The Player", archetype: "floater", seed: 21 });
  const s = sb.session as unknown as Internals;
  (s.live as { playedGame?: boolean }).playedGame = true; // a person is playing: the circle moves the house for real
  return { sb, s };
}
function runToCircle(sb: ReturnType<typeof circleSession>["sb"], s: Internals) {
  for (let i = 0; i < 60 && s.live.champagneCircle !== "gathered"; i++) sb.session.advanceGame();
}

describe("the champagne circle gathers the house (ORW-1175)", () => {
  it("moves every active houseguest and the player into the living room when the circle convenes, and holds them", () => {
    const { sb, s } = circleSession();
    runToCircle(sb, s);
    expect(s.live.champagneCircle).toBe("gathered");
    const npcs = sb.session.livingIds().filter((i) => i !== PLAYER);
    npcs.forEach((id, i) => s.presence.set(id, SCATTER[i % SCATTER.length]!));
    s.presence.set(PLAYER, "kitchen");
    sb.session.presenceTick(); // the off-screen tick scatters the house; a held circle re-pins it
    const w = sb.session.whereabouts()!;
    expect(w.room).toBe("living-room");
    for (const id of npcs) expect(s.presence.get(id)).toBe("living-room");
    expect(s.presence.get(PLAYER)).toBe("living-room");
    for (let i = 0; i < 4; i++) sb.session.presenceTick();
    for (const id of npcs) expect(s.presence.get(id)).toBe("living-room"); // nobody wanders off while the circle runs
  });
  it("the instant the last entrance convenes the circle, the engine already has everyone in the living room (no scatter needed), and the narrator's ring equals engine presence", () => {
    const { sb, s } = circleSession();
    runToCircle(sb, s);
    const npcs = sb.session.livingIds().filter((i) => i !== PLAYER);
    const inLiving = npcs.filter((id) => s.presence.get(id) === "living-room").length;
    expect(inLiving).toBe(npcs.length);
    const w = sb.session.whereabouts()!;
    expect(w.present.length).toBe(inLiving);
    expect(w.counts?.room ?? w.present.length + 1).toBe(npcs.length + 1);
  });
});

describe("the gather is voiced as walk-ins (ORW-1175)", () => {
  type Wa = { sinceSend?: { arrived: string[]; departed: string[] }; present: { id: string; name: string }[]; counts?: { room: number; house: number }; houseEvent?: { kind: string; room?: string } };
  function scatteredCircle() {
    const { sb, s } = circleSession();
    for (let i = 0; i < 80 && s.live.champagneCircle !== "gathered"; i++) {
      // the house wanders off between every step of the entrances, so the last arrival finds them in other rooms
      const before = new Map(s.presence);
      sb.session.livingIds().filter((id) => id !== PLAYER).forEach((id, k) => { if (before.get(id) === "living-room") { s.presence.set(id, SCATTER[k % SCATTER.length]!); } });
      sb.session.advanceGame();
    }
    return { sb, s };
  }
  it("tells the narrator who the gather walked in (SINCE YOU SPOKE arrived), and the first-toast room count is the whole house", () => {
    const { sb, s } = scatteredCircle();
    expect(s.live.champagneCircle).toBe("gathered");
    const w = sb.session.whereabouts() as unknown as Wa;
    const arrived = w.sinceSend?.arrived ?? [];
    expect(arrived.length).toBeGreaterThan(0);
    expect(w.sinceSend?.departed).toEqual([]);
    for (const n of arrived) expect(w.present.map((p) => p.name)).toContain(n); // told as arrivals only while they are really in the room
    expect(w.counts!.room).toBe(w.counts!.house); // the room count at the first toast is the whole house
    expect(w.houseEvent).toMatchObject({ kind: "champagne-circle", room: "living-room" });
  });
  it("is told once: the player's next message clears the walk-ins", () => {
    const { sb } = scatteredCircle();
    expect((sb.session.whereabouts() as unknown as Wa).sinceSend?.arrived.length).toBeGreaterThan(0);
    sb.session.noteMessage({ messageId: "m-1175-next" });
    expect((sb.session.whereabouts() as unknown as Wa).sinceSend).toBeUndefined();
  });
  it("a house already seated in the living room has nobody to voice", () => {
    const { sb, s } = circleSession();
    runToCircle(sb, s);
    sb.session.noteMessage({ messageId: "m-1175-seated" });
    expect((sb.session.whereabouts() as unknown as Wa).sinceSend).toBeUndefined();
  });
});

describe("the circle's hold always has an exit (ORW-1175)", () => {
  type Pe = { stage: string; order: string[]; spoke: unknown[] };
  const live = (s: Internals) => s.live as unknown as { champagneCircle?: string; premiereEntrance?: Pe };
  const houseMoves = (sb: ReturnType<typeof circleSession>["sb"], s: Internals): boolean => {
    for (let i = 0; i < 40; i++) {
      sb.session.presenceTick();
      if (sb.session.livingIds().some((id) => id !== PLAYER && s.presence.get(id) !== "living-room")) return true;
    }
    return false;
  };
  it("a convened circle the narrator never closes is released by the player's messages within the toast's pacing bound, and the house moves again", () => {
    const { sb, s } = circleSession();
    runToCircle(sb, s);
    expect(live(s).champagneCircle).toBe("gathered");
    const speakers = ["host", ...live(s).premiereEntrance!.order].length;
    const bound = Math.ceil(speakers / TOAST_BATCH) + 3; // TOAST_BATCH per advance (one speaker since ORW-1131), one closing advance, 2 slack: the engine's own formula
    let n = 0;
    while (live(s).champagneCircle === "gathered" && n < bound + 5) { sb.session.noteMessage({ messageId: `m-cap-${n}` }); n++; } // no advanceGame at all
    expect(live(s).champagneCircle).toBe("done");
    expect(n).toBeLessThanOrEqual(bound);
    expect(live(s).premiereEntrance!.stage).toBe("done");
    expect(houseMoves(sb, s)).toBe(true);
  });
  it("releases one message after every toast is done, without the closing advance", () => {
    const { sb, s } = circleSession();
    runToCircle(sb, s);
    const pe = live(s).premiereEntrance!;
    const all = 1 + pe.order.length;
    for (let i = 0; i < 40 && pe.spoke.length < all; i++) sb.session.advanceGame(); // the toast flow runs; the closing advance is never made
    expect(pe.spoke.length).toBeGreaterThanOrEqual(all);
    expect(live(s).champagneCircle).toBe("gathered");
    sb.session.noteMessage({ messageId: "m-cap-done-1" });
    expect(live(s).champagneCircle).toBe("gathered"); // a whole message with every toast done first: the narrator's own closing advance is never pre-empted
    sb.session.noteMessage({ messageId: "m-cap-done-2" });
    expect(live(s).champagneCircle).toBe("done");
    expect(houseMoves(sb, s)).toBe(true);
  });
  it("a toast that keeps moving is never cut off: a batch every few messages keeps the circle held past the stall bound", () => {
    const { sb, s } = circleSession();
    runToCircle(sb, s);
    const pe = live(s).premiereEntrance!;
    const speakers = 1 + pe.order.length;
    const bound = Math.ceil(speakers / 2) + 3;
    let n = 0;
    for (; n < bound * 2 && pe.spoke.length < speakers - 2; n++) {
      if (n % 5 === 4) sb.session.advanceGame(); // the narrator advances the toast every fifth message: slow, but moving
      sb.session.noteMessage({ messageId: `m-slow-${n}` });
      expect(live(s).champagneCircle, `message ${n}`).toBe("gathered");
    }
    expect(n).toBeGreaterThan(bound); // it lasted longer than the stall bound without being cut
  });
  it("one message into the circle leaves it held (the cap never cuts a circle early)", () => {
    const { sb, s } = circleSession();
    runToCircle(sb, s);
    sb.session.noteMessage({ messageId: "m-cap-a" });
    expect(live(s).champagneCircle).toBe("gathered"); // well inside the bound
  });
  it("the legacy circle (no staged entrances) is released within 4 messages too", () => {
    GameSessionAdapter.setTimeOfDayEnabled(false);
    const sb = new GameSessionRegistry().sandboxFor(`circle-1175-legacy-${Math.random()}`);
    sb.session.setPremiereEntrancesEnabled(false);
    sb.session.createCharacter({ playerName: "The Player", archetype: "floater", seed: 21 });
    const s = sb.session as unknown as Internals;
    expect(live(s).champagneCircle).toBe("gathered");
    let n = 0;
    while (live(s).champagneCircle === "gathered" && n < 10) { sb.session.noteMessage({ messageId: `m-leg-${n}` }); n++; }
    expect(live(s).champagneCircle).toBe("done");
    expect(n).toBeLessThanOrEqual(4);
  });
});

describe("the circle's hold wins over the conversation tether and a private talk (ORW-1175 + ORW-1159/1169)", () => {
  it("a houseguest tethered to the player in another room, and a private talk lock, are still gathered and held in the living room while the circle is convened", () => {
    const { sb, s } = circleSession();
    runToCircle(sb, s);
    const a = s as unknown as { tetherMark(ids: string[]): void; live: { talkHold?: unknown } };
    const npcs = sb.session.livingIds().filter((i) => i !== PLAYER);
    const [x, y] = [npcs[0]!, npcs[1]!];
    s.presence.set(PLAYER, "kitchen"); s.presence.set(x, "kitchen"); s.presence.set(y, "kitchen");
    a.tetherMark([x, y]); // both are in a live talk with the player in the kitchen
    (a.live as { talkHold?: unknown }).talkHold = { npc: x, room: "kitchen", until: 1e9, private: true, scene: true }; // and one is a private talk
    for (let i = 0; i < 6; i++) {
      sb.session.presenceTick();
      expect(s.presence.get(PLAYER)).toBe("living-room");
      expect(s.presence.get(x)).toBe("living-room");
      expect(s.presence.get(y)).toBe("living-room");
    }
    const w = sb.session.whereabouts()!;
    expect(w.room).toBe("living-room");
    expect(w.present.map((p) => p.id)).toEqual(expect.arrayContaining([x, y]));
  });
});

describe("ORW-1560: walking to a bedroom once every toast is done", () => {
  type Pe = { stage: string; order: string[]; spoke: unknown[] };
  const live = (s: Internals) => s.live as unknown as { champagneCircle?: string; premiereEntrance: Pe };
  it("closes the spent circle and walks the player in", () => {
    const { sb, s } = circleSession();
    runToCircle(sb, s);
    const pe = live(s).premiereEntrance;
    for (let i = 0; i < 40 && pe.spoke.length < 1 + pe.order.length; i++) sb.session.advanceGame();
    expect(live(s).champagneCircle).toBe("gathered");
    const w = sb.session.movePlayer("bedroom-a");
    expect(w?.moveRefused).toBeUndefined();
    expect(w?.room).toBe("bedroom-a");
    expect(live(s).champagneCircle).toBe("done");
  });
  it("keeps the doors locked while toasts are still to come", () => {
    const { sb, s } = circleSession();
    runToCircle(sb, s);
    const w = sb.session.movePlayer("bedroom-a");
    expect(w?.moveRefused?.reason).toBe("bedroom-locked");
    expect(live(s).champagneCircle).toBe("gathered");
  });
});
