import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER } from "../../src/domain/ids";
import { fadePlayerArc, playerArcMove, playerArcSigned, stepPlayerArc, STEADY, type Trajectory } from "../../src/engine/trajectory";
import type { RecordInteractionReq } from "../../src/ports/EngineCommands";

/**
 * ORW-336: momentum toward the player, the wiring and the rules at unit size (the played-season properties are in tests/uat/realPathMomentum.test.ts). Roles only.
 */
type Pull = { target: string; weight: number; avoid: boolean };
type G = {
  trajectoryOf(a: string, b: string): Trajectory;
  movementIntentFor(id: string): Pull[] | null;
  presence: Map<string, string> | null;
  livingIds(): string[];
  live: { playedGame?: boolean };
};
function house(played = true) {
  const sb = new GameSessionRegistry().sandboxFor(`mom-${Math.random()}`);
  sb.session.createCharacter({ playerName: "The Player", archetype: "floater", seed: 7 });
  sb.session.advanceGame(); sb.session.advanceGame();
  const g = sb.session as unknown as G;
  g.live.playedGame = played;
  const [a, b] = g.livingIds().filter((i) => i !== PLAYER) as [string, string];
  g.presence = null; // no room map: whoever is named is in the scene (presence grounding has its own tests)
  sb.commands.setPresenceProvider(() => null);
  return { sb, g, a, b };
}
type H = ReturnType<typeof house>;
const arc = (h: H, id = h.a) => playerArcSigned(h.g.trajectoryOf(id, PLAYER));
let n = 0;
const scene = (h: H, extra: Partial<RecordInteractionReq> = {}) =>
  h.sb.commands.recordInteraction({ initiator: PLAYER, witnessSet: [PLAYER, h.a], toward: [h.a], content: `s${n++}`, ...extra });

describe("the rule (pure)", () => {
  const cold: Trajectory = { phase: "cooling", momentum: 0.4 };
  it("one long conversation counts once; a quiet tick lets it build again", () => {
    let t = stepPlayerArc(STEADY, "warm");
    const first = t.momentum;
    for (let i = 0; i < 20; i++) t = stepPlayerArc(t, "warm");
    expect(t.momentum).toBe(first);
    expect(stepPlayerArc(fadePlayerArc(t), "warm").momentum).toBeGreaterThan(first);
  });
  it("kind words shrink a cold arc without flipping it; a confidence ends it; a betrayal ends a warm one and starts small", () => {
    expect(playerArcSigned(stepPlayerArc(cold, "warm"))).toBeLessThan(0);
    expect(playerArcSigned(stepPlayerArc(cold, "warm"))).toBeGreaterThan(-0.2);
    expect(stepPlayerArc(cold, "intimate")).toEqual(STEADY);
    expect(playerArcSigned(stepPlayerArc({ phase: "warming", momentum: 0.4 }, "betrayal"))).toBeCloseTo(-0.15);
  });
  it("the direction of a scene: proposed directions first, else the kind; threat alone moves nothing", () => {
    expect(playerArcMove({ kind: "bonding", directions: ["cooler"] })).toBe("cool");
    expect(playerArcMove({ kind: "conflict" })).toBe("cool");
    expect(playerArcMove({ kind: "betrayal" })).toBe("betrayal");
    expect(playerArcMove({ kind: "showmance" })).toBe("intimate");
    expect(playerArcMove({ intimate: true })).toBe("intimate");
    expect(playerArcMove({ kind: "conflict", intimate: true })).toBe("cool");
    expect(playerArcMove({ directions: ["more-threatened"] })).toBeNull();
    expect(playerArcMove({})).toBeNull();
  });
});

describe("the wiring", () => {
  it("the proposed emphasis never sets the amount", () => {
    const weak = house(), strong = house();
    scene(weak, { consequence: { edges: [{ toward: weak.a, direction: "cooler", emphasis: "slight" }] } });
    scene(strong, { consequence: { edges: [{ toward: strong.a, direction: "cooler", emphasis: "strong" }] } });
    expect(arc(weak)).toBeLessThan(0);
    expect(arc(weak)).toBe(arc(strong));
  });
  it("reaches who it was aimed at, never a bystander; a houseguest's own act reaches that houseguest", () => {
    const h = house();
    h.sb.commands.recordInteraction({ initiator: PLAYER, witnessSet: [PLAYER, h.a, h.b], toward: [h.a], content: "aimed", kind: "conflict" });
    expect(arc(h)).toBeLessThan(0);
    expect(arc(h, h.b)).toBe(0);
    h.sb.commands.recordInteraction({ initiator: h.b, witnessSet: [PLAYER, h.b], content: "theirs", kind: "bonding" });
    expect(arc(h, h.b)).toBeGreaterThan(0);
    const other = house();
    other.sb.commands.recordInteraction({ initiator: other.b, witnessSet: [PLAYER, other.a, other.b], toward: [other.a], content: "between them", kind: "conflict" });
    expect(arc(other, other.b)).toBe(0);
    expect(arc(other)).toBe(0);
  });
  it("a headless game builds none", () => {
    const h = house(false);
    scene(h, { kind: "conflict" });
    expect(arc(h)).toBe(0);
  });
  it("survives a save and restore, and shows on no player surface", () => {
    const h = house();
    const surfaces = () => JSON.stringify([h.sb.session.gameStatus(), h.sb.session.getGameState(), h.sb.session.whereabouts()]);
    const before = surfaces();
    h.sb.session.recordPlayerArcMove(h.a, "cool");
    expect(surfaces()).toBe(before);
    const had = arc(h);
    expect(had).toBeLessThan(0);
    h.sb.session.restore(JSON.parse(JSON.stringify(h.sb.session.snapshot())));
    expect(arc(h)).toBe(had);
  });
  it("leans movement without ever turning a seek into an avoid or back", () => {
    const h = house();
    const toPlayer = () => h.g.movementIntentFor(h.a)?.find((p) => p.target === PLAYER);
    h.g.presence = new Map(h.g.livingIds().map((id) => [id, "living-room"]));
    const flat = toPlayer();
    h.sb.session.recordPlayerArcMove(h.a, "cool");
    const cooled = toPlayer()!;
    if (!flat) expect(cooled.avoid).toBe(true);
    else { expect(cooled.avoid).toBe(flat.avoid); expect(cooled.weight).not.toBe(flat.weight); }
  });
});
