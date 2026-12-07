import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";

/** ORW-1347: "the bedroom" is settled by whose bed the player holds, so the player's own view names that room. Roles only. */
describe("ORW-1347: the player's own bed room in whereabouts", () => {
  it("names the room of the bed the player holds, and nothing without one", () => {
    const s = new GameSessionRegistry().sandboxFor("orw1347").session as GameSessionAdapter;
    s.createCharacter({ playerName: "P", seed: 7 });
    const live = (s as unknown as { live: { beds?: { owner: Record<string, string>; claims: unknown[] } } }).live;
    live.beds = { owner: {}, claims: [] };
    (s as unknown as { houseEventInSession: () => null }).houseEventInSession = () => null; // a gathering names no beds
    (s as unknown as { presence: Map<string, string> }).presence.set("player", "living-room");
    expect(s.whereabouts()!.playerBedRoom).toBeUndefined();
    live.beds.owner["player"] = "bedroom-b#d1:2";
    expect(s.whereabouts()!.playerBedRoom).toBe("bedroom-b");
  });
});
