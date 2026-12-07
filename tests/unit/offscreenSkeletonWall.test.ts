import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { Orchestrator } from "../../src/composition/orchestrator";
import { rollOverhears, surfaceOverheard } from "../../src/engine/presence";
import { heardTone, overheardLine } from "../../src/engine/houseLife";
import { HEARD_TONES, validSoundLine, type HeardTone } from "../../src/engine/overheardSound";
import { PLAYER, npc } from "../../src/domain/ids";
import { SeededRandom } from "../../src/adapters/random/SeededRandom";

// The Vault Wall around off-screen texture (ORW-570, rebuilt on the sealed-prompt pattern by ORW-1526). An NPC-to-NPC scene whose witness set excludes the player
// is Vault-class: its people, its nature, its room and its text alike. Roles only.

const line = (tone: HeardTone): string[] => [`a ${tone} sound, first kind.`, `a ${tone} sound, second kind.`, `a ${tone} sound, third kind.`];
const written = (tone: HeardTone) => new RegExp(`a ${tone} sound`);

function game(user: string, seed: number, ticks = 0) {
  const reg = new GameSessionRegistry();
  const orch = new Orchestrator(reg, { now: () => seed }, { seed });
  const sb = reg.sandboxFor(user);
  sb.session.createCharacter({ playerName: "The Player", seed });
  const tick = (n: number) => { for (let i = 0; i < n; i++) orch.advance(user, "offscreen-tick"); };
  tick(ticks);
  return { reg, orch, sb, tick };
}
const fill = (s: ReturnType<typeof game>["sb"]["session"]) => { for (const t of HEARD_TONES) expect(s.recordOffscreenSceneTexture({ tone: t, lines: line(t) }).ok).toBe(true); };

