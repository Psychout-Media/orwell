import { describe, it, expect } from "vitest";
import { PLAYER } from "../../src/domain/ids";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { PLAYER_FACT, PLAYER_FACT_PREFIX, keptPhrase } from "../../src/engine/playerFacts";

/**
 * ORW-52 slice 1 - the player's OWN words ride with a confided fact, verbatim; a retelling lowers the holder's confidence, never the words.
 * Roles only: the player, a confidant, a second holder. Nothing here is shown to any outward surface (slice 2 will, under its own test).
 */
/** The message as typed to the confidant: the carrying sentence names them; the others are shorter or unrelated. */
const messageTo = (name: string): { text: string; sentence: string } => { const sentence = `${name}, I would rather lose the veto than let anyone see my real plan this week.`; return { text: `Okay, quick. ${sentence} Anyway, kitchen?`, sentence }; };
const nameOf = (g: { sb: { session: unknown } }, id: string): string => (g.sb.session as unknown as { nameOf(id: string): string }).nameOf(id);

async function started(seed: number) {
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry;
  const user = `wf-${seed}`;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  const sb = reg.sandboxFor(user);
  for (let i = 0; i < 5; i++) await mcp.callTool("noteMessage", { messageId: `m${i}` });
  const here = (await mcp.callTool("whereabouts", {})) as { present?: Array<{ id: string }> };
  return { reg, user, mcp, sb, to: here.present?.[0]?.id };
}
/** One turn the way the front end runs it: the message is noted, resolved from its own words, then the scene is recorded. */
async function turn(g: Awaited<ReturnType<typeof started>>, id: string, text: string, rec: object) {
  await g.mcp.callTool("noteMessage", { messageId: id });
  await g.mcp.callTool("resolvePlayerMove", { text });
  return (await g.mcp.callTool("recordInteraction", { initiator: PLAYER, content: "a private word about the plan", ...rec })) as { eventId: string };
}
const heldBy = (g: Awaited<ReturnType<typeof started>>, who: string, prefix = `${PLAYER_FACT_PREFIX}confided:`) =>
  g.sb.engine.knowledge.knownTo(who).filter((k) => k.factId?.startsWith(prefix));

describe("keptPhrase: which of the player's own words are kept", () => {
  it("takes the sentence naming the confidant or the player, whole and verbatim", () => {
    expect(keptPhrase(`Hello there. Between us, Pat should never hear about this. The weather is fine.`, ["Pat"])).toBe("Between us, Pat should never hear about this.");
  });
  it("with no sentence naming anyone, keeps NO phrase (people repeat a line worth quoting, not filler)", () => {
    expect(keptPhrase("This is a rather long opening sentence about nothing in particular. Keep it quiet! Another longer closing sentence here.", ["Pat"])).toBeUndefined();
    expect(keptPhrase("Okay. Sure.", ["Pat", "Sam"])).toBeUndefined();
    expect(keptPhrase("Okay. Pat is fine. Sure.", ["Pat"])).toBe("Pat is fine.");
  });
  it("a name matches as a whole word, never inside another word", () => {
    expect(keptPhrase("We will also see about it.", ["Al"])).toBeUndefined();
    expect(keptPhrase("Al knows already.", ["Al"])).toBe("Al knows already.");
  });
  it("bounds a long sentence on a word boundary, a prefix of the typed words; an empty message keeps nothing", () => {
    const long = ["Pat", ...Array.from({ length: 40 }, (_, i) => `w${i}`)].join("  ");
    const got = keptPhrase(long, ["Pat"])!;
    expect(got.split(/\s+/).length).toBe(PLAYER_FACT.phraseWords);
    expect(long.startsWith(got)).toBe(true);
    expect(got.endsWith("w18")).toBe(true);
    expect(keptPhrase("", ["Pat"])).toBeUndefined();
    expect(keptPhrase("   \n  ", [])).toBeUndefined();
  });
});

