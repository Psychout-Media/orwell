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
 * ORW-1604 review fixes: see below. Original header: ORW-1604 (Ryne's live play): a casual chat between the player and one houseguest who happen to be alone was recorded as a PRIVATE talk, so on premiere night the next arrival was told "give us a minute"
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

describe("review fixes on the private talk (ORW-1604)", () => {
  it("a default ask for privacy (no ids) does not send away a houseguest the partner drew into the talk, but still sends away an outsider", async () => {
    const { sess, first, next, npcs } = await setup(21, "orw1604-ask-drawn", false);
    sess.talkAloneConsent = () => true;
    expect(sess.askToTalkAlone({ npcId: first, private: true })?.outcome).toBe("accepted");
    const room = sess.live.talkHold.room as Room;
    const outsider = npcs.find((id: string) => id !== first && id !== next)!;
    for (const id of [next, outsider]) { sess.presence.set(id, room); sess.presenceBase?.set(id, room); }
    (sess.live.talkHold.joined ??= {})[next] = { at: sess.absHour(), drawnIn: true };
    const askedIds: string[] = [];
    sess.answerPrivacyAsk = (id: string) => { askedIds.push(id); sess.presence.set(id, "kitchen"); sess.presenceBase?.set(id, "kitchen"); return "left"; };
    const r = sess.askForPrivacy({});
    expect(askedIds).toEqual([outsider]);
    expect(r?.answers.map((a: any) => a.id)).toEqual([outsider]);
    expect(sess.presence.get(next)).toBe(room);
  });
  it("a casual scene recorded inside a private talk keeps the talk's subject", async () => {
    const { sess, mcp, first, next, npcs } = await setup(22, "orw1604-casual-about", false);
    sess.talkAloneConsent = () => true;
    expect(sess.askToTalkAlone({ npcId: first, private: true })?.outcome).toBe("accepted");
    const target = npcs.find((id: string) => id !== first && id !== next)!;
    const shown = await mcp.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, first], content: "a word" }) as { eventId: string };
    await mcp.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, first], content: "a word", kind: "bonding", foldOnto: shown.eventId, promise: { what: "keep it between us", subject: target } });
    expect(sess.live.talkHold).toMatchObject({ npc: first, private: true });
    expect(sess.live.talkHold.about).toContain(target);
  });
});
