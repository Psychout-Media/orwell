import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { buildWorldBlock, renderWorldBlock } from "../../src/engine/worldBlock";
import { PLAYER } from "../../src/domain/ids";

/** ORW-1520: the player follows a houseguest with no room named; several called at once each get the engine's own answer; the reading's approach moves the player's zone. Roles only. */
async function turn(seed: number, user: string) {
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  const sess = reg.sandboxFor(user).session as any;
  await mcp.callTool("noteMessage", { messageId: "warm" });
  await mcp.callTool("noteMessage", { messageId: "m1", worldFirst: true });
  sess.live.pending = undefined; sess.live.competition = undefined; sess.live.ceremony = undefined; sess.live.champagneCircle = undefined; sess.live.finished = false; sess.ceremonyBeat = null;
  const me = sess.house.player.id as string;
  const [near, far, beside] = sess.house.npcs.map((n: any) => n.id as string);
  const put = (id: string, room: string) => { sess.presence.set(id, room); sess.presenceBase?.set(id, room); };
  put(me, "living-room"); put(near!, "kitchen"); put(far!, "bedroom-b"); put(beside!, "living-room");
  sess.awakeNow = () => new Set(sess.house.npcs.map((n: any) => n.id));
  sess.talkAloneConsent = () => true;
  sess.presenceTick = () => {}; // the placements are the test's
  const room = (id: string) => sess.presence.get(id);
  return { mcp, sess, me, near: near!, far: far!, beside: beside!, put, room };
}
const follow = async (mcp: any, name: string) => (await mcp.callTool("searchForHouseguest", { name, follow: true })) as any;

describe("ORW-1520 following a houseguest", () => {
  it("someone elsewhere: the player walks to where they are", async () => {
    const t = await turn(81, "f-a");
    const r = await follow(t.mcp, t.near);
    expect(r.search.outcome).toBe("found");
    expect(t.room(t.me)).toBe(t.room(t.near));
  });

  it("someone here who is about to step out: they go, and the player goes with them", async () => {
    const t = await turn(82, "f-b");
    t.sess.deferredRoomMoves.push({ id: t.beside, to: "kitchen", from: "living-room", cause: { category: "routine-personality", source: "walk-out" }, queuedAt: "x" });
    const r = await follow(t.mcp, t.beside);
    expect(r.search.outcome).toBe("found");
    expect(t.room(t.beside)).toBe("kitchen");
    expect(t.room(t.me)).toBe("kitchen");
    expect(t.sess.deferredRoomMoves.some((d: any) => d.id === t.beside)).toBe(false);
  });

  it("someone here who is going nowhere: nobody walks, even while the house is gathered", async () => {
    const t = await turn(83, "f-c");
    t.sess.houseEventInSession = () => "ceremony";
    const r = await follow(t.mcp, t.beside);
    expect(r.search).toMatchObject({ outcome: "found", legs: [] });
    expect((await follow(t.mcp, t.near)).search.outcome).toBe("pinned");
    expect(t.room(t.me)).toBe("living-room");
  });

  it("the flag is checked at the tool boundary", async () => {
    const t = await turn(84, "f-d");
    await expect((async () => t.mcp.callTool("searchForHouseguest", { name: t.near, follow: "yes" }))()).rejects.toThrow();
  });
});

describe("ORW-1520 several houseguests called at once", () => {
  it("each gets an answer of their own, and a retry repeats it", async () => {
    const t = await turn(85, "f-e");
    const a = t.sess.summonHouseguest({ id: t.near, messageId: "m1" });
    const b = t.sess.summonHouseguest({ id: t.far, messageId: "m1" });
    expect(a.outcome).toBe("comes");
    expect(b.outcome).toBe("on-the-way");
    expect(t.sess.summonHouseguest({ id: t.far, messageId: "m1" })).toEqual(b);
    expect(t.sess.summonAnswersFor("m1").map((x: any) => x.outcome)).toEqual(["comes", "on-the-way"]);
  });

  it("the world block says each answer on its own line", () => {
    const text = renderWorldBlock(buildWorldBlock({
      snapshotId: "s", room: "living-room", roomName: "the living room", here: [], asleep: [], moves: [],
      summon: [{ name: "The Nominee", outcome: "comes", cue: "nods" }, { name: "The Veto Winner", outcome: "not-coming", cue: "stays where they are" }],
    }));
    expect(text).toContain("Your call: The Nominee comes, nods.");
    expect(text).toContain("Your call: The Veto Winner is not coming, stays where they are.");
  });
});

describe("ORW-1520 the reading's approach", () => {
  it("who the reading says the player walks over to moves the player to their zone, with no words to parse", () => {
    const s = new GameSessionAdapter();
    s.createCharacter({ playerName: "The Player", seed: 31 });
    const p = s as any;
    p.live.champagneCircle = undefined;
    const [x, y] = p.house.npcs.map((n: any) => n.id as string);
    p.presence = new Map([[PLAYER, "backyard"], [x, "backyard"], [y, "backyard"]]);
    p.presenceZone = new Map([[PLAYER, "poolside"], [x, "workout"], [y, "poolside"]]);
    p.awakeNow = () => new Set([x, y]);
    p.presenceActive = () => [x, y, PLAYER];
    expect(s.joinConversation({ messageId: "ap1", approach: x })).toMatchObject({ moved: "player", zone: "workout", who: x });
    expect(p.presenceZone.get(PLAYER)).toBe("workout");
  });
});
