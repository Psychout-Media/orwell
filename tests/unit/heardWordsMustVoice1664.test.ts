import { describe, it, expect } from "vitest";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { PLAYER } from "../../src/domain/ids";
import { PLAYER_FACT_PREFIX } from "../../src/engine/playerFacts";

/**
 * ORW-1664: the picked phrase echo rides the world block as a must-voice item, only while it is on offer (the holder is here and awake, on the one message after the pick). Roles only.
 */
type Sess = { nameOf(id: string): string; livingIds(): string[]; phraseEchoTick(k: unknown): void; live: { phraseEchoNext?: unknown } };
const sentence = (name: string): string => `${name}, I would rather lose the veto than let anyone see my real plan this week.`;

async function seasoned(seed: number) {
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry;
  const user = `hw-${seed}`;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  const sb = reg.sandboxFor(user);
  const sess = sb.session as unknown as Sess;
  for (let i = 0; i < 5; i++) await mcp.callTool("noteMessage", { messageId: `m${i}` });
  const here = (await mcp.callTool("whereabouts", {})) as { present?: Array<{ id: string }>; room?: string };
  const first = here.present![0]!.id;
  const second = sess.livingIds().find((id) => id !== PLAYER && id !== first)!;
  await mcp.callTool("noteMessage", { messageId: "conf" });
  await mcp.callTool("resolvePlayerMove", { text: `Okay, quick. ${sentence(sess.nameOf(first))} Anyway.` });
  await mcp.callTool("recordInteraction", { initiator: PLAYER, content: "a private word about the plan", witnessSet: [PLAYER, first], ownSecret: true });
  const k = sb.engine.knowledge.knownTo(first).find((x) => x.factId?.startsWith(`${PLAYER_FACT_PREFIX}confided:`))!;
  sb.engine.knowledge.transmitGossip(first, second, { content: k.content, originalContent: k.originalContent ?? k.content, factId: k.factId!, subject: PLAYER, confidence: (k.confidence ?? 0) * 0.8, source: first, hops: 1, distortion: 0, ...(k.phrase !== undefined ? { phrase: k.phrase } : {}) }, `told-by:${first}`);
  await mcp.callTool("moveHouseguest", { id: second, room: here.room });
  await mcp.callTool("moveHouseguest", { id: first, room: here.room });
  return { mcp, sb, sess, second, room: here.room, phrase: sentence(sess.nameOf(first)) };
}
type Items = { heardWords?: { name: string; words: string } };
async function items(g: Awaited<ReturnType<typeof seasoned>>, id: string): Promise<Items | undefined> {
  await g.mcp.callTool("noteMessage", { messageId: id, worldFirst: true });
  const settled = (await g.mcp.callTool("settleWorld", { messageId: id, worldFirst: true })) as { snapshotId: string };
  return ((await g.mcp.callTool("getMomentPrompt", { worldFirst: true, snapshotId: settled.snapshotId })) as { worldBlockItems?: Items }).worldBlockItems;
}

describe("the picked phrase echo is a must-voice item while it is on offer", () => {
  it("carries the holder and the words on the one message after the pick, and not before or after", async () => {
    const g = await seasoned(3);
    let picked = false;
    for (let i = 0; i < 400 && !picked; i++) {
      await g.mcp.callTool("noteMessage", { messageId: `t${i}` });
      g.sess.phraseEchoTick(g.sb.engine.knowledge);
      picked = !!g.sess.live.phraseEchoNext;
    }
    expect(picked, "a pick eventually comes").toBe(true);
    const onOffer = await items(g, "next");
    expect(onOffer?.heardWords).toEqual({ name: g.sess.nameOf(g.second), words: g.phrase });
    g.sess.phraseEchoTick(g.sb.engine.knowledge); // the tick after the offered message ends the offer
    expect((await items(g, "later"))?.heardWords, "the offer is over").toBeUndefined();
  });

  it("is absent when nothing was picked", async () => {
    const g = await seasoned(3);
    expect((await items(g, "quiet"))?.heardWords).toBeUndefined();
  });

  it("is absent when the picked holder is out of the player's room", async () => {
    const g = await seasoned(3);
    for (let i = 0; i < 400 && !g.sess.live.phraseEchoNext; i++) {
      await g.mcp.callTool("noteMessage", { messageId: `t${i}` });
      g.sess.phraseEchoTick(g.sb.engine.knowledge);
    }
    expect(g.sess.live.phraseEchoNext).toBeTruthy();
    await g.mcp.callTool("moveHouseguest", { id: g.second, room: g.room === "kitchen" ? "lounge" : "kitchen" });
    expect((await items(g, "next"))?.heardWords).toBeUndefined();
  });
});
