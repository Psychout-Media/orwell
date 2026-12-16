import { describe, it, expect } from "vitest";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { GameSessionRegistry } from "../../src/composition/registry";
import { FileSaveStore } from "../../src/adapters/engine/FileSaveStore";
import { markerRows } from "../support/whatFired/player";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { buildSystemPrompt } from "../../src/engine/momentPrompts";
import { PLAYER } from "../../src/domain/ids";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { PLAYER_FACT, PLAYER_FACT_PREFIX, echoChance } from "../../src/engine/playerFacts";

/**
 * ORW-52 slice 2 - a houseguest who heard the player's own words SECOND-HAND may use them back, once, on the one message after the tick picks them. Roles only: the player, a confidant, a second holder, an outsider.
 */
type Sess = { nameOf(id: string): string; livingIds(): string[]; phraseEchoTick(k: unknown): void; npcVoice(id: string): Record<string, unknown> | null; live?: { phraseEchoed?: string[]; phraseEchoNext?: unknown } };
const sentence = (name: string): string => `${name}, I would rather lose the veto than let anyone see my real plan this week.`;

async function seasoned(seed: number) {
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry;
  const user = `echo-${seed}`;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  const sb = reg.sandboxFor(user);
  const sess = sb.session as unknown as Sess;
  for (let i = 0; i < 5; i++) await mcp.callTool("noteMessage", { messageId: `m${i}` });
  const here = (await mcp.callTool("whereabouts", {})) as { present?: Array<{ id: string }>; room?: string };
  const first = here.present![0]!.id;
  const second = sess.livingIds().find((id) => id !== PLAYER && id !== first)!;
  const outsider = sess.livingIds().find((id) => id !== PLAYER && id !== first && id !== second)!;
  const text = `Okay, quick. ${sentence(sess.nameOf(first))} Anyway.`;
  await mcp.callTool("noteMessage", { messageId: "conf" });
  await mcp.callTool("resolvePlayerMove", { text });
  await mcp.callTool("recordInteraction", { initiator: PLAYER, content: "a private word about the plan", witnessSet: [PLAYER, first], ownSecret: true });
  const k = sb.engine.knowledge.knownTo(first).find((x) => x.factId?.startsWith(`${PLAYER_FACT_PREFIX}confided:`))!;
  sb.engine.knowledge.transmitGossip(first, second, { content: k.content, originalContent: k.originalContent ?? k.content, factId: k.factId!, subject: PLAYER, confidence: (k.confidence ?? 0) * 0.8, source: first, hops: 1, distortion: 0, ...(k.phrase !== undefined ? { phrase: k.phrase } : {}) }, `told-by:${first}`);
  await mcp.callTool("moveHouseguest", { id: second, room: here.room });
  await mcp.callTool("moveHouseguest", { id: first, room: here.room });
  return { mcp, sb, sess, first, second, outsider, phrase: sentence(sess.nameOf(first)), room: here.room };
}
/** Tick on fresh messages until a pick is made (a rare roll); returns the message after which it was picked. */
async function tickUntilPicked(g: Awaited<ReturnType<typeof seasoned>>, cap = 400): Promise<string | undefined> {
  for (let i = 0; i < cap; i++) {
    const id = `t${i}`;
    await g.mcp.callTool("noteMessage", { messageId: id });
    g.sess.phraseEchoTick(g.sb.engine.knowledge);
    if ((g.sb.session as unknown as { live: { phraseEchoNext?: unknown } }).live.phraseEchoNext) return id;
  }
  return undefined;
}

describe("what-fired counts it", () => {
  it("one row, from the saved pairs; nothing saved, no row", () => {
    expect(markerRows([], { phraseEchoed: ["a|f1", "b|f1"] })).toEqual({ "phrase-echo": 2 });
    expect(markerRows([], {})).toEqual({});
  });
});

describe("the echo bar", () => {
  it("is rare, and higher for a cunning holder who dislikes the player than a warm candid one", () => {
    const cold = echoChance({ archetype: "strategist", affinity: 0 });
    const warm = echoChance({ archetype: "floater", affinity: 1 });
    expect(cold).toBeGreaterThan(warm);
    expect(cold).toBeLessThanOrEqual(PLAYER_FACT.echo.max);
    expect(warm).toBeGreaterThan(0);
  });
});

