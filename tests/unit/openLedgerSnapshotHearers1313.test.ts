import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { PLAYER } from "../../src/domain/ids";

/**
 * ORW-1313 (TC-5.3) test 3: the open ledger's witnesses are the turn's hearers. The side records (open ledger) run ALONGSIDE the belt chain after the reply (ORW-449), and a belt can move a
 * houseguest out of the room in that window. On a world-first turn the engine is frozen at the settle: the move lands in the live presence map at once, but `whereabouts()` (which the
 * ledger's hearers read) answers from the frozen turn, so a promise written after the move still lists who heard it.
 * Roles only; the cast comes from a seed.
 */
async function frozenScene(seed: number, user: string) {
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  const sess = reg.sandboxFor(user).session as any;
  await mcp.callTool("noteMessage", { messageId: "warm" });
  const room: string = sess.whereabouts().room;
  const npcs: string[] = sess.livingIds().filter((i: string) => i !== PLAYER);
  const [speaker, mover] = npcs as [string, string];
  sess.presence.set(speaker, room); sess.presence.set(mover, room);  // both in the player's room for this scene
  if (sess.presenceZone) sess.presenceZone = null;
  await mcp.callTool("noteMessage", { messageId: "m1", worldFirst: true });
  const v = sess.settleWorld({ messageId: "m1", worldFirst: true });
  const heard: string[] = sess.whereabouts().present.filter((x: any) => !x.outOfEarshot).map((x: any) => x.id);
  return { mcp, sess, room, speaker, mover, heard, snapshotId: v.snapshotId as string };
}

describe("ORW-1313 test 3: a belt move while the turn is banked does not change who heard a promise", () => {
  for (const seed of [11, 23, 47]) {
    it(`seed ${seed}: the houseguest a belt moves out after the settle is still a witness of the promise made in front of them`, async () => {
      const { mcp, sess, room, speaker, mover, heard } = await frozenScene(seed, `u1313-${seed}`);
      expect(heard).toContain(mover);
      const other = ["kitchen", "backyard", "living-room", "bedroom"].find((r) => r !== room)!;
      const mv = await mcp.callTool("moveHouseguest", { id: mover, room: other }); // the belt's move (orwell_engine.move_npc)
      expect(mv).toMatchObject({ status: "moved" });
      expect(sess.presence.get(mover)).toBe(other); // the move really happened in the live presence map
      const r = sess.recordOpenLedger({ text: "If you want to talk tomorrow, there's coffee, I'll be around.", speaker, addressedTo: [PLAYER], kind: "plan" });
      expect(r).toMatchObject({ accepted: true });
      const e = sess.openLedger.entries.find((x: any) => x.id === r.entryId);
      expect(e.kind).toBe("plan");
      expect([...e.witnesses].sort()).toEqual([...heard, PLAYER].sort());
      expect(e.witnesses).toContain(mover); // still a hearer: the frozen turn's view, not the post-move map
    });
  }
});
