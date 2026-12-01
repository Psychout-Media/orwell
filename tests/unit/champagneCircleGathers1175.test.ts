import { describe, it, expect, afterEach } from "vitest";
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
