import { describe, it, expect } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { HOUSE_THEMES } from "../../src/engine/data/houseThemes";
import { themedRoomAliases } from "../../src/engine/roomLabels";
import { claimBed } from "../../src/engine/beds";
import { freeBedIn } from "../../src/engine/bedClaims";
import type { Room } from "../../src/domain/house";

/**
 * ORW-1008: a themed room name resolves (and "the X room" for "the X Bedroom"). ORW-1300 slice 2: the engine no longer reads the player's words for a move, so the affiliation / negation / future / quoted classes
 * (all text-only) are gone; the move itself is `movePlayer(room)` with the room the turn's reading named. Season: ocean-depths (bedroom-b is "the deep bedroom").
 */
const THEME = "ocean-depths";

function session(here: Room): GameSessionAdapter {
  const s = new GameSessionAdapter();
  s.createCharacter({ playerName: "The Player", seed: 31 });
  const live = (s as unknown as { live: { champagneCircle?: string; playedGame?: boolean; houseTheme?: string; beds?: { owner: Record<string, string>; claims: unknown[] } } }).live;
  live.champagneCircle = undefined;
  live.houseTheme = THEME;
  live.playedGame = true;
  const beds = (s as unknown as { ensureBeds(): { owner: Record<string, string>; claims: unknown[] } }).ensureBeds()!;
  const living = new Set(s.livingIds());
  delete beds.owner["player"];
  const spot = freeBedIn(beds as never, "bedroom-b", living);
  if (spot) claimBed(beds as never, "player", spot, 1, "move-in", living);
  s.movePlayer(here);
  return s;
}

describe("ORW-1008: a themed room name moves the player (real movePlayer)", () => {
  it.each([["the deep bedroom", "bedroom-b"], ["the deep room", "bedroom-b"], ["the coral reef room", "bedroom-a"], ["the wreck bedroom", "bedroom-c"], ["the sandbar", "backyard"]] as const)("%s", (name, to) => {
    const s = session("bathroom");
    s.movePlayer(name);
    expect(s.whereabouts()!.room).toBe(to);
  });

  it("the HOUSE theme library: every bedroom answers to 'the <head> room' where its name ends in Bedroom", () => {
    for (const t of HOUSE_THEMES) {
      const al = new Map(themedRoomAliases(t.id));
      for (const [alias, room] of al) if (alias.endsWith(" bedroom") && !alias.startsWith("the ")) {
        const head = alias.replace(/ bedroom$/, "");
        const want = al.get(`${head} room`);
        if (want !== undefined) expect(want, `${t.id}: ${head} room`).toBe(room);
      }
    }
  });
});
