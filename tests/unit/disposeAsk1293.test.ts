import { describe, it, expect, afterEach } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { PLAYER } from "../../src/domain/ids";
import type { EntityId } from "../../src/domain/ids";
import type { DisposeAskResult, MomentPromptView } from "../../src/ports/GameSession";
import { resolvePending } from "../../features/support/answerPending";

/**
 * ORW-1293 (TC-3.5): the player's question to a houseguest is answered by the ENGINE, from what that houseguest saw or knows, and what they say reaches the narrator in the world block. Everything goes through the
 * player channel (`McpServer.callTool`); only where people stand, what they saw and what they know is planted. Roles only.
 */
afterEach(() => GameSessionAdapter.setTimeOfDayEnabled(null));

const SECRET = "keeps a sealed envelope under the third floorboard";
type Hack = {
  presence: Map<EntityId, string>; awakeNow: () => Set<EntityId> | null; house: { npcs: Array<{ id: EntityId; name: string; character: Record<string, unknown> }> };
  npcSightings: Map<EntityId, Map<EntityId, unknown>> | null; live: { week: number; playedGame?: boolean; houseTheme?: never; toldLeads?: Array<{ misled: boolean }> };
  noteNpcSighting(v: EntityId, s: EntityId, room: string, heading: boolean): void; agendaCharacterOf: (id: EntityId) => unknown;
  rel: { edge: (a: EntityId, b: EntityId) => { affinity: number; trust: number; threat: number } };
  confidenceSignalsFor: (n: unknown) => unknown; setCatchMisdirectionEnabled(on: boolean): void;
};

let n = 0;
/** The player in the kitchen with the asked one (A) and a second houseguest (B); the one asked about (S) behind a bedroom door. */
function stage(seed = 3) {
  const reg = new GameSessionRegistry();
  const sb = reg.sandboxFor(`ask1293-${n++}`);
  const s = sb.session;
  s.createCharacter({ playerName: "The Player", seed });
  for (let i = 0; i < 4000; i++) {
    const v = s.advanceGame();
    if (s.getGameState().phase === "nominations") break;
    if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req));
  }
  const h = s as unknown as Hack;
  h.live.playedGame = true;
  const npcs = s.livingIds().filter((id) => id !== PLAYER);
  const [A, B, S] = [npcs[0]!, npcs[1]!, npcs[2]!];
  let msg = 0;
  const place = () => {
    h.presence = new Map<EntityId, string>([[PLAYER, "kitchen"], [A, "kitchen"], [B, "kitchen"], [S, "bedroom-a"], ...npcs.slice(3).map((id) => [id, "bedroom-c"] as [EntityId, string])]);
    h.awakeNow = () => new Set<EntityId>([PLAYER, A, B, S]);
  };
  const mcp = sb.mcp.player;
  /** One turn as the front end runs it: announce, ask (before the settle), settle, brief. */
  const ask = async (npcId: EntityId, topic: "whereabouts" | "secret", subject: EntityId) => {
    const messageId = `m${++msg}`;
    await mcp.callTool("noteMessage", { messageId, worldFirst: true });
    place();
    const res = (await mcp.callTool("disposeAsk", { npcId, topic, subject })) as DisposeAskResult | null;
    const settled = (await mcp.callTool("settleWorld", { messageId, worldFirst: true })) as { snapshotId: string };
    const mp = (await mcp.callTool("getMomentPrompt", { worldFirst: true, snapshotId: settled.snapshotId })) as MomentPromptView;
    const block = mp.worldBlock ?? "";
    return { res, block, answers: block.split("\n").filter((l) => l.startsWith("Answer (must voice):")) };
  };
  place();
  h.npcSightings = null;
  const name = (id: EntityId) => h.house.npcs.find((x) => x.id === id)!.name;
  return { sb, s, h, mcp, A, B, S, ask, name, place };
}
const candidness = (h: Hack, candid: boolean, A: EntityId, S: EntityId, fondOfSubject = false) => {
  h.agendaCharacterOf = () => (candid ? { archetype: "hothead", strategyStyle: "emotional" } : { archetype: "villain", strategyStyle: "strategic" });
  const real = h.rel.edge.bind(h.rel);
  h.rel.edge = (a, b) => (a === A && (b === S || b === PLAYER) ? { ...real(a, b), affinity: b === S ? (fondOfSubject ? 1 : 0.5) : (fondOfSubject ? 0 : 0.5) } : real(a, b));
};
const YARD = "backyard"; // the season may theme the name ("the ... backyard")

