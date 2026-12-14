import { advancePremiere } from "../support/premiereAdvance";
import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { renderGameContext } from "../../src/engine/momentPrompts";
import { roomsBetween, type Room } from "../../src/domain/house";
import { arrivalSpotFor } from "../../src/engine/houseTour";

/** ORW-1220 / ORW-1221 - the player's own walk-in is told to the narrator from the REAL engine payload, and the tour does not re-roll the house on every player message. Roles only. */
type Live = { premiereEntrance: { order: string[]; arrived: number; playerPos: number } };
const liveOf = (s: GameSessionAdapter) => (s as unknown as { live: Live }).live;
let n = 0;
function start(seed: number): GameSessionAdapter {
  const s = new GameSessionRegistry().sandboxFor(`t1220-${n++}`).session as GameSessionAdapter;
  s.setPremiereEntrancesEnabled(true);
  s.setBedRushEnabled(true);
  s.setHouseTourEnabled(true);
  s.createCharacter({ playerName: "P", seed });
  s.noteMessage({ messageId: "m0" });
  return s;
}
const seedWithLateArrivals = (): number => [3, 5, 7, 9, 11, 13, 17, 19, 23].find((x) => { const t = start(x); const pe = liveOf(t).premiereEntrance; return pe.playerPos >= 3 && pe.playerPos < pe.order.length - 3; })!;

describe("ORW-1220: the player's own entrance reaches the narrator", () => {
  it("the engine's entrance payload for the player's walk-in makes the moment context say THIS ARRIVAL IS THE PLAYER", () => {
    const s = start(seedWithLateArrivals());
    const pe = liveOf(s).premiereEntrance;
    for (let i = 0; i < 30 && pe.arrived <= pe.playerPos; i++) advancePremiere(s);
    expect(pe.arrived).toBe(pe.playerPos + 1);
    const view = s.getGameState();
    const ent = view.premiere?.entrance as unknown as { playerJustEntered?: boolean; playerInside: boolean; tour?: { open: boolean } };
    expect(ent.playerJustEntered, "the engine's own field").toBe(true);
    expect(ent.tour?.open).toBe(true); // the tour branch is the one that used to swallow it
    expect(renderGameContext(view)).toContain("THIS ARRIVAL IS THE PLAYER");
  });
  it("one arrival later the player's entrance is no longer announced", () => {
    const s = start(seedWithLateArrivals());
    const pe = liveOf(s).premiereEntrance;
    for (let i = 0; i < 30 && pe.arrived <= pe.playerPos; i++) advancePremiere(s);
    advancePremiere(s);
    expect(renderGameContext(s.getGameState())).not.toContain("THIS ARRIVAL IS THE PLAYER");
  });
});

describe("ORW-1221: the tour does not re-roll the house on a player message", () => {
  it("every arrived houseguest stays where they are across player messages while the arrival count is unchanged, and across an arrival", () => {
    const s = start(seedWithLateArrivals());
    const pe = liveOf(s).premiereEntrance;
    for (let i = 0; i < 30 && pe.arrived <= pe.playerPos; i++) advancePremiere(s);
    const snap = (): string => JSON.stringify([...(s as unknown as { presence: Map<string, string> }).presence.entries()].sort());
    const occ = (): Map<string, string> => (s as unknown as { presence: Map<string, string> }).presence;
    s.whereabouts();
    // messages bring arrivals now (ORW-1524): across every one of them, nobody already placed is re-rolled while the arrivals are still coming.
    // ORW-1568: a houseguest still WALKING to their spot (in through the front door, room by room) moves, but only ever nearer to the one spot they end in; a re-roll would take them elsewhere
    const moved: Array<{ id: string; from: string; to: string; m: number }> = [];
    for (let m = 1; m <= 8 && pe.arrived < pe.order.length - 1; m++) {
      const before = new Map(occ());
      const inside = pe.order.slice(0, pe.arrived);
      s.noteMessage({ messageId: `m${m}` }); s.whereabouts();
      for (const id of inside) if (id !== "player" && before.get(id) !== occ().get(id)) moved.push({ id, from: before.get(id)!, to: occ().get(id)!, m });
    }
    const hops = (a: string, b: string): number => (a === b ? 0 : roomsBetween(a as Room, b as Room).length + 1);
    const seed = (s as unknown as { gameSeed: number }).gameSeed;
    const spot = (id: string): string => arrivalSpotFor(seed, id, pe.order.indexOf(id));
    for (const x of moved) expect(hops(x.to, spot(x.id)), `message ${x.m}: ${x.id} walks nearer to their one spot`).toBeLessThan(hops(x.from, spot(x.id)));
    expect(snap().length).toBeGreaterThan(2);
  });
  it("ORW-1524 (Ryne 12-06, replaces the 12-01 living-room hold): arrivals stand in the open common area, in pockets as the crowd grows", () => {
    const s = start(seedWithLateArrivals());
    const pe = liveOf(s).premiereEntrance;
    const occ = (): Map<string, string> => (s as unknown as { presence: Map<string, string> }).presence;
    const inside = (): string[] => pe.order.slice(0, pe.arrived).filter((id) => id !== "player");
    while (pe.arrived < pe.order.length - 1) {
      advancePremiere(s); s.whereabouts();
      expect(inside().filter((id) => !["living-room", "kitchen", "dining-room"].includes(occ().get(id)!)), `arrived ${pe.arrived} of ${pe.order.length}`).toEqual([]);
    }
    expect(new Set(inside().map((id) => occ().get(id))).size, "more than one pocket").toBeGreaterThan(1);
  });
});

describe("ORW-1226: a scene with four houseguests keeps all four witnesses one message later", () => {
  it("record at message N, noteMessage N+1, record again with the same four: witnessSet holds all four (several seeds)", () => {
    for (const seed of [3, 5, 7, 9, 11, 13, 17, 19, 23, 29, 31, 37]) {
    const sb = new GameSessionRegistry().sandboxFor(`t1226-${n++}`);
    const s = sb.session as GameSessionAdapter;
    s.setPremiereEntrancesEnabled(true);
    s.setBedRushEnabled(true);
    s.setHouseTourEnabled(true);
    s.createCharacter({ playerName: "P", seed });
    (s as unknown as { live: { playedGame?: boolean } }).live.playedGame = true; // a person is playing: the tour places the house
    s.noteMessage({ messageId: "m0" });
    const pe = liveOf(s).premiereEntrance;
    if (pe.playerPos < 4 || pe.playerPos >= pe.order.length - 2) continue; // needs four houseguests to be with the player, and arrivals still to come
    for (let i = 0; i < 30 && pe.arrived <= pe.playerPos; i++) advancePremiere(s);
    s.noteMessage({ messageId: "mN" });
    const four = s.whereabouts()!.present.map((p) => p.id).filter((id) => id !== "player").slice(0, 4);
    expect(four.length, "four houseguests are with the player").toBe(4);
    sb.commands.recordInteraction({ initiator: "player", witnessSet: ["player", ...four], kind: "strategy", content: "scene at N" });
    s.noteMessage({ messageId: "mN1" });
    sb.commands.recordInteraction({ initiator: "player", witnessSet: ["player", ...four], kind: "strategy", content: "scene settled at N+1" });
    const ev = sb.engine.events.queryAll().find((e) => e.content === "scene settled at N+1")!;
    expect(four.filter((id) => !ev.witnessSet.includes(id as never)), `seed ${seed}: witnesses lost`).toEqual([]);
    }
  });
});
