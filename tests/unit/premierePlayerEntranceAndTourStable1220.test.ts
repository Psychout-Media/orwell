import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { renderGameContext } from "../../src/engine/momentPrompts";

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
    for (let i = 0; i < 30 && pe.arrived <= pe.playerPos; i++) s.advanceGame();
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
    for (let i = 0; i < 30 && pe.arrived <= pe.playerPos; i++) s.advanceGame();
    s.advanceGame();
    expect(renderGameContext(s.getGameState())).not.toContain("THIS ARRIVAL IS THE PLAYER");
  });
});

describe("ORW-1221: the tour does not re-roll the house on a player message", () => {
  it("every arrived houseguest stays where they are across player messages while the arrival count is unchanged, and across an arrival", () => {
    const s = start(seedWithLateArrivals());
    const pe = liveOf(s).premiereEntrance;
    for (let i = 0; i < 30 && pe.arrived <= pe.playerPos; i++) s.advanceGame();
    const snap = (): string => JSON.stringify([...(s as unknown as { presence: Map<string, string> }).presence.entries()].sort());
    s.whereabouts();
    const first = snap();
    for (let m = 1; m <= 4; m++) { s.noteMessage({ messageId: `m${m}` }); s.whereabouts(); expect(snap(), `message ${m}`).toBe(first); }
    // an arrival adds a person but moves nobody who was already placed
    const before = new Map((s as unknown as { presence: Map<string, string> }).presence);
    const arrivedBefore = pe.arrived;
    s.advanceGame(); s.whereabouts();
    expect(pe.arrived).toBe(arrivedBefore + 1);
    const after = (s as unknown as { presence: Map<string, string> }).presence;
    const newcomer = pe.order[pe.arrived - 1]; // the one who just walked in is placed for the first time
    const moved = [...before.keys()].filter((k) => k !== newcomer && before.get(k) !== after.get(k));
    expect(moved).toEqual([]);
  });
  it("Ryne's ruling (12-01, ORW-1221): everyone who has arrived stands in the living room until the last arrival is in, then the tour spreads them", () => {
    const s = start(seedWithLateArrivals());
    const pe = liveOf(s).premiereEntrance;
    for (let i = 0; i < 30 && pe.arrived <= pe.playerPos; i++) s.advanceGame();
    const occ = (): Map<string, string> => (s as unknown as { presence: Map<string, string> }).presence;
    const inside = (): string[] => pe.order.slice(0, pe.arrived).filter((id) => id !== "player");
    while (pe.arrived < pe.order.length) {
      s.noteMessage({ messageId: `g${pe.arrived}` });
      s.whereabouts();
      expect(inside().filter((id) => occ().get(id) !== "living-room"), `arrived ${pe.arrived} of ${pe.order.length}`).toEqual([]);
      s.advanceGame();
    }
    s.whereabouts();
    expect(inside().some((id) => occ().get(id) !== "living-room"), "after the last arrival the tour spreads the house").toBe(true);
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
    for (let i = 0; i < 30 && pe.arrived <= pe.playerPos; i++) s.advanceGame();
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
