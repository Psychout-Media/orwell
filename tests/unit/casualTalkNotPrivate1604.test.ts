import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { FileSaveStore } from "../../src/adapters/engine/FileSaveStore";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { PLAYER } from "../../src/domain/ids";
import type { Room } from "../../src/domain/house";

/**
 * ORW-1604 (Ryne's live play): a casual chat between the player and one houseguest who happen to be alone was recorded as a PRIVATE talk, so on premiere night the next arrival was told "give us a minute"
 * instead of being greeted. A talk is private only when someone made it so. Roles only.
 */
const ROOM: Room = "living-room";
async function setup(seed: number, user: string, premiere: boolean, dir?: string) {
  const reg = composeRuntime({ clock: new FakeClock(), seed, ...(dir ? { saveStore: new FileSaveStore(dir) } : {}) }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  if (premiere) (reg.sandboxFor(user).session as any).setPremiereEntrancesEnabled(true);
  await mcp.callTool("createCharacter", { playerName: "P", seed, archetype: "floater" });
  const sess = reg.sandboxFor(user).session as any;
  await mcp.callTool("noteMessage", { messageId: "warm" });
  if (premiere) expect(sess.live.premiereEntrance && sess.live.premiereEntrance.stage !== "done").toBe(true); // the real premiere state, as created
  else { sess.live.premiereEntrance = undefined; sess.live.champagneCircle = undefined; sess.live.pending = undefined; sess.live.competition = undefined; sess.ceremonyBeat = null; sess.ceremonyHeld = null; }
  sess.live.playedGame = true;
  const npcs = sess.house.npcs.map((n: any) => n.id as string) as string[];
  const [first, next] = [npcs[0]!, npcs[1]!];
  const away = (["backyard", "kitchen", "dining-room"] as Room[]);
  const put = (id: string, room: Room): void => { sess.presence.set(id, room); sess.presenceBase?.set(id, room); };
  put(PLAYER, ROOM);
  npcs.forEach((id, i) => put(id, id === first ? ROOM : away[i % away.length]!));
  sess.awakeNow = () => new Set([PLAYER, ...npcs]); sess.sendOccupancy = null; sess.sendAwake = null; sess.sendTalking = null; // the roster the next scene is heard by is the one placed here
  return { sess, mcp, first, next, npcs, reg };
}
const witnessesOf = (reg: GameSessionRegistry, user: string, eventId: string): string[] => ((reg.sandboxFor(user) as any).engine.events.queryAll().find((e: any) => e.id === eventId)?.witnessSet ?? []) as string[];

describe("a casual one-to-one is not a private talk (ORW-1604)", () => {
  it("premiere night: the player alone with the first entrant, a bonding chat is recorded, the next entrant arrives: no private talk, nobody is asked for a minute", async () => {
    const { sess, mcp, first, next } = await setup(5, "orw1604-premiere", true);
    sess.noteConversationPartners([first], "bonding"); // what the recorded scene hands the session (the sink in the commands adapter)
    expect(sess.live.talkHold?.private).not.toBe(true);
    expect(sess.whereabouts()?.privateTalk).toBeUndefined();
    sess.presence.set(next, ROOM); sess.presenceBase?.set(next, ROOM); // the next entrant arrives
    for (let i = 0; i < 3; i++) sess.talkWalkInSweep?.();
    expect(sess.talkAsked.length).toBe(0); // nobody asked the arrival to give them a minute
    expect(sess.live.talkHold?.private).not.toBe(true);
  });
  it("after the premiere a casual chat is still a normal talk", async () => {
    const { sess, mcp, first } = await setup(6, "orw1604-casual", false);
    await mcp.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, first], content: "small talk", kind: "bonding" });
    expect(sess.live.talkHold?.private).not.toBe(true);
    expect(sess.whereabouts()?.privateTalk).toBeUndefined();
  });
  it("a strategy, alliance or gossip scene alone with one houseguest is private after the premiere, never during the entrances", async () => {
    for (const kind of ["strategy", "alliance", "gossip"]) {
      const a = await setup(7, `orw1604-after-${kind}`, false);
      await a.mcp.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, a.first], content: "a plan", kind });
      expect(a.sess.live.talkHold, kind).toMatchObject({ npc: a.first, private: true });
      const b = await setup(7, `orw1604-during-${kind}`, true);
      b.sess.noteConversationPartners([b.first], kind);
      expect(b.sess.live.talkHold?.private, kind).not.toBe(true);
    }
  });
  it("the default FE path: a scene recorded at display (no kind), then its strategy fold landing on it (foldOnto), makes the talk private at the fold; a bonding fold does not", async () => {
    for (const kind of ["strategy", "bonding"]) {
      const { sess, mcp, first, npcs } = await setup(9, `orw1604-fold-${kind}`, false);
      const shown = await mcp.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, first], content: "a word" }) as { eventId: string };
      expect(sess.live.talkHold?.private, kind).not.toBe(true); // nothing folds at display, and no kind is known yet
      for (const id of npcs) if (id !== first && sess.presence.get(id) === ROOM) { sess.presence.set(id, "kitchen"); sess.presenceBase?.set(id, "kitchen"); } // the two are still alone when the fold lands (the commit's own tick may have walked someone in)
      await mcp.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, first], content: "a word", kind, foldOnto: shown.eventId });
      if (kind === "strategy") expect(sess.live.talkHold, kind).toMatchObject({ npc: first, private: true, topic: "strategy" });
      else expect(sess.live.talkHold?.private, kind).not.toBe(true);
    }
  });
  it("the player's accepted ask for privacy that leaves them alone with the one they were talking to starts a private talk (no hold before)", async () => {
    const { sess, first, next } = await setup(10, "orw1604-ask-privacy", false);
    sess.presence.set(next, ROOM); sess.presenceBase?.set(next, ROOM);
    sess.noteConversationPartners([first], "bonding"); // a casual talk: tethered, no hold
    expect(sess.talkHoldNow()).toBeFalsy();
    sess.answerPrivacyAsk = (id: string) => { sess.presence.set(id, "kitchen"); sess.presenceBase?.set(id, "kitchen"); return "left"; }; // the one asked gives them the room
    const r = sess.askForPrivacy({ npcIds: [next] });
    expect(r?.answers).toMatchObject([{ id: next, left: true }]);
    expect(sess.live.talkHold).toMatchObject({ npc: first, private: true });
  });
  it("a fold landing on a private talk already going on gives it the scene's subject, even when someone else heard the scene", async () => {
    const { sess, mcp, first, next, npcs, reg } = await setup(11, "orw1604-fold-joined", false);
    sess.talkAloneConsent = () => true;
    expect(sess.askToTalkAlone({ npcId: first, private: true })?.outcome).toBe("accepted");
    const room = sess.live.talkHold.room as Room;
    sess.presence.set(next, room); sess.presenceBase?.set(next, room); // a bystander walked in and hears the next scene
    sess.sendOccupancy = null; sess.sendAwake = null; sess.sendTalking = null;
    const target = npcs.find((id: string) => id !== first && id !== next)!;
    const shown = await mcp.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, first], content: "a word" }) as { eventId: string };
    expect(sess.live.talkHold?.private).toBe(true);
    expect(witnessesOf(reg, "orw1604-fold-joined", shown.eventId), "the bystander heard the scene").toContain(next);
    await mcp.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, first], content: "a word", kind: "strategy", foldOnto: shown.eventId, promise: { what: "keep it between us", subject: target } });
    expect(sess.live.talkHold).toMatchObject({ npc: first, private: true, topic: "strategy" });
    expect(sess.live.talkHold.about).toContain(target);
  });
  it("a fold queued from an earlier scene, shown in another room, does not give a later private talk its subject", async () => {
    const { sess, mcp, first, npcs } = await setup(14, "orw1604-fold-earlier-talk", false);
    const target = npcs.find((id: string) => id !== first)!;
    const earlier = await mcp.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, first], content: "a word" }) as { eventId: string };
    for (const id of [PLAYER, first]) { sess.presence.set(id, "kitchen"); sess.presenceBase?.set(id, "kitchen"); } // the pair move on and start another, private talk
    sess.talkAloneConsent = () => true;
    expect(sess.askToTalkAlone({ npcId: first, private: true })?.outcome).toBe("accepted");
    await mcp.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, first], content: "a word", kind: "strategy", foldOnto: earlier.eventId, promise: { what: "keep it between us", subject: target } });
    expect(sess.live.talkHold?.about ?? []).not.toContain(target);
  });
  it("a strategy fold that lands after the talk has ended starts no private talk: the two now in a group elsewhere, or the scene long past", async () => {
    { // the player and the partner meet again later in a group in another room
      const { sess, mcp, first, next } = await setup(12, "orw1604-fold-late-group", false);
      const shown = await mcp.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, first], content: "a word" }) as { eventId: string };
      for (const id of [PLAYER, first, next]) { sess.presence.set(id, "kitchen"); sess.presenceBase?.set(id, "kitchen"); }
      await mcp.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, first], content: "a word", kind: "strategy", foldOnto: shown.eventId });
      expect(sess.live.talkHold?.private).not.toBe(true);
      for (let i = 0; i < 3; i++) sess.talkWalkInSweep?.();
      expect(sess.talkAsked.length).toBe(0); // nobody in the group is asked to leave
    }
    { // same room, the two alone, but the scene was shown hours of game time ago
      const { sess, mcp, first } = await setup(13, "orw1604-fold-late-hours", false);
      const shown = await mcp.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, first], content: "a word" }) as { eventId: string };
      const at = sess.absHour();
      sess.absHour = () => at + 3;
      await mcp.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, first], content: "a word", kind: "strategy", foldOnto: shown.eventId });
      expect(sess.live.talkHold?.private).not.toBe(true);
    }
  });
  it("a late fold from an earlier, ended talk does not add its subjects to a later private talk with the same houseguest", async () => {
    const { sess, mcp, first, npcs } = await setup(17, "orw1604-fold-old-scene", false);
    const old = await mcp.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, first], content: "a word" }) as { eventId: string };
    const at = sess.absHour();
    sess.absHour = () => at + 3; // the earlier talk is long over
    expect(sess.askToTalkAlone({ npcId: first, private: true })?.outcome).toBe("accepted"); // the later talk, asked for by the player
    expect(sess.live.talkHold?.private, "the later talk is private").toBe(true);
    sess.absHour = () => at + 3.5; // a little time passes; a renewal would move the hold's end
    const before = JSON.stringify(sess.live.talkHold);
    sess.noteFoldedSceneKind([PLAYER, first], "strategy", [npcs[3]], old.eventId, true); // the earlier talk's fold lands late
    expect(JSON.stringify(sess.live.talkHold), "the old scene neither renewed the later talk nor added its subjects").toBe(before);
  });
  it("a strategy fold whose scene a bystander heard starts no private talk, even once the bystander has left", async () => {
    const { sess, mcp, first, next, npcs, reg } = await setup(15, "orw1604-fold-heard", false);
    sess.presence.set(next, ROOM); sess.presenceBase?.set(next, ROOM); sess.sendOccupancy = null;
    const shown = await mcp.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, first], content: "a word" }) as { eventId: string };
    expect(witnessesOf(reg, "orw1604-fold-heard", shown.eventId)).toContain(next);
    for (const id of npcs) if (id !== first && sess.presence.get(id) === ROOM) { sess.presence.set(id, "kitchen"); sess.presenceBase?.set(id, "kitchen"); } // the bystander (and anyone else) has gone: the two are alone now
    await mcp.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, first], content: "a word", kind: "strategy", foldOnto: shown.eventId });
    expect(sess.live.talkHold?.private).not.toBe(true);
  });
  it("a strategy fold that lands after the engine reloaded the game from its save still makes the talk private (the scene's room and hour are kept with the game)", async () => {
    const dir = mkdtempSync(join(tmpdir(), "orw1604-fold-reload-"));
    const user = "orw1604-fold-reload";
    const a = await setup(16, user, false, dir);
    const shown = await a.mcp.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, a.first], content: "a word" }) as { eventId: string };
    const reg2 = composeRuntime({ saveStore: new FileSaveStore(dir), clock: new FakeClock(), seed: 16 }).registry as GameSessionRegistry; // a fresh runtime resumes from the save
    const mcp2 = reg2.resolver()("player", user);
    const sess2 = reg2.sandboxFor(user).session as any;
    expect(sess2.live.scenesShown?.some((x: any) => x.eventId === shown.eventId), "the scene's place and hour came back from the save").toBe(true);
    const room = sess2.presence.get(PLAYER);
    sess2.presence.set(a.first, room); sess2.presenceBase?.set(a.first, room);
    for (const id of a.npcs) if (id !== a.first && sess2.presence.get(id) === room) { sess2.presence.set(id, "kitchen"); sess2.presenceBase?.set(id, "kitchen"); }
    await mcp2.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, a.first], content: "a word", kind: "strategy", foldOnto: shown.eventId });
    expect(sess2.live.talkHold).toMatchObject({ npc: a.first, private: true, topic: "strategy" });
  });
  it("asking the others for privacy makes a one-to-one that was not private a private talk", async () => {
    const { sess, first, next } = await setup(14, "orw1604-ask-promote", false);
    sess.talkAloneConsent = () => true;
    expect(sess.askToTalkAlone({ npcId: first, private: false })?.outcome).toBe("accepted");
    expect(sess.live.talkHold).toMatchObject({ npc: first, private: false });
    const room = sess.live.talkHold.room as Room;
    sess.presence.set(next, room); sess.presenceBase?.set(next, room);
    sess.answerPrivacyAsk = (id: string) => { sess.presence.set(id, "kitchen"); sess.presenceBase?.set(id, "kitchen"); return "left"; };
    expect(sess.askForPrivacy({ npcIds: [next] })?.answers).toMatchObject([{ id: next, left: true }]);
    expect(sess.live.talkHold).toMatchObject({ npc: first, private: true });
  });
  it("asking for a word still makes a private talk (the explicit route)", async () => {
    const { sess, first } = await setup(8, "orw1604-ask", false);
    sess.talkAloneConsent = () => true;
    expect(sess.askToTalkAlone({ npcId: first })?.outcome).toBe("accepted");
    expect(sess.live.talkHold).toMatchObject({ npc: first, private: true });
  });
});
