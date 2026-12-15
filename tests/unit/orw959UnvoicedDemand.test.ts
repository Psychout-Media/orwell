import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER } from "../../src/domain/ids";
import { LEVERAGE_PLAY, type LeveragePlay } from "../../src/engine/leveragePlay";
import type { InMemoryKnowledgeService } from "../../src/adapters/inmemory/InMemoryKnowledgeService";

/**
 * ORW-959: a demand the player never heard cannot sour, and a refusal the player spoke is not silence. Driven through the player channel (the prompt build, the delivered-reply echo, the recorded scene)
 * over the real daily leverage tick. Roles only: a holder, a bystander, the player.
 */
type Seam = {
  live: { playedGame?: boolean; week: number; dayNumber?: number; leveragePlays?: LeveragePlay[] };
  rel: { edge(a: string, b: string): { trust: number }; applyImpactDirected(a: string, b: string, i: object, r: { next(): number }): void };
  presence: Map<string, string>;
  leveragePlayTick(k: InMemoryKnowledgeService): void; awakeNow(): null; nameOf(id: string): string;
};

function demand(seed: number) {
  const sb = new GameSessionRegistry().sandboxFor(`orw959-${seed}`);
  sb.session.createCharacter({ playerName: "The Player", seed });
  const g = sb.session as unknown as Seam;
  g.live.playedGame = true;
  const gs = sb.session as unknown as { getGameState(): { phase: string }; advanceGame(): unknown };
  for (let i = 0; i < 60 && gs.getGameState().phase === "premiere"; i++) gs.advanceGame(); // ORW-1646: no one leans on anyone before the premiere ends
  g.awakeNow = () => null; // TEST-ONLY seam: the whole house is up
  const k = sb.engine.knowledge as InMemoryKnowledgeService;
  const npcs = sb.session.livingIds().filter((id) => id !== PLAYER);
  for (const h of npcs) {
    k.seedBelief(h, { content: "planted", originalContent: "planted", factId: `f:${h}`, subject: PLAYER, confidence: 0.8, hops: 0, distortion: 0, source: h }, "origin");
    g.rel.applyImpactDirected(h, PLAYER, { threat: 0.9, affinity: -0.3 }, { next: () => 0.5 });
  }
  const pass = (days: number) => { for (let i = 0; i < days; i++) { g.live.dayNumber = (g.live.dayNumber ?? 0) + 1; g.leveragePlayTick(k); } };
  const open = () => (g.live.leveragePlays ?? []).find((p) => p.status === "open" && p.manner === "blunt");
  for (let i = 0; i < 80 && !open(); i++) { g.live.leveragePlays = []; pass(1); }
  const play = open()!;
  g.live.leveragePlays = [play];
  k.knownTo = () => []; // only this approach from here on: no houseguest decides a new one
  const trust = () => g.rel.edge(play.holder, PLAYER).trust;
  const now = () => g.live.leveragePlays!.find((p) => p.id === play.id)!;
  const bystander = npcs.find((n) => n !== play.holder)!;
  let msg = 0;
  /** One player message: announced, the holder and a bystander in the player's room, the narrator's prompt built. */
  const turn = async () => {
    await sb.mcp.player.callTool("noteMessage", { messageId: `m${++msg}` });
    for (const id of [play.holder, bystander]) g.presence.set(id, g.presence.get(PLAYER)!);
    return JSON.stringify(await sb.mcp.player.callTool("getMomentPrompt", {}));
  };
  const deliver = (text: string) => sb.mcp.player.callTool("noteReplyDelivered", { text });
  const say = (to: string) => sb.mcp.player.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, to], content: "No. I will not do that.", kind: "conflict" });
  const hear = async () => { expect(await turn()).toContain("leansOnYou (blunt)"); await deliver(`${g.nameOf(play.holder)} leans in and makes the demand.`); };
  return { g, play, pass, trust, now, turn, deliver, say, hear, bystander };
}

describe("ORW-959: the leverage clock starts when the demand is voiced", () => {
  it("a demand never voiced never sours: no backlash, and it fades once the holder's cooldown is over", () => {
    const d = demand(14);
    const before = d.trust();
    d.pass(LEVERAGE_PLAY.answerDays + 1);
    expect(d.now().status).toBe("open");
    d.pass(LEVERAGE_PLAY.cooldownDays);
    expect(d.now().status).toBe("lapsed");
    expect(d.trust()).toBe(before);
  });
  it("handed to the narrator but not named in the delivered reply is not heard", async () => {
    const d = demand(14);
    await d.turn();
    await d.deliver("The afternoon drifts on.");
    expect(d.now().voicedDay).toBeUndefined();
  });
  it("voiced and ignored: the backlash lands answerDays after it was HEARD, not after it was decided", async () => {
    const d = demand(14);
    d.pass(LEVERAGE_PLAY.answerDays);
    await d.hear();
    expect(d.now().voicedDay).toBe(d.g.live.dayNumber);
    const before = d.trust();
    d.pass(LEVERAGE_PLAY.answerDays - 1);
    expect(d.now().status).toBe("open");
    d.pass(1);
    expect(d.now().status).toBe("refused");
    expect(d.trust()).toBeLessThan(before);
  });
  it("a refusal the player spoke is not silence: it closes the demand and no ignore cost follows", async () => {
    const d = demand(14);
    await d.hear();
    await d.turn();
    await d.say(d.play.holder);
    expect(d.now().status).toBe("answered");
    const after = d.trust();
    d.pass(LEVERAGE_PLAY.answerDays + 1);
    expect(d.trust()).toBe(after);
  });
  it("neither the message it was heard on nor talk to someone else answers it", async () => {
    const d = demand(14);
    await d.hear();
    await d.say(d.play.holder); // the same message: written before it was heard
    expect(d.now().status).toBe("open");
    await d.turn();
    await d.say(d.bystander); // the holder only overhears
    expect(d.now().status).toBe("open");
  });
});