describe("ORW-1526: what the writer is asked carries nothing about any off-screen scene", () => {
  it("the read is byte-identical before any scene, after many ticks of them, and with a planted scene", () => {
    const before = JSON.stringify(game("wall-a", 570).sb.session.getOffscreenSceneSkeletons());
    const { sb } = game("wall-b", 571, 8);
    sb.engine.events.record({ id: "offscreen:planted", ts: 1, type: "betrayal", initiator: npc(1), witnessSet: [npc(1), npc(2)], hidden: true, content: "PLANTED-SECRET turned on someone" });
    const after = JSON.stringify(sb.session.getOffscreenSceneSkeletons());
    expect(after).toBe(before);
    for (const leak of ["npc:", "PLANTED", "betrayal", "kitchen", "alliance"]) expect(after).not.toContain(leak);
  });

  it("a written line is on no player surface, admin surface or anyone's knowledge until an overhear makes a fact", () => {
    const { sb } = game("wall-c", 572);
    fill(sb.session);
    sb.syncAdmin();
    const blob = JSON.stringify([sb.session.getGameState(), sb.player.getVisibleState(), sb.session.getMomentPrompt({}), sb.admin.inspect(), sb.session.gameStatus(), sb.engine.knowledge.serialize(), sb.engine.events.queryAll()]);
    for (const t of HEARD_TONES) expect(blob).not.toMatch(written(t));
  });

  it("across played ticks, a sound line only ever sits on an overhear fact (or one retold from it) and the player's came from a scene they were not in", () => {
    let heardByAnyone = 0;
    for (const seed of [11, 12, 13, 14]) {
      const { sb, tick } = game(`wall-d${seed}`, seed);
      fill(sb.session);
      tick(60);
      const events = sb.engine.events.queryAll();
      for (const [holder, facts] of Object.entries(sb.engine.knowledge.serialize().knowledge)) {
        for (const f of facts) {
          if (f.sounded === undefined) continue;
          heardByAnyone++;
          expect(f.pathway.startsWith("overheard:") || f.pathway.startsWith("told-by:")).toBe(true);
          if (f.pathway.startsWith("overheard:")) {
            const scene = events.find((e) => `overheard:${e.id}` === f.pathway)!;
            expect(scene.witnessSet).not.toContain(holder);
            expect(f.sounded).toMatch(written(heardTone(scene)));
          }
        }
      }
    }
    expect(heardByAnyone).toBeGreaterThan(0);
  });

  it("the tone is no finer than the words a listener already gets: a pitch, a betrayal and an alliance sound alike", () => {
    const scene = (type: string, action?: string) => ({ initiator: npc(1), type, content: `${npc(1)} did something with ${npc(2)}`, ...(action ? { houseLife: { action } } : {}) });
    expect(new Set(["alliance", "betrayal", "strategy", "gossip", "bonding"].map((t) => heardTone(scene(t))))).toEqual(new Set(["hushed"]));
    expect(heardTone(scene("alliance", "flip-a-vote"))).toBe("hushed");
    expect(heardTone(scene("conflict"))).toBe("raised");
    expect(heardTone(scene("bonding", "game-of-cards"))).toBe("everyday");
    expect(heardTone(scene("showmance", "flirt"))).toBe("tender");
    expect(overheardLine(scene("alliance", "flip-a-vote"))).toBe(npc(1));
  });

  it("the engine drops a line that names someone, quotes words, talks game, names a room or carries a number", () => {
    const names = ["Avery Stone", "Jordan Pike"];
    for (const bad of [
      "you hear Avery laughing under the noise.", "pike keeps saying the same thing.", "someone called Marlowe answers back sharply.",
      `a voice says "get them out tonight" clearly.`, "two voices counting the votes under the fan.", "a quiet alliance being sealed in whispers.",
      "murmuring drifts out of the kitchen for a while.", "two voices going on for 10 long minutes.", "npc:3 mutters something to the other.",
    ]) expect(validSoundLine(bad, names), bad).toBe(false);
    expect(validSoundLine("Two low voices. Then a pause, and a nervous little laugh.", names)).toBe(true);
    const { sb } = game("wall-e", 573);
    const npcName = sb.session.getGameState().house[0]!.name;
    expect(sb.session.recordOffscreenSceneTexture({ tone: "hushed", lines: [`${npcName} whispers on and on.`, "a quiet pause, then more whispering.", "a low voice, quickly hushed again."] }).ok).toBe(false);
    expect(sb.session.snapshot().soundBank).toBeUndefined();
  });

  it("a retelling carries how it sounded with the fact, and nothing else gains one", () => {
    const { sb } = game("wall-f", 574);
    const k = sb.engine.knowledge;
    sb.engine.events.record({ id: "offscreen:h", ts: 1, type: "strategy", initiator: npc(1), witnessSet: [npc(1), npc(2)], hidden: true, content: `${npc(1)} talked strategy with ${npc(2)}` });
    surfaceOverheard(npc(3), { eventId: "offscreen:h", content: `${npc(1)} talked strategy with ${npc(2)}`, heard: npc(1), sounded: "two low voices, quickly hushed.", knowledge: k });
    const f = k.knownTo(npc(3)).at(-1)!;
    const told = k.transmitGossip(npc(3), PLAYER, { content: f.content, factId: f.id }, `told-by:${npc(3)}`);
    expect(told.sounded).toBe("two low voices, quickly hushed.");
    expect(k.transmitGossip(npc(2), PLAYER, { content: "something else", factId: "other" }, `told-by:${npc(2)}`).sounded).toBeUndefined();
    expect(k.surfaceInformationTo(npc(4), { content: f.content }, `told-by:${npc(3)}`)?.sounded).toBe("two low voices, quickly hushed.");
  });

  it("the sound line draws from no game stream: the overhear roll is the same with and without it", () => {
    const run = (sounded?: string) => {
      const { sb } = game("wall-g", 575);
      const rng = new SeededRandom(9);
      const got: string[] = [];
      for (let i = 0; i < 40; i++) {
        got.push(...rollOverhears({ eventId: `offscreen:r${i}`, room: "kitchen", content: "x y z", participants: [npc(1)], occupancy: new Map([[npc(2), "kitchen"], [PLAYER, "living-room"]]), knowledge: sb.engine.knowledge, rng, ...(sounded ? { sounded } : {}) }));
      }
      return [got, rng.next()];
    };
    expect(run("a low voice.")).toEqual(run());
  });

  it("the season's lines are written once and survive a restart byte for byte", () => {
    const { sb } = game("wall-h", 576);
    fill(sb.session);
    expect(sb.session.recordOffscreenSceneTexture({ tone: "hushed", lines: line("raised") }).ok).toBe(false);
    const core = sb.session.snapshot();
    const other = game("wall-i", 576).sb.session;
    other.restore(core);
    expect(other.snapshot().soundBank).toEqual(core.soundBank);
    const scene = { id: "offscreen:z", initiator: npc(1), type: "strategy", content: "x" };
    expect(other.overheardSound(scene)).toBe(sb.session.overheardSound(scene));
  });
});
