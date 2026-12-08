import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { CONFLICT_BEDTIME_DRAIN } from "../../src/engine/timeOfDay";

// ORW-1426. Ryne's turn-contract amendment (2026-12-03): nobody vanishes from the player's room without a voiced exit and a reason.
// The settle freezes the turn's picture, then its commit runs the off-screen tick; a night fight in that tick pulled a houseguest's bedtime
// under the hour at once, so the board dropped someone the reply was showing awake in the room, with no line. Now a conflict recorded under a
// frozen picture is held and lands at the next settle, before its minute step and freeze: that turn's picture has them asleep in the room.
// Constructed state (one fixed seed, no scan): the houseguest's bedtime sits half a drain above the hour, so one conflict puts them under it.

const open = (m: string) => ({ messageId: m, worldFirst: true });
async function start(user: string) {
  const reg = composeRuntime({ clock: new FakeClock(), seed: 41 }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed: 41, archetype: "floater" });
  const sess = reg.sandboxFor(user).session as any;
  sess.setMinuteMapEnabled(true);
  sess.setSocialFatigueEnabled(true);
  await mcp.callTool("noteMessage", { messageId: "warm" });
  // calm: no whole-house event, everyone back where the house had them
  sess.live.premiereEntrance = undefined; sess.live.champagneCircle = undefined; sess.live.pending = undefined; sess.live.competition = undefined; sess.live.ceremony = undefined;
  sess.ceremonyBeat = null; sess.ceremonyHeld = null; sess.live.playedGame = true;
  const me = sess.house.player.id as string;
  const [x, y] = sess.house.npcs.map((n: any) => n.id as string);
  sess.presence.set(me, "living-room"); sess.presenceBase?.set(me, "living-room");
  sess.presence.set(x, "living-room"); sess.presenceBase?.set(x, "living-room");
  sess.presence.set(y, "kitchen"); sess.presenceBase?.set(y, "kitchen");
  sess.live.timeOfDay = "night";
  sess.live.nightDepth = sess.effectiveBedDepth(x) - CONFLICT_BEDTIME_DRAIN / 2; // awake now; one conflict puts the bedtime under the hour
  sess.presenceStepForMinutes = () => []; // the minute step's wander is not under test: nobody moves on their own
  return { mcp, sess, me, x, y };
}
const presentIds = (sess: any): string[] => sess.whereabouts().present.map((p: any) => p.id);

describe("ORW-1426: a night fight in the settle's commit tick never drops a houseguest the reply shows", () => {
  it("the houseguest stays in the frozen picture and on the board this turn, and is asleep in the room in the next turn's picture", async () => {
    const { mcp, sess, x, y } = await start("u1");
    expect(sess.timeOfDayEnabled).toBe(true);
    await mcp.callTool("noteMessage", open("m1"));
    const v1 = sess.settleWorld(open("m1"));
    const f1 = sess.turnFacts({ snapshotId: v1.snapshotId });
    expect(f1.here).toContain(x);

    sess.recordOffscreenScene(x, y, "conflict"); // what the commit's off-screen tick does after the freeze
    expect(sess.awakeNow().has(x)).toBe(true);
    expect(presentIds(sess)).toContain(x); // the board still agrees with the reply
    expect(sess.heldNightConflicts.get(x)).toBe(1);

    await mcp.callTool("noteMessage", open("m2"));
    const v2 = sess.settleWorld(open("m2"));
    const f2 = sess.turnFacts({ snapshotId: v2.snapshotId });
    expect(sess.heldNightConflicts.size).toBe(0);
    expect(f2.here).not.toContain(x);
    expect(f2.asleep).toContain(x); // in the picture: asleep in the player's room, which the world block always renders ("Asleep here with you")
    expect(sess.presence.get(x)).toBe(f2.room);
    expect(presentIds(sess)).not.toContain(x); // board and picture agree again
  });

  it("with no frozen picture (a turn that does not opt in) a conflict takes effect at once, as before", async () => {
    const { mcp, sess, x, y } = await start("u2");
    await mcp.callTool("noteMessage", { messageId: "m1" });
    expect(sess.frozen).toBeNull();
    sess.recordOffscreenScene(x, y, "conflict");
    expect(sess.heldNightConflicts.size).toBe(0);
    expect(sess.awakeNow().has(x)).toBe(false);
  });

  it("a held conflict survives a restart and lands when a later turn does not opt in", async () => {
    const { mcp, sess, x, y } = await start("u3");
    await mcp.callTool("noteMessage", open("m1"));
    sess.settleWorld(open("m1"));
    sess.recordOffscreenScene(x, y, "conflict");
    sess.restore(JSON.parse(JSON.stringify(sess.snapshot())));
    expect(sess.heldNightConflicts.get(x)).toBe(1);
    await mcp.callTool("noteMessage", { messageId: "m2" }); // releases the world-first memory
    expect(sess.heldNightConflicts.size).toBe(0);
    expect(sess.awakeNow().has(x)).toBe(false);
  });
});
