import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { areAdjacent, type Room } from "../../src/domain/house";
import { tourWalkLegs, TOUR_ENTRY_ROOM } from "../../src/engine/houseTour";
import { WALK_MINUTES_PER_ROOM } from "../../src/engine/sleepConstants";

/**
 * ORW-1568 (0206 "left for later", owner decision 2026-12-08: "I like 1 and 2"): on the tour the houseguests WALK to the common area room by room along the floor plan, each room costing the walking time of
 * ORW-1280 (2 game minutes), instead of jumping there; a houseguest walks in through the front door. Roles only.
 */
type Move = { id: string; from: string; to: string; source: string; minute: number };

/** A played game with the tour on, every engine move of a houseguest logged with the room it left. Driven only by player messages (the game clock paces the entrances). */
function playTour(seed: number, opts: { alone?: Room; messageIds?: (i: number) => string } = {}): { s: GameSessionAdapter; moves: Move[]; arrivals: Array<{ id: string }>; playerInMinute: number | null; heldFrom: number } {
  const s = new GameSessionRegistry().sandboxFor(`walk-${seed}`).session as GameSessionAdapter;
  s.setPremiereEntrancesEnabled(true);
  s.setBedRushEnabled(true);
  s.setHouseTourEnabled(true);
  s.createCharacter({ playerName: "The Player", seed });
  const a = s as unknown as {
    presence: Map<string, string>; live: { premiereEntrance: { stage: string; order: string[]; arrived: number }; talkHold?: unknown }; inGameAbsHour(): number | undefined; absHour(): number;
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
  let playerInMinute: number | null = null;
  let heldFrom = -1;
  for (let i = 1; i < 60 && a.live.premiereEntrance.stage === "entrances"; i++) {
    const before = a.live.premiereEntrance.arrived;
    s.noteMessage({ messageId: opts.messageIds ? opts.messageIds(i) : `m${i}` });
    s.whereabouts();
    const pe = a.live.premiereEntrance;
    for (let k = before; k < pe.arrived; k++) {
      const id = pe.order[k]!;
      if (id !== "player") arrivals.push({ id });
      else playerInMinute = Math.round((a.inGameAbsHour() ?? 0) * 60);
    }
    if (opts.alone && playerInMinute !== null && heldFrom < 0) {
      // the player has gone off alone into `opts.alone` (the room is held closed to everyone, ORW-1167); whoever stood there has stepped out
      for (const [id, room] of a.presence) if (id !== "player" && room === opts.alone) a.presence.set(id, "living-room");
      a.presence.set("player", opts.alone);
      a.live.talkHold = { npc: "player", room: opts.alone, until: a.absHour() + 1000, private: true, alone: true };
      heldFrom = moves.length;
    }
  }
  return { s, moves, arrivals, playerInMinute, heldFrom };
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
      const { moves, playerInMinute } = playTour(seed);
      const walks = moves.filter((m) => m.source === "tour");
      expect(playerInMinute, "the player walked in").not.toBeNull();
      expect(walks.length, "the houseguests walk on the tour").toBeGreaterThan(0);
      for (const m of walks) expect(areAdjacent(m.from as Room, m.to as Room), `${m.from} -> ${m.to} is one step on the floor plan`).toBe(true);
      // the rate, cumulative: after the player's walk-in (where those already inside stand at their spots at once), a houseguest has stepped no more rooms by a minute than the
      // game minutes since then allow. The step budget is accounted in whole rooms from a mark at most one minute behind the walk-in, hence the + 1.
      const byId = new Map<string, Move[]>();
      for (const m of walks) byId.set(m.id, [...(byId.get(m.id) ?? []), m]);
      let passedThrough = 0;
      let paced = 0;
      for (const list of byId.values()) {
        const after = list.filter((m) => m.minute > playerInMinute!);
        for (const m of after) {
          const stepsBy = after.filter((x) => x.minute <= m.minute).length;
          expect(stepsBy, "no more rooms than the game minutes since the walk-in allow").toBeLessThanOrEqual(Math.floor((m.minute - playerInMinute! + 1) / WALK_MINUTES_PER_ROOM));
          paced++;
        }
        for (let i = 1; i < list.length; i++) if (list[i]!.from === list[i - 1]!.to && list[i]!.minute >= list[i - 1]!.minute) passedThrough++;
      }
      expect(paced, "some steps were taken after the walk-in, so the rate was checked").toBeGreaterThan(0);
      expect(passedThrough, "somebody walked on through a room they had stepped into").toBeGreaterThan(0);
    });
  }

  it("a houseguest walks in through the front door: their first room inside is the living room, and they do not walk on in the same instant", () => {
    for (const seed of [7, 11]) {
      const { moves, arrivals } = playTour(seed);
      expect(arrivals.length).toBeGreaterThan(0);
      let checked = 0;
      for (const { id } of arrivals) {
        const entry = moves.find((m) => m.id === id && (m.source === "tour-arrival" || m.source === "tour"));
        if (!entry) continue; // already standing by the door when they walked in
        checked++;
        if (entry.source === "tour-arrival") {
          expect(entry.to).toBe(TOUR_ENTRY_ROOM);
          const next = moves.find((m) => m.id === id && m !== entry && m.source === "tour");
          if (next) expect(next.minute, "the first step on from the door is a later step").toBeGreaterThan(entry.minute);
        } else expect(entry.from, "with no arrival move they were already in the living room").toBe(TOUR_ENTRY_ROOM);
      }
      expect(checked, `seed ${seed}: at least one arrival was checked at the door`).toBeGreaterThan(0);
    }
  });

  // ORW-1568 review (#4304)
  it("a walker never passes through a room the player went off into alone: they wait before it (the room is held closed to everyone)", () => {
    let walksNear = 0;
    for (const seed of [7, 11, 21, 3, 5]) {
      const { moves, heldFrom } = playTour(seed, { alone: "kitchen" });
      expect(heldFrom, "the player went off alone").toBeGreaterThanOrEqual(0);
      const later = moves.slice(heldFrom).filter((m) => m.source === "tour");
      walksNear += later.length;
      for (const m of later) expect(m.to, `seed ${seed}: a tour walk entered the room kept closed`).not.toBe("kitchen");
    }
    expect(walksNear, "houseguests kept walking on the tour while the room was held").toBeGreaterThan(0);
  });

  it("the walking time keeps running past the 256 remembered message ids (no clock: one step of message time per message)", () => {
    const s = new GameSessionRegistry().sandboxFor("walk-cap").session as GameSessionAdapter;
    s.createCharacter({ playerName: "The Player", seed: 7 });
    const a = s as unknown as { inGameAbsHour(): number | undefined; tourWalkSteps(): number };
    a.inGameAbsHour = () => undefined;
    for (let i = 0; i < 256; i++) s.noteMessage({ messageId: `cap-${i}` });
    a.tourWalkSteps();
    for (let i = 256; i < 300; i++) s.noteMessage({ messageId: `cap-${i}` });
    expect(a.tourWalkSteps(), "later messages still give walking steps").toBeGreaterThan(0);
  });
});
