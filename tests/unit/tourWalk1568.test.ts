import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { areAdjacent, type Room } from "../../src/domain/house";
import { tourWalkLegs, TOUR_ENTRY_ROOM } from "../../src/engine/houseTour";
import { WALK_MINUTES_PER_ROOM } from "../../src/engine/sleepConstants";

/**
 * ORW-1568 (0206 "left for later", Ryne 2026-12-08: "I like 1 and 2"): on the tour the houseguests WALK to the common area room by room along the floor plan, each room costing the walking time of
 * ORW-1280 (2 game minutes), instead of jumping there; a houseguest walks in through the front door. Roles only.
 */
type Move = { id: string; from: string; to: string; source: string; minute: number };

/** A played game with the tour on, every engine move of a houseguest logged with the room it left. Driven only by player messages (the game clock paces the entrances). */
function playTour(seed: number): { s: GameSessionAdapter; moves: Move[]; arrivals: Array<{ id: string }> } {
  const s = new GameSessionRegistry().sandboxFor(`walk-${seed}`).session as GameSessionAdapter;
  s.setPremiereEntrancesEnabled(true);
  s.setBedRushEnabled(true);
  s.setHouseTourEnabled(true);
  s.createCharacter({ playerName: "P", seed });
  const a = s as unknown as {
    presence: Map<string, string>; live: { premiereEntrance: { stage: string; order: string[]; arrived: number } }; inGameAbsHour(): number | undefined;
    engineMoveNpc(id: string, to: string, cause: { source: string }, opts?: unknown): boolean;
  };
  const moves: Move[] = [];
  const real = a.engineMoveNpc.bind(a);
  a.engineMoveNpc = (id, to, cause, opts) => {
    const from = a.presence.get(id)!;
    const ok = real(id, to, cause, opts);
    if (ok && from !== to) moves.push({ id, from, to, source: cause.source, minute: Math.round((a.inGameAbsHour() ?? 0) * 60) });
    return ok;
  };
  const arrivals: Array<{ id: string }> = [];
  for (let i = 1; i < 60 && a.live.premiereEntrance.stage === "entrances"; i++) {
    const before = a.live.premiereEntrance.arrived;
    s.noteMessage({ messageId: `m${i}` });
    s.whereabouts();
    const pe = a.live.premiereEntrance;
    for (let k = before; k < pe.arrived; k++) { const id = pe.order[k]!; if (id !== "player") arrivals.push({ id }); }
  }
  return { s, moves, arrivals };
}

describe("ORW-1568 the walk along the floor plan (pure)", () => {
  it("steps one room at a time on the shortest way, the destination last, and never past the steps it has", () => {
    expect(tourWalkLegs("storage-room", "living-room", 1)).toEqual(["kitchen"]);
    expect(tourWalkLegs("storage-room", "living-room", 5)).toEqual(["kitchen", "living-room"]);
    expect(tourWalkLegs("living-room", "backyard", 2)).toEqual(["kitchen", "backyard"]);
    expect(tourWalkLegs("kitchen", "kitchen", 3)).toEqual([]);
    expect(tourWalkLegs("living-room", "kitchen", 0)).toEqual([]);
    expect(TOUR_ENTRY_ROOM).toBe("living-room");
  });
});

describe("ORW-1568 on the tour the houseguests walk, they never jump", () => {
  for (const seed of [7, 11, 21]) {
    it(`seed ${seed}: every tour move is into a neighbouring room, no faster than one room per ${WALK_MINUTES_PER_ROOM} game minutes, and the house sees walkers pass through rooms`, () => {
      const { moves } = playTour(seed);
      const walks = moves.filter((m) => m.source === "tour");
      expect(walks.length, "the houseguests walk on the tour").toBeGreaterThan(0);
      for (const m of walks) expect(areAdjacent(m.from as Room, m.to as Room), `${m.from} -> ${m.to} is one step on the floor plan`).toBe(true);
      // the rate: within one houseguest's walk, the n-th step is never earlier than allowed by the minutes since their first step of the pass
      const byId = new Map<string, Move[]>();
      for (const m of walks) byId.set(m.id, [...(byId.get(m.id) ?? []), m]);
      let passedThrough = 0;
      for (const list of byId.values()) {
        const perMinute = new Map<number, number>();
        for (const m of list) perMinute.set(m.minute, (perMinute.get(m.minute) ?? 0) + 1);
        const minutes = [...perMinute.keys()].sort((x, y) => x - y);
        for (let i = 1; i < minutes.length; i++) expect(perMinute.get(minutes[i]!)!, "no more rooms than the minutes since the last steps allow").toBeLessThanOrEqual(Math.floor((minutes[i]! - minutes[i - 1]!) / WALK_MINUTES_PER_ROOM));
        for (let i = 1; i < list.length; i++) if (list[i]!.from === list[i - 1]!.to && list[i]!.minute >= list[i - 1]!.minute) passedThrough++;
      }
      expect(passedThrough, "somebody walked on through a room they had stepped into").toBeGreaterThan(0);
    });
  }

  it("a houseguest walks in through the front door: their first room inside is the living room, and they do not walk on in the same instant", () => {
    for (const seed of [7, 11]) {
      const { moves, arrivals } = playTour(seed);
      expect(arrivals.length).toBeGreaterThan(0);
      for (const { id } of arrivals) {
        const entry = moves.find((m) => m.id === id && (m.source === "tour-arrival" || m.source === "tour"));
        if (!entry) continue; // already standing by the door when they walked in
        if (entry.source === "tour-arrival") {
          expect(entry.to).toBe(TOUR_ENTRY_ROOM);
          const next = moves.find((m) => m.id === id && m !== entry && m.source === "tour");
          if (next) expect(next.minute, "the first step on from the door is a later step").toBeGreaterThan(entry.minute);
        } else expect(entry.from, "with no arrival move they were already in the living room").toBe(TOUR_ENTRY_ROOM);
      }
    }
  });
});