describe("a second-hand holder uses the player's own words back", () => {
  it("is offered the exact phrase on the ONE message after the pick, and no other houseguest is", async () => {
    const g = await seasoned(3);
    const picked = await tickUntilPicked(g);
    expect(picked, "a second-hand holder in the room eventually picks the echo").toBeDefined();
    // the pick message itself: not yet
    expect(g.sess.npcVoice(g.second)?.heardYourWords).toBeUndefined();
    await g.mcp.callTool("noteMessage", { messageId: "next" });
    expect(g.sess.npcVoice(g.second)?.heardYourWords).toBe(g.phrase);
    expect(g.sess.npcVoice(g.first)?.heardYourWords, "the one the player told is never the echo").toBeUndefined();
    expect(g.sess.npcVoice(g.outsider)?.heardYourWords, "someone who never heard it cannot").toBeUndefined();
  });

  it("ends after that one message and never repeats for the same holder and fact", async () => {
    const g = await seasoned(3);
    await tickUntilPicked(g);
    await g.mcp.callTool("noteMessage", { messageId: "next" });
    expect(g.sess.npcVoice(g.second)?.heardYourWords).toBe(g.phrase);
    g.sess.phraseEchoTick(g.sb.engine.knowledge); // the tick after the offered message ends the offer
    expect(g.sess.npcVoice(g.second)?.heardYourWords).toBeUndefined();
    expect(await tickUntilPicked(g, 300), "the same holder and fact never echo twice").toBeUndefined();
  });

  it("carries only the words: no teller, no chain, no confidence anywhere in the voice", async () => {
    const g = await seasoned(3);
    await tickUntilPicked(g);
    await g.mcp.callTool("noteMessage", { messageId: "next" });
    const voice = JSON.stringify(g.sess.npcVoice(g.second));
    expect(voice).toContain(g.phrase);
    expect(voice).not.toContain("told-by");
    expect(voice).not.toContain(PLAYER_FACT_PREFIX);
    expect(voice).not.toMatch(/hops|distortion|"source"/);
  });

  it("never picks for a holder who is out of the player's room", async () => {
    const g = await seasoned(3);
    await g.mcp.callTool("moveHouseguest", { id: g.second, room: g.room === "kitchen" ? "lounge" : "kitchen" });
    expect(await tickUntilPicked(g, 200)).toBeUndefined();
  });

  it("is saved with the game: the used pair and the pending pick survive a real save and reload", () => {
    const d = mkdtempSync(join(tmpdir(), "orw52-echo-"));
    const s = new GameSessionRegistry(new FileSaveStore(d)).sandboxFor("u").session as unknown as { live: { phraseEchoed?: string[]; phraseEchoNext?: unknown }; persist(): void; createCharacter(r: object): unknown; noteMessage(r: object): unknown; advanceGame(): unknown };
    s.createCharacter({ playerName: "P", seed: 5 });
    s.noteMessage({ messageId: "m1" });
    s.advanceGame(); s.advanceGame();
    s.live.phraseEchoed = ["npc:1|player-fact:confided:e1"];
    s.live.phraseEchoNext = { holder: "npc:1", words: "A sentence the player typed.", msg: "m1" };
    s.persist();
    const r = new GameSessionRegistry(new FileSaveStore(d)).sandboxFor("u").session as unknown as { live: { phraseEchoed?: string[]; phraseEchoNext?: unknown } };
    expect(r.live.phraseEchoed).toEqual(["npc:1|player-fact:confided:e1"]);
    expect(r.live.phraseEchoNext).toEqual({ holder: "npc:1", words: "A sentence the player typed.", msg: "m1" });
  });
});

describe("the narrator is told how to take heardYourWords (TC-7.5)", () => {
  it("the memory-speech prompt carries the rule: use the words back in character, once, never recited, never changed, no teller named", () => {
    const v = new GameSessionAdapter().createCharacter({ playerName: "P", seed: 11 });
    const p = buildSystemPrompt("nominations", v as never, undefined, undefined, undefined, undefined, { npcMemorySpeech: true } as never);
    expect(p).toContain("If the voice carries `heardYourWords`, this houseguest has heard the PLAYER'S OWN words second-hand");
    expect(p).toContain("never recite it as a line, never change the words, and do not say who told them unless the player asks.");
  });
});
