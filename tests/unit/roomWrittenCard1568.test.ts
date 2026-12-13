import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { HOUSE_ROOMS, type Room } from "../../src/domain/house";
import { acceptHouseThemeDraft, acceptRoomCard, roomCardText, ROOM_CARD_CHARS } from "../../src/engine/roomLabels";
import { advancePremiere } from "../support/premiereAdvance";

/**
 * ORW-1568 (0206 "left for later", owner decision 2026-12-08: "I like 1 and 2"): every room of the season's authored house has its own written card, written by the writer with the house, and the first step into a
 * room hands it to the narrator with the room card (the theme look stays the floor). Roles only.
 */
const cardFor = (r: Room, tag: string): string => `Stepping into the ${r.replace(/-/g, " ")} feels like walking into a ${tag} story: soft light pools on the floor, a low hum fills the air, and one odd object catches the eye.`;
const draft = (tag: string, card: (r: Room) => unknown = (r) => cardFor(r, tag)): unknown => ({
  name: `The ${tag} Inn`, pitch: `An old inn at the end of a snowed-in road, every room lit by a different ${tag}.`,
  rooms: Object.fromEntries(HOUSE_ROOMS.map((r) => [r, { name: `the ${tag} ${r.replace(/-/g, " ")}`, look: "Low beams, a single hanging lamp, and a smell of woodsmoke and old paper.", card: card(r) }])),
});

describe("ORW-1568 the room's own written card is read with the house", () => {
  it("a house written with a card per room keeps each room's card", () => {
    const v = acceptHouseThemeDraft(draft("Pelican"));
    expect(v.accepted).toBe(true);
    for (const r of HOUSE_ROOMS) expect(v.theme!.rooms[r].card, r).toBe(cardFor(r, "Pelican"));
  });
  it("a card out of bounds or with a digit is dropped and counted; the house still stands", () => {
    const v = acceptHouseThemeDraft(draft("Heron", (r) => (r === "kitchen" ? "Too short." : r === "lounge" ? `${cardFor(r, "Heron")} It has 3 chairs.` : cardFor(r, "Heron"))));
    expect(v.accepted).toBe(true);
    expect(v.rejected.card).toBe(2);
    expect(v.theme!.rooms.kitchen.card).toBeUndefined();
    expect(v.theme!.rooms.lounge.card).toBeUndefined();
    expect(v.theme!.rooms.hallway.card).toBeTruthy();
    expect(acceptRoomCard("kitchen", "x".repeat(ROOM_CARD_CHARS.max + 1))).toEqual({ refused: true });
    expect(acceptRoomCard("kitchen", undefined)).toEqual({});
  });
  it("a bedroom card's ordinary prose is never rewritten as a bed count (\"One of the beds ...\" stays as written)", () => {
    const prose = "One of the beds sits under a round window, and two of the cots are pushed together beside a lamp shaped like a lighthouse.";
    for (const r of HOUSE_ROOMS) expect(acceptRoomCard(r, prose).card, r).toBe(prose);
  });
  it("a house written without cards (an older writer, or a library house) carries none: the look stays the floor", () => {
    const v = acceptHouseThemeDraft(draft("Wren", () => undefined));
    expect(v.accepted).toBe(true);
    expect(v.rejected.card).toBeUndefined();
    expect(HOUSE_ROOMS.every((r) => v.theme!.rooms[r].card === undefined)).toBe(true);
    expect(roomCardText("kitchen", undefined)).toBeUndefined();
  });
});

describe("ORW-1568 the first step into a room hands the narrator that room's own written card", () => {
  it("played: the card rides the room card and the narrator's first-visit line, and survives a save round trip", () => {
    const s = new GameSessionRegistry().sandboxFor("written-card").session as GameSessionAdapter;
    s.setPremiereEntrancesEnabled(true);
    s.setBedRushEnabled(true);
    s.setHouseTourEnabled(true);
    s.preSeedCast({ seed: 17 });
    expect(s.recordCastGenesis({ npcs: [], house: draft("Pelican") }).house?.accepted).toBe(true);
    s.createCharacter({ playerName: "The Player", seed: 17 });
    s.noteMessage({ messageId: "m1" });
    const pe = () => (s as unknown as { live: { premiereEntrance: { arrived: number; playerPos: number } } }).live.premiereEntrance;
    for (let i = 0; i < 20 && pe().arrived <= pe().playerPos; i++) advancePremiere(s);
    s.movePlayer("kitchen");
    const card = s.whereabouts()!.roomCard!;
    expect(card.room).toBe("kitchen");
    expect(card.card).toBe(cardFor("kitchen", "Pelican"));
    expect(card.look, "the look is still handed over").toBeTruthy();
    const line = (s.getMomentPrompt({}).systemPrompt as string).split("\n").find((l) => l.includes("FIRST VISIT - ROOM CARD")) ?? "";
    expect(line).toContain(cardFor("kitchen", "Pelican"));
    const snap = s.snapshot();
    expect(snap.live!.houseThemeDef!.rooms.lounge.card).toBe(cardFor("lounge", "Pelican"));
    // the save loads back: a fresh session restored from it hands over an unseen room's own card
    const r = new GameSessionRegistry().sandboxFor("written-card-restored").session as GameSessionAdapter;
    r.restore(JSON.parse(JSON.stringify(snap)));
    r.noteMessage({ messageId: "m-after-load" });
    r.movePlayer("lounge");
    const after = r.whereabouts()!.roomCard!;
    expect(after.room).toBe("lounge");
    expect(after.card, "the restored game still has the room's written card").toBe(cardFor("lounge", "Pelican"));
  });
});
