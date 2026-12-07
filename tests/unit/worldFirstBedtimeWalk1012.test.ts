import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";

/**
 * Found while finishing ORW-1012 (a reshuffled cast exposed it): the tick's sleeper seating (ORW-1154) wrote the player-facing map directly, so with the picture frozen (ORW-1444) a houseguest in the player's room
 * who had turned in vanished from the board between two settles and nobody ever said they left. Going to bed waits for the settle like any other walk, and is voiced there. Roles only.
 */
const open = (m: string) => ({ messageId: m, worldFirst: true });

async function nightScene(asleepAtSettle = false) {
  const reg = composeRuntime({ clock: new FakeClock(), seed: 37 }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", "bed-walk");
  await mcp.callTool("createCharacter", { playerName: "The Player", seed: 37, archetype: "floater" });
  const sess = reg.sandboxFor("bed-walk").session as any;
  await mcp.callTool("noteMessage", { messageId: "warm" });
  sess.live.premiereEntrance = undefined; sess.live.champagneCircle = undefined; sess.live.pending = undefined; sess.live.competition = undefined; sess.live.ceremony = undefined; sess.ceremonyBeat = null; sess.ceremonyHeld = null;
  sess.houseEventInSession = () => null;
  sess.live.playedGame = true;
  sess.ensureBeds();
  const me = sess.house.player.id as string;
  sess.presence.set(me, "kitchen"); sess.presenceBase?.set(me, "kitchen");
  const sleeper = sess.house.npcs[0].id as string;
  sess.presence.set(sleeper, "kitchen"); sess.presenceBase?.set(sleeper, "kitchen");
  const everyone: string[] = sess.house.npcs.map((n: any) => n.id);
  let turnedIn = false;
  sess.awakeNow = () => new Set([me, ...everyone.filter((id) => !(turnedIn && id === sleeper))]);
  await mcp.callTool("noteMessage", open("m1"));
  if (asleepAtSettle) turnedIn = true; // after the message's own tick, before the picture is taken
  sess.settleWorld(open("m1"));
  expect(sess.presence.get(sleeper), "the sleeper-to-be is in the picture").toBe("kitchen");
  turnedIn = true;
  return { mcp, sess, sleeper, getUp: () => { turnedIn = false; } };
}

describe("turning in for the night while the picture is frozen", () => {
  it("waits for the next settle, and is voiced as a departure there", async () => {
    const { mcp, sess, sleeper } = await nightScene();
    sess.presenceTick();
    sess.presenceTick();
    expect(sess.presence.get(sleeper), "nobody leaves the player's room behind the picture").toBe("kitchen");
    expect(sess.deferredRoomMoves.filter((d: any) => d.id === sleeper)).toHaveLength(1);
    await mcp.callTool("noteMessage", open("m2"));
    const v = sess.settleWorld(open("m2"));
    expect(sess.presence.get(sleeper)).not.toBe("kitchen");
    const f = sess.turnFacts({ snapshotId: v.snapshotId });
    expect(f.mustVoice.some((m: any) => m.id === sleeper && m.kind === "departure")).toBe(true);
  });

  it("the same for a houseguest the picture already shows asleep in the room", async () => {
    const { sess, sleeper } = await nightScene(true);
    expect(sess.presence.get(sleeper)).toBe("kitchen");
    sess.presenceTick();
    expect(sess.presence.get(sleeper)).toBe("kitchen");
    expect(sess.deferredRoomMoves.filter((d: any) => d.id === sleeper)).toHaveLength(1);
  });

  it("is dropped if they are up again before the settle", async () => {
    const { mcp, sess, sleeper, getUp } = await nightScene();
    sess.presenceTick();
    getUp();
    await mcp.callTool("noteMessage", open("m2"));
    sess.settleWorld(open("m2"));
    expect(sess.deferredRoomMoves.some((d: any) => d.id === sleeper && d.cause.source === "bedtime")).toBe(false);
    expect(sess.roomEvents.some((e: any) => e.id === sleeper && e.kind === "bedtime")).toBe(false);
  });

  it("a waiting bedtime walk survives a reload", async () => {
    const { mcp, sess, sleeper } = await nightScene();
    sess.presenceTick();
    sess.restore(JSON.parse(JSON.stringify(sess.snapshot())));
    await mcp.callTool("noteMessage", open("m2"));
    sess.settleWorld(open("m2"));
    expect(sess.presence.get(sleeper)).not.toBe("kitchen");
  });
});
