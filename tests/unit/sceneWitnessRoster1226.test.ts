import { describe, it, expect, afterEach } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER } from "../../src/domain/ids";

/**
 * ORW-1226: a scene fold staged from reply N is settled when message N+1 is announced. The engine cut its witnesses against N+1's room, which a re-roll between the two had already
 * changed, so houseguests who spoke in the shown reply were dropped as "elsewhere". Roles only.
 */
afterEach(() => GameSessionAdapter.setTimeOfDayEnabled(null));
type Internals = { presence: Map<string, string>; presenceBase: Map<string, string> | null };
function setup() {
  GameSessionAdapter.setTimeOfDayEnabled(false);
  const sb = new GameSessionRegistry().sandboxFor(`witness-${Math.random()}`);
  sb.session.createCharacter({ playerName: "The Player", archetype: "floater", seed: 11 });
  sb.session.advanceGame();
  const s = sb.session as unknown as Internals;
  const npcs = sb.session.livingIds().filter((i) => i !== PLAYER);
  const put = (id: string, room: string) => { s.presence.set(id, room); s.presenceBase?.set(id, room); };
  put(PLAYER, "living-room");
  return { sb, put, npcs };
}
describe("ORW-1226: scene witnesses are judged by the room the reply was written in", () => {
  it("houseguests named by the staged fold keep their place in the roster the scene settles against, even if the room re-rolled before the next send", () => {
    const { sb, put, npcs } = setup();
    const four = npcs.slice(0, 4);
    for (const id of four) put(id, "living-room");
    sb.session.noteMessage({ messageId: "m1" }); // the reply that follows is written with the four present
    for (const id of four.slice(1)) put(id, "kitchen"); // the re-roll between the reply and the next send
    sb.session.noteMessage({ messageId: "m2", withIds: four } as { messageId: string });
    const occ = sb.session.sendTimeOccupancy()!;
    for (const id of four) expect(occ.get(id), id).toBe("living-room");
  });
  it("a houseguest the fold does not name, who was moved, stays placed where they are (a true phantom is still caught)", () => {
    const { sb, put, npcs } = setup();
    const [a, b, c] = npcs as [string, string, string];
    for (const id of [a, b, c]) put(id, "living-room");
    sb.session.noteMessage({ messageId: "m1" });
    put(b, "kitchen"); put(c, "kitchen");
    sb.session.noteMessage({ messageId: "m2", withIds: [a] } as { messageId: string });
    const occ = sb.session.sendTimeOccupancy()!;
    expect(occ.get(a)).toBe("living-room");
    expect(occ.get(b)).toBe("kitchen");
  });
  it("a houseguest who was not in the room at the previous send is not pulled in by being named", () => {
    const { sb, put, npcs } = setup();
    const a = npcs[0]!;
    put(a, "kitchen");
    sb.session.noteMessage({ messageId: "m1" });
    put(a, "living-room"); // arrives after the previous send
    sb.session.noteMessage({ messageId: "m2", withIds: [a] } as { messageId: string });
    expect(sb.session.sendTimeOccupancy()!.get(a)).toBe("living-room"); // present now, as before
    put(a, "kitchen");
    sb.session.noteMessage({ messageId: "m3" });
    put(a, "living-room");
    sb.session.noteMessage({ messageId: "m4", withIds: [a] } as { messageId: string }); // was in the kitchen at m3's send
    expect(sb.session.sendTimeOccupancy()!.get(a)).toBe("living-room"); // live room kept: the overlay only restores rooms shared with the player
  });
});
