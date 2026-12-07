import { describe, it, expect } from "vitest";
import { PLAYER } from "../../src/domain/ids";
import { endHeldNight } from "../support/heldNight";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { CASTING_RUMOR_ID, PLAYER_FACT_PREFIX, pickupChance, spreadChance, sceneFact, pickRumorHolder } from "../../src/engine/playerFacts";

/** ORW-988 - the house comes to hold hidden things about the player. Roles only: the player, a listener, houseguests. */
const PLAN = "ride the strongest competitor then cut them late";

async function play(seed: number, tag: string, opts: { on?: boolean; plan?: string; messages: number; talk?: "strategy" | "confide" | "diary" | "none"; marker?: string }) {
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry;
  const user = `player-facts-${tag}-${seed}`;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater", ...(opts.plan ? { privateStrategy: opts.plan } : {}) });
  const sb = reg.sandboxFor(user);
  const session = sb.session as unknown as { setPlayerFactsEnabled(on: boolean): void; livingIds(): string[] };
  session.setPlayerFactsEnabled(opts.on ?? true);
  for (let i = 0; i < opts.messages; i++) {
    await mcp.callTool("noteMessage", { messageId: `m${i}` });
    if (i % 6 === 5) {
      const adv = (await mcp.callTool("advanceGame", {})) as { pending?: { kind: string; options?: Array<{ id: string }> }; held?: unknown };
      if (adv.held) await endHeldNight((n, a) => mcp.callTool(n, a), `${tag}${seed}`, undefined, { stopWhenDue: true });
      if (adv.pending) {
        const k = adv.pending.kind, o = (j: number): string | undefined => adv.pending!.options?.[j]?.id;
        if (k === "ceremony-step") await mcp.callTool("advanceGame", {});
        else {
          try {
            await mcp.callTool("submitDecision", k === "nominations" ? { kind: k, choice: [o(0), o(1)] } : k === "veto-decision" ? { kind: k, use: false } : k === "comp-intent" || k === "comp-round" ? { kind: k, intent: "compete" } : k === "goodbye-message" ? { kind: k, vote: "respectful" } : { kind: k, vote: o(0) });
          } catch { await mcp.callTool("advanceGame", {}); }
        }
      }
    }
    if (opts.talk && opts.talk !== "none" && i % 5 === 4) {
      if (opts.talk === "diary") await mcp.callTool("diaryRoom", { entry: `${opts.marker} ${i}` });
      else {
        const here = (await mcp.callTool("whereabouts", {})) as { present?: Array<{ id: string }> };
        const to = here.present?.[0]?.id;
        if (to) await mcp.callTool("recordInteraction", {
          initiator: PLAYER, witnessSet: [PLAYER, to], content: opts.talk === "confide" ? `${opts.marker} ${i}` : `a quiet talk about numbers ${i}`,
          ...(opts.talk === "confide" ? { ownSecret: true } : { kind: "strategy" }),
        }).catch(() => null);
      }
    }
  }
  const npcs = session.livingIds().filter((id) => id !== PLAYER);
  const held = sb.engine.knowledge;
  const rows = reg.sandboxFor(user).session as unknown as { house: { npcs: Array<{ id: string }> } };
  const facts = rows.house.npcs.flatMap((n) => held.knownTo(n.id).filter((k) => k.subject === PLAYER).map((k) => ({ holder: n.id, ...k })));
  return { reg, user, mcp, sb, npcs, facts };
}
const surfaces = async (g: Awaited<ReturnType<typeof play>>): Promise<string> => {
  const out: unknown[] = [];
  for (const tool of ["getGameState", "whereabouts", "getVisibleState", "getJournal"]) out.push(await g.mcp.callTool(tool, {}).catch(() => null));
  const admin = g.reg.resolver()("admin", g.user);
  for (const tool of ["getStatus", "sandboxHealth", "getGameState"]) out.push(await admin.callTool(tool, {}).catch(() => null));
  return JSON.stringify(out);
};

describe("who takes it in and who passes it on follows the houseguest", () => {
  it("an attentive one picks up more; a confidence is always taken in", () => {
    expect(pickupChance("overheard", { archetype: "mastermind", affinity: 0 })).toBeGreaterThan(pickupChance("overheard", { archetype: "hothead", affinity: 0 }));
    expect(pickupChance("told", { archetype: "hothead", affinity: 1 })).toBe(1);
    expect(pickupChance("took-part", { archetype: "analyst", affinity: 1 })).toBeLessThan(pickupChance("took-part", { archetype: "analyst", affinity: 0 }));
  });
  it("a loose, candid one spreads more than a guarded one, and liking the player holds it back", () => {
    const loose = spreadChance({ archetype: "hothead", strategyStyle: "emotional", affinity: 0 });
    expect(loose).toBeGreaterThan(spreadChance({ archetype: "mastermind", strategyStyle: "under-the-radar", affinity: 0 }));
    expect(spreadChance({ archetype: "hothead", strategyStyle: "emotional", affinity: 1 })).toBeLessThan(loose);
  });
  it("a quiet-worthy scene is a vague gloss with one lineage per kind and company; ordinary bonding is no secret", () => {
    const a = sceneFact("strategy", "P", [{ id: "b", name: "B" }, { id: "a", name: "A" }])!;
    expect(a).toEqual(sceneFact("strategy", "P", [{ id: "a", name: "A" }, { id: "b", name: "B" }]));
    expect(sceneFact("bonding", "P", [{ id: "a", name: "A" }])).toBeUndefined();
    expect(sceneFact("strategy", "P", [])).toBeUndefined();
    expect(pickRumorHolder([{ id: "a", affinity: 0 }, { id: "b", affinity: 0 }], 0.99)!.id).toBe("b");
    expect(pickupChance("saw", { archetype: "analyst", affinity: 0 }, 12)).toBeLessThan(pickupChance("saw", { archetype: "analyst", affinity: 0 }, 2));
  });
});

