import { describe, it, expect } from "vitest";
import { firstStop, wfScan, learned } from "./playedSeason";
import { isMateriallyDistorted } from "../../src/domain/beliefReliability";
import { PLAYER } from "../../src/domain/ids";

/**
 * ORW-1121 REAL PATH: the scripted talking player plays until they hold a materially distorted, told fact about a living houseguest, walks to that houseguest and
 * confronts them with it (moveTo + confide-free confront: the real levers). The misfire still folds its betrayal-grade blow, and now the record holds the scene that
 * caused it: one shown conversation event with the player and that houseguest, naming no fact. Nothing set by hand. Roles only.
 */
describe("a misfired confrontation leaves the scene in the record (played)", () => {
  it("one confront scene is written, and the houseguest's read of the player drops", async () => {
    const living = (s: any, id: string | undefined) => !!id && id !== PLAYER && (s.sess.livingIds() as string[]).includes(id);
    // a fact about a living houseguest, or one with no recorded subject (confront then takes any houseguest in the room: ORW-1101)
    const inRoom = (s: any): string | undefined => (s.sess.livingIds() as string[]).find((id) => id !== PLAYER && s.sess.presence.get(id) === s.sess.presence.get(PLAYER));
    const distorted = (s: any) => learned(s).find((f: any) => f.pathway !== "witnessed" && isMateriallyDistorted(f) && (f.subject ? living(s, f.subject) : !!inRoom(s)));
    const at = await firstStop((s) => !s.sess.getGameState().pending && !!distorted(s), wfScan(3), { maxMessages: 2000, survive: true }); // ORW-880: any season that reaches it (ORW-48 moved seed 3)
    const fact: any = distorted(at)!;
    const npc: string = fact.subject ?? inRoom(at)!;
    const room = at.sess.presence.get(npc);
    if (room) await at.call("moveTo", { room });
    const scenes = () => at.engine.events.queryAll().filter((e: any) => !e.hidden && e.type === "conversation" && e.witnessSet.includes(PLAYER) && e.witnessSet.includes(npc) && /confronts/.test(String(e.content))).length;
    const before = { scenes: scenes(), trust: at.sess.rel.edge(npc, PLAYER).trust };
    const res = await at.call("confront", { npcId: npc, factId: fact.factId ?? fact.id });
    expect(res, "the misfire answers landed:false").toMatchObject({ landed: false });
    expect(scenes() - before.scenes, "the confrontation is one scene in the record").toBe(1);
    expect(at.sess.rel.edge(npc, PLAYER).trust, "the misfire still costs the player").toBeLessThan(before.trust);
    const repeat = await at.call("confront", { npcId: npc, factId: fact.factId ?? fact.id });
    expect(repeat).toMatchObject({ landed: false });
    expect(scenes() - before.scenes, "a repeat in the same beat writes nothing more").toBe(1);
  }, 900_000);
});
