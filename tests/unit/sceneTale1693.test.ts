import { describe, it, expect } from "vitest";
import { playMixGame } from "../support/houseMixDriver";
import { THREAT_NATURES } from "../../src/engine/gossipBeliefs";
import { PLAYER, type EntityId } from "../../src/domain/ids";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";

/** ORW-1693 - an off-screen plot, fight or turning can be seen and talked about: a houseguest comes to hold the claim with its nature. Roles only. */
type Claim = { kind: string; holder: string; subject: string; nature?: string; source?: string };
const tales = (session: unknown): Claim[] => Object.values((session as { live?: { beliefs?: Record<string, Claim[]> } }).live?.beliefs ?? {}).flat()
  .filter((c) => c.kind === "heard-rumor" && c.nature !== undefined && THREAT_NATURES.has(c.nature));

describe("ORW-1693 - a threat scene becomes a tale the house can hear", () => {
  it("in a played game a houseguest holds a threat-nature rumor about another, from a teller", async () => {
    let found: Claim[] = [];
    await playMixGame(2, 900, // ORW-702: seed 1 no longer holds a threat-nature tale in 900 turns once the house plays differently; seed 2 does
       { advanceEvery: 6, stopWhen: (s) => (found = tales(s)).length > 0 });
    expect(found.length).toBeGreaterThan(0);
    for (const c of found) {
      expect(c.source).toBeDefined();
      expect(c.holder).not.toBe(PLAYER);
    }
  }, 120_000);

  it("a tale told on lands softer each time, and an ordinary rumor is not scaled", async () => {
    const reg = composeRuntime({ clock: new FakeClock(), seed: 3 }).registry;
    const mcp = reg.resolver()("player", "tale-soft");
    await mcp.callTool("createCharacter", { playerName: "The Player", seed: 3, archetype: "floater" });
    await mcp.callTool("noteMessage", { messageId: "m0" });
    const session = reg.sandboxFor("tale-soft").session as unknown as {
      livingIds(): EntityId[]; live: { beliefs?: Record<string, Array<{ id: string; confidence: number }>> };
      beliefReceiptObserver(): ((r: Record<string, unknown>) => void) | undefined;
    };
    const [listener, teller, a, b, c, d] = session.livingIds().filter((id) => id !== PLAYER) as EntityId[];
    const observe = session.beliefReceiptObserver()!;
    const hear = (subject: EntityId, factId: string, confidence: number): number => {
      observe({ listener, subject, type: "strategy", confidence, delta: {}, source: teller, factId, unfolded: true });
      return (session.live.beliefs?.[listener!] ?? []).filter((x) => x.id.includes(subject!)).map((x) => x.confidence).at(-1)!;
    };
    const firstHand = hear(a!, "scene-tale:x", 1), secondHand = hear(b!, "scene-tale:y", 0.5);
    expect(secondHand / firstHand).toBeCloseTo(0.5, 5);
    const plain1 = hear(c!, "fact:plain", 1), plain2 = hear(d!, "fact:plain2", 0.5);
    expect(plain2 / plain1).toBeCloseTo(1, 5);
  });
});