describe("a played season", () => {
  it("the casting interview's private answer plants a vague rumour that spreads through the house, never its words", async () => {
    const g = await play(3, "casting", { messages: 200, plan: PLAN });
    const rumor = g.facts.filter((f) => f.factId === CASTING_RUMOR_ID);
    expect(rumor.length).toBeGreaterThan(1);
    for (const f of rumor) expect(f.content).not.toContain("competitor");
    expect(g.facts.some((f) => f.content.includes(PLAN))).toBe(false);
  });
  it("no private answer, or the flag off, plants nothing", async () => {
    expect((await play(3, "noplan", { messages: 60 })).facts.filter((f) => f.factId?.startsWith(PLAYER_FACT_PREFIX))).toEqual([]);
    expect((await play(3, "off", { messages: 60, on: false, plan: PLAN, talk: "strategy" })).facts.filter((f) => f.factId?.startsWith(PLAYER_FACT_PREFIX))).toEqual([]);
  });
  it("the player's quiet talks leave houseguests holding them; the player is told nothing of who holds what", async () => {
    const g = await play(3, "talk", { messages: 80, talk: "strategy" });
    const mine = g.facts.filter((f) => f.factId?.startsWith(`${PLAYER_FACT_PREFIX}strategy:`));
    expect(mine.length).toBeGreaterThan(0);
    const text = await surfaces(g);
    expect(text).not.toContain(PLAYER_FACT_PREFIX);
    expect(g.sb.engine.knowledge.knownTo(PLAYER).filter((k) => k.factId?.startsWith(PLAYER_FACT_PREFIX))).toEqual([]);
  });
  it("what the player confides is held by the one told, with the player as its source", async () => {
    const g = await play(3, "confide", { messages: 40, talk: "confide", marker: "my own hidden past" });
    const told = g.facts.filter((f) => f.pathway === `told-by:${PLAYER}` && f.factId?.startsWith(`${PLAYER_FACT_PREFIX}confided:`));
    expect(told.length).toBeGreaterThan(0);
    expect(told.every((f) => f.content.includes("my own hidden past") && f.source === PLAYER)).toBe(true);
  });
  it("what is said in the Diary Room never reaches anyone", async () => {
    const g = await play(3, "diary", { messages: 120, talk: "diary", marker: "diary-only-zebra", plan: PLAN });
    const all = (g.sb.session as unknown as { house: { npcs: Array<{ id: string }> } }).house.npcs;
    for (const n of all) {
      expect(JSON.stringify(g.sb.engine.knowledge.knownTo(n.id))).not.toContain("zebra");
      expect(JSON.stringify(g.sb.engine.knowledge.suspicionsOf(n.id))).not.toContain("zebra");
    }
    expect(g.sb.engine.events.queryAll().filter((e) => e.type !== "diary-room").some((e) => e.content.includes("zebra"))).toBe(false);
  });
});

describe("the overheard channel and the staged fold", () => {
  it("a houseguest who caught a fragment of the talk can hold it, and a fold landing on the recorded scene counts them", async () => {
    const g = await play(3, "overheard", { messages: 40 });
    const session = g.sb.session as unknown as { notePlayerScene(k: unknown, scene: object): void };
    const [partner, ...others] = g.npcs;
    for (let i = 0; i < 20; i++) {
      for (const h of others) g.sb.engine.knowledge.seedBelief(h, { content: "(overheard, muffled) a quiet…", factId: `frag:${i}` }, `overheard:evt:${i}`);
      session.notePlayerScene(g.sb.engine.knowledge, { eventId: `evt:${i}`, kind: "strategy", content: "a quiet talk", parties: [PLAYER, partner!], witnesses: [PLAYER, partner!] });
    }
    const got = others.filter((h) => g.sb.engine.knowledge.knownTo(h).some((k) => k.factId === `${PLAYER_FACT_PREFIX}strategy:${partner}`));
    expect(got.length).toBeGreaterThan(0);
    for (const h of got) expect(g.sb.engine.knowledge.knownTo(h).filter((k) => k.subject === PLAYER && k.factId?.startsWith(PLAYER_FACT_PREFIX)).length).toBe(1);
  });
  it("a display record with no kind plants nothing; the fold that lands on it does the confiding", async () => {
    const g = await play(3, "staged", { messages: 40 });
    // someone the engine itself places in the player's earshot (a first record of a scene names who heard it)
    const probe = (await g.mcp.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER], content: "looking around" })) as { eventId: string };
    const to = g.sb.engine.events.queryAll().find((e) => e.id === probe.eventId)!.witnessSet.find((id) => id !== PLAYER)!;
    const mine = (): number => g.sb.engine.knowledge.knownTo(to).filter((k) => k.factId?.startsWith(`${PLAYER_FACT_PREFIX}confided:`)).length;
    const shown = (await g.mcp.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, to], content: "something I never said before" })) as { eventId: string };
    expect(mine()).toBe(0);
    await g.mcp.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, to], content: "something I never said before", ownSecret: true, foldOnto: shown.eventId });
    expect(mine()).toBe(1);
    await expect(g.mcp.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, to], content: "x", ownSecret: "yes" })).rejects.toThrow(/ownSecret/);
  });
});