describe("acceptance 1: where did they go?", () => {
  it("the one who watched them head to the yard says the yard; the one who saw nothing has no idea and names no room", async () => {
    const g = stage();
    candidness(g.h, true, g.A, g.S);
    g.h.noteNpcSighting(g.A, g.S, "backyard", true);
    const saw = await g.ask(g.A, "whereabouts", g.S);
    expect(saw.res?.outcome).toBe("answered");
    expect(saw.answers).toHaveLength(1);
    expect(saw.answers[0]).toContain(`${g.name(g.A)}, asked where ${g.name(g.S)} is, says ${g.name(g.S)} was heading into the `);
    expect(saw.answers[0]).toContain(YARD);

    const blind = await g.ask(g.B, "whereabouts", g.S);
    expect(blind.answers).toHaveLength(1);
    expect(blind.answers[0]).toContain("have no idea");
    expect(blind.answers[0]).not.toContain(YARD);
    expect(JSON.stringify(saw.res), "the receipt carries no answer").not.toContain("backyard");
  });

  it("one whose aims protect them may lie: another room, flagged in the engine only, and nothing in the block says it is false", async () => {
    const g = stage();
    g.h.setCatchMisdirectionEnabled(true);
    candidness(g.h, false, g.A, g.S, true);
    g.h.noteNpcSighting(g.A, g.S, "backyard", true);
    let lied = false;
    for (let i = 0; i < 12 && !lied; i++) {
      (g.h.live as { dayNumber?: number }).dayNumber = 1 + i;
      const r = await g.ask(g.A, "whereabouts", g.S);
      const line = r.answers[0]!;
      if (!line.includes(" says ") || line.includes(YARD)) continue;
      lied = true;
      expect(line).not.toMatch(/\blie[sd]?\b|mislead|false/i);
      expect(g.h.live.toldLeads?.some((l) => l.misled)).toBe(true);
    }
    expect(lied).toBe(true);
  });
});

describe("acceptance 2: an ask about a secret", () => {
  const plant = (g: ReturnType<typeof stage>, knower?: EntityId) => {
    g.h.house.npcs.find((x) => x.id === g.S)!.character["hiddenElements"] = [{ kind: "secret-motive", description: SECRET }];
    if (knower) g.sb.engine.knowledge.seedBelief(knower, { content: SECRET, subject: g.S, factId: "planted-secret" }, "witnessed");
  };
  const trusting = (g: ReturnType<typeof stage>) => {
    g.h.confidenceSignalsFor = () => ({ npcTrust: 1, npcAffinity: 1, npcThreat: 0, playerTrust: 1, playerAffinity: 1, goodwill: 1, archetype: "floater" });
  };

  it("of one who does not know it, never returns the secret text, in the block, the receipt or the player's knowledge", async () => {
    const g = stage();
    plant(g, g.A); // another houseguest knows it; the one asked does not
    trusting(g);
    for (let week = 1; week <= 12; week++) {
      g.h.live.week = week;
      const r = await g.ask(g.B, "secret", g.S);
      expect(r.res?.outcome).toBe("answered");
      expect(r.answers[0]).toContain("do not know of anything");
      expect(r.block).not.toContain(SECRET);
      expect(JSON.stringify(r.res)).not.toContain(SECRET);
    }
    expect(g.sb.engine.knowledge.knownTo(PLAYER).some((f) => f.content === SECRET)).toBe(false);
  });

  it("of one who does know it, the engine decides: it reaches the block only as a telling, which the player then holds", async () => {
    let told = 0, kept = 0;
    for (const seed of [3, 4, 5, 6, 7, 8, 9, 10]) {
      const g = stage(seed);
      plant(g, g.A);
      trusting(g);
      const r = await g.ask(g.A, "secret", g.S);
      const holds = g.sb.engine.knowledge.knownTo(PLAYER).filter((f) => f.content === SECRET);
      if (r.block.includes(SECRET)) {
        told++;
        expect(holds[0]?.pathway).toBe(`told-by:${g.A}`);
        const again = await g.ask(g.A, "secret", g.S);
        expect(again.answers[0], "pressing again in the same beat gets the same answer").toBe(r.answers[0]);
      } else {
        kept++;
        expect(holds).toHaveLength(0);
      }
    }
    expect(told).toBeGreaterThan(0);
    expect(told + kept).toBe(8);
  });
});

describe("what the engine will not answer", () => {
  it("their own secret, someone out of earshot, someone the player can see, and outside a world-first message", async () => {
    const g = stage();
    expect((await g.ask(g.A, "secret", g.A)).res).toMatchObject({ outcome: "refused", reason: "own-secret" });
    expect((await g.ask(g.S, "whereabouts", g.A)).res).toMatchObject({ outcome: "refused", reason: "not-here" });
    const seen = await g.ask(g.A, "whereabouts", g.B);
    expect(seen.res).toMatchObject({ outcome: "refused", reason: "in-view" });
    expect(seen.answers).toHaveLength(0);
    await g.mcp.callTool("noteMessage", { messageId: "plain" });
    expect(await g.mcp.callTool("disposeAsk", { npcId: g.A, topic: "secret", subject: g.S })).toBeNull();
    await expect(g.mcp.callTool("disposeAsk", { npcId: g.A, topic: "the-weather", subject: g.S })).rejects.toThrow(/topic/);
  });
});
