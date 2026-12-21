import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { HOUSE_ADJACENCY, type Room } from "../../src/domain/house";
import { earshotItems, EARSHOT_MAX_ITEMS, type EarshotCue } from "../../src/engine/earshot";

/**
 * ORW-1320 (TC-6.3): what is going on within earshot reaches the narrator as a noticeable item (raised voices from the next room), not a roster. Only a room and a tone word: no names, no words, no reason.
 * Roles only: every name comes from the seeded cast.
 */
async function setup(user: string) {
  const reg = composeRuntime({ clock: new FakeClock(), seed: 23 }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed: 23, archetype: "floater" });
  const sess = reg.sandboxFor(user).session as any;
  await mcp.callTool("noteMessage", { messageId: "warm" });
  await mcp.callTool("noteMessage", { messageId: "m1", worldFirst: true });
  const live = sess.live;
  live.premiereEntrance = undefined; live.champagneCircle = undefined; live.pending = undefined; live.competition = undefined; live.ceremony = undefined; sess.ceremonyBeat = null; sess.ceremonyHeld = null;
  for (const [id, room] of sess.presenceBase ?? []) if (sess.presence.has(id)) sess.presence.set(id, room);
  sess.settleWorld({ messageId: "m1", worldFirst: true });
  const me = sess.house.player.id as string;
  const mine = sess.presence.get(me) as string;
  const next = [...(HOUSE_ADJACENCY.get(mine as Room) ?? [])] as string[];
  const npcs = sess.house.npcs.map((n: any) => n.id as string).filter((id: string) => !sess.notYetArrived?.()?.has(id));
  // The message's own tick may already have recorded real next-door cues, so the scenes under test replace them after the settle and before the prompt.
  const blockAfter = async (msg: string, arrange: () => any[] = () => []) => {
    await mcp.callTool("noteMessage", { messageId: msg, worldFirst: true });
    const v = sess.settleWorld({ messageId: msg, worldFirst: true });
    sess.noteEarshotFromTick(arrange());
    return { block: sess.getMomentPrompt({ moment: "social", worldFirst: true, snapshotId: v.snapshotId }).worldBlock as string, sess };
  };
  const put = (a: string, b: string, room: string) => { sess.presence.set(a, room); sess.presence.set(b, room); };
  const scene = (a: string, b: string, type: string, content: string, witnessSet: string[] = [a, b]) => ({ initiator: a, partner: b, scene: { id: `e-${a}-${b}-${type}`, initiator: a, type, content, witnessSet } });
  return { sess, mine, next, npcs, blockAfter, put, scene, me };
}

describe("the world block gives what can be heard next door as a noticeable item", () => {
  it("two houseguests arguing in the next room: the block has raised voices from that room, and names no one", async () => {
    const t = await setup("e1320-a");
    const room = t.next[0]!;
    const [a, b] = t.npcs;
    const { block } = await t.blockAfter("m2", () => { t.put(a, b, room); return [t.scene(a, b, "conflict", "the argument line about a hidden plan")]; });
    expect(block).toMatch(/Within earshot[^\n]*raised voices from /);
    const line = block.split("\n").find((l) => l.startsWith("Within earshot"))!;
    expect(line).not.toContain(t.sess.nameOf(a));
    expect(line).not.toContain(t.sess.nameOf(b));
    expect(block).not.toContain("hidden plan");
  });

  it("nothing is said for a quiet (hushed) scene, a scene the player was part of, or a pair who are not where the engine seats them", async () => {
    const t = await setup("e1320-b");
    const room = t.next[0]!;
    const [a, b, c] = t.npcs;
    expect((await t.blockAfter("m2", () => { t.put(a, b, room); return [t.scene(a, b, "alliance", "a quiet plan"), t.scene(a, b, "conflict", "x", [a, b, t.me])]; })).block).not.toContain("Within earshot");
    expect((await t.blockAfter("m3", () => { t.sess.presence.set(a, room); t.sess.presence.set(c, t.mine); return [t.scene(a, c, "conflict", "x")]; })).block).not.toContain("Within earshot");
  });

  it("an off-screen scene in a room that is not next door is not heard", async () => {
    const t = await setup("e1320-c");
    const far = (["kitchen", "bedroom", "bathroom", "backyard", "living-room", "hallway"] as string[]).find((r) => r !== t.mine && !t.next.includes(r));
    const [a, b] = t.npcs;
    expect(far, "a room that is not next door").toBeDefined();
    expect((await t.blockAfter("m2", () => { t.put(a, b, far!); return [t.scene(a, b, "conflict", "x")]; })).block).not.toContain("Within earshot");
  });

  it("the items are at most three, loudest first, one per room", () => {
    const cues: EarshotCue[] = [
      { room: "kitchen", tone: "everyday" }, { room: "hallway", tone: "raised" }, { room: "bedroom-a", tone: "everyday" },
      { room: "bathroom", tone: "everyday" }, { room: "hallway", tone: "everyday" },
    ];
    const items = earshotItems(cues, (r) => `the ${r}`);
    expect(items.length).toBe(EARSHOT_MAX_ITEMS);
    expect(items[0]).toBe("raised voices from the hallway");
    expect(items.filter((i) => i.includes("hallway")).length).toBe(1);
    expect(earshotItems([{ room: "kitchen", tone: "hushed" }, { room: "kitchen", tone: "tender" }], (r) => r)).toEqual([]);
  });
});