describe("a confided scene keeps the player's exact phrase", () => {
  it("the one told holds it byte for byte; one pass-on carries it unchanged at a lower confidence", async () => {
    const g = await started(3);
    expect(g.to).toBeDefined();
    const m = messageTo(nameOf(g, g.to!));
    await turn(g, "p1", m.text, { witnessSet: [PLAYER, g.to!], ownSecret: true });
    const told = heldBy(g, g.to!);
    expect(told.length).toBe(1);
    expect(told[0]!.phrase).toBe(m.sentence);
    const other = g.sb.engine.knowledge.knownTo(g.to!) && (g.sb.session as unknown as { livingIds(): string[] }).livingIds().find((id) => id !== PLAYER && id !== g.to)!;
    const k = told[0]!;
    g.sb.engine.knowledge.transmitGossip(g.to!, other, { content: k.content, originalContent: k.originalContent ?? k.content, factId: k.factId!, subject: PLAYER, confidence: (k.confidence ?? 0) * 0.8, source: g.to!, hops: 1 }, `told-by:${g.to}`);
    const second = heldBy(g, other).find((x) => x.pathway === `told-by:${g.to}`)!;
    expect(second.phrase).toBe(m.sentence);
    expect(second.confidence!).toBeLessThan(k.confidence!);
  });
  it("an 'Okay. Sure.' turn keeps NO phrase: the fact is still held (paraphrased, as before), the filler is not quoted", async () => {
    const g = await started(3);
    expect(g.to).toBeDefined();
    await turn(g, "p1", "Okay. Sure.", { witnessSet: [PLAYER, g.to!], ownSecret: true });
    const told = heldBy(g, g.to!);
    expect(told.length).toBe(1); // the fact still exists and spreads as it always did
    expect(told[0]!.phrase).toBeUndefined();
  }, 120_000);

  it("the save round trip keeps the phrase on every holder", async () => {
    const g = await started(3);
    const m = messageTo(nameOf(g, g.to!));
    await turn(g, "p1", m.text, { witnessSet: [PLAYER, g.to!], ownSecret: true });
    const snap = JSON.parse(JSON.stringify(g.sb.engine.knowledge.serialize()));
    g.sb.engine.knowledge.load(snap);
    expect(heldBy(g, g.to!)[0]!.phrase).toBe(m.sentence);
    expect(JSON.stringify(g.sb.engine.knowledge.serialize())).toContain(m.sentence);
  });
  it("a scene that is not confided never gets a phrase (an ordinary chat, a quiet strategy talk)", async () => {
    const g = await started(3);
    const m = messageTo(nameOf(g, g.to!));
    await turn(g, "p1", m.text, { witnessSet: [PLAYER, g.to!] });
    await turn(g, "p2", m.text, { witnessSet: [PLAYER, g.to!], kind: "strategy" });
    const all = g.sb.engine.knowledge.knownTo(g.to!).filter((k) => k.factId?.startsWith(PLAYER_FACT_PREFIX));
    expect(all.some((k) => k.phrase !== undefined)).toBe(false);
    expect(JSON.stringify(g.sb.engine.knowledge.serialize())).not.toContain("real plan");
  });
  it("a text from an earlier message is never used for a later turn", async () => {
    const g = await started(3);
    await g.mcp.callTool("noteMessage", { messageId: "q1" });
    await g.mcp.callTool("resolvePlayerMove", { text: messageTo(nameOf(g, g.to!)).text });
    await g.mcp.callTool("noteMessage", { messageId: "q2" }); // no resolvePlayerMove for this one
    await g.mcp.callTool("recordInteraction", { initiator: PLAYER, content: "a private word", witnessSet: [PLAYER, g.to!], ownSecret: true });
    expect(heldBy(g, g.to!)[0]!.phrase).toBeUndefined();
  });
  it("a Diary Room sentence never becomes a phrase and reaches no houseguest", async () => {
    const g = await started(3);
    await g.mcp.callTool("noteMessage", { messageId: "d1" });
    await g.mcp.callTool("diaryRoom", { entry: "diary-only-zebra is my real plan" });
    await g.mcp.callTool("resolvePlayerMove", { text: "diary-only-zebra is my real plan." }).catch(() => null);
    const npcs = (g.sb.session as unknown as { house: { npcs: Array<{ id: string }> } }).house.npcs;
    for (const n of npcs) expect(JSON.stringify(g.sb.engine.knowledge.knownTo(n.id))).not.toContain("zebra");
  });
});

describe("the phrase reaches no outward surface", () => {
  it("no player or admin projection carries it, and the player's own record never holds it", async () => {
    const g = await started(3);
    await turn(g, "p1", messageTo(nameOf(g, g.to!)).text, { witnessSet: [PLAYER, g.to!], ownSecret: true });
    const out: unknown[] = [];
    for (const tool of ["getGameState", "whereabouts", "getVisibleStateFor", "getJournal"]) out.push(await g.mcp.callTool(tool, {}).catch(() => null));
    const admin = g.reg.resolver()("admin", g.user);
    for (const tool of ["getStatus", "sandboxHealth", "getGameState"]) out.push(await admin.callTool(tool, {}).catch(() => null));
    const text = JSON.stringify(out);
    expect(text).not.toContain("real plan");
    expect(text).not.toContain(PLAYER_FACT_PREFIX);
    expect(g.sb.engine.knowledge.knownTo(PLAYER).some((k) => k.phrase !== undefined)).toBe(false);
  });
  it("the player-facing knowledge projection strips a phrase even if a fact somehow carried one", async () => {
    const g = await started(3);
    g.sb.engine.knowledge.seedBelief(PLAYER, { content: "x is known", factId: "f", phrase: "SECRETWORDS" }, "witnessed");
    expect(JSON.stringify(await g.mcp.callTool("getVisibleStateFor", {}))).not.toContain("SECRETWORDS");
  });
});
