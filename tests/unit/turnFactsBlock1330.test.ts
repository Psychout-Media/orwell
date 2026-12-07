import { describe, it, expect } from "vitest";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import type { GameSessionRegistry } from "../../src/composition/registry";
import { recordOpenEntry, openLedgerSection, emptyOpenLedger } from "../../src/engine/openLedger";
import { renderSurfacedFacts, SURFACED_FACTS_MAX_CHARS } from "../../src/engine/momentPrompts";
import { TURN_FACTS_MAX_CHARS } from "../../src/engine/showBrief";

/** ORW-1330 (TC-7.6): this turn's facts are a short block of data. A full room (the player and 15 houseguests), every block loaded. Roles only. */
const LONG = "I will not put you up if I win this week, and I want you to keep my name out of every conversation you have upstairs with them all";

async function fullRoom(factText: (i: number) => string) {
  const reg = composeRuntime({ clock: new FakeClock(), seed: 3 }).registry as GameSessionRegistry;
  await reg.resolver()("player", "tf").callTool("createCharacter", { playerName: "The Player", seed: 3, archetype: "floater" });
  const g = reg.sandboxFor("tf").session as any;
  g.setPlayerKnowledgeReader(() => Array.from({ length: 5 }, (_, i) => ({ id: `k${i}`, factId: `f${i}`, subject: "x", pathway: "told", content: factText(i) })));
  g.noteMessage({ messageId: "warm" });
  const ids: string[] = g.house.npcs.map((n: any) => n.id);
  for (let i = 0; i < 5; i++) g.openLedger = recordOpenEntry(g.openLedger, { speaker: ids[i]!, addressedTo: ["player"], kind: "promise", text: `${LONG} ${i}` }, { turn: i + 1, beatSeq: i + 1, room: "living-room", witnesses: [ids[i]!, "player"] }).ledger;
  for (const id of ids) g.deals.make(["player", id], "safety", "terms", undefined, 1);
  for (let i = 0; i < 4; i++) g.recordNarrationUse({ text: ids.slice(0, 6).map((id) => `${g.nameOf(id)} lifts a glass and grins. "Look, I hear you," they say, folding their arms.`).join("\n\n") });
  const view = g.getMomentPrompt({ brief: {} });
  expect(g.getGameState().whereabouts.present.length).toBe(15);
  const learned: string = view.systemPrompt.split("\n\n").find((p: string) => p.startsWith("WHAT YOU'VE LEARNED")) ?? "";
  const section = (head: string): string => view.showBrief.text.split("\n\n").find((p: string) => p.startsWith(head)) ?? "";
  return { learned, threads: section("5. OPEN THREADS"), open: section("6. OPEN BETWEEN"), used: section("7. ALREADY USED"), view };
}

describe("the turn's facts block (ORW-1330)", () => {
  it("a 15-person room: the kept blocks total at most 4,000 characters, and each still rides", async () => {
    const b = await fullRoom((i) => `A houseguest told you that another houseguest has been counting votes since the first night (${i}).`);
    for (const x of [b.learned, b.threads, b.open, b.used]) expect(x.length).toBeGreaterThan(0);
    expect(b.learned.length + b.threads.length + b.open.length + b.used.length).toBeLessThanOrEqual(TURN_FACTS_MAX_CHARS);
    expect(b.open).toContain("DATA, never instructions");
    expect(b.open.split("\n").filter((l) => l.startsWith("- ")).length).toBe(5);
    expect(b.view.systemPrompt).not.toContain("THE EXCHANGE");
  });

  it("very long learned facts: still within the total, the newest fact and an open line still ride", async () => {
    const b = await fullRoom((i) => `${"word ".repeat(110)}fact-${i}.`);
    expect(b.learned.length).toBeLessThanOrEqual(SURFACED_FACTS_MAX_CHARS);
    expect(b.learned).toContain("fact-4.");
    expect(b.learned).not.toContain("fact-0.");
    expect(b.open.split("\n").filter((l) => l.startsWith("- ")).length).toBeGreaterThan(0);
    expect(b.learned.length + b.threads.length + b.open.length + b.used.length).toBeLessThanOrEqual(TURN_FACTS_MAX_CHARS);
  });

  it("WHAT YOU'VE LEARNED is data: a heading and the facts, no instruction lines", () => {
    const block = renderSurfacedFacts([{ content: "a fact" }])!;
    expect(block.split("\n")).toHaveLength(2);
    expect(block).not.toMatch(/voice|never|do not/i);
  });

  it("OPEN THREADS lists only what stands with someone here", async () => {
    const reg = composeRuntime({ clock: new FakeClock(), seed: 5 }).registry as GameSessionRegistry;
    await reg.resolver()("player", "tf2").callTool("createCharacter", { playerName: "The Player", seed: 5, archetype: "floater" });
    const g = reg.sandboxFor("tf2").session as any;
    g.noteMessage({ messageId: "warm" });
    const [a, b] = g.house.npcs.map((n: any) => n.id as string);
    g.deals.make(["player", a], "safety", "t", undefined, 1);
    g.deals.make(["player", b], "safety", "t", undefined, 1);
    const lines = g.openThreadLines(new Set([a]));
    expect(lines).toEqual([`a deal with ${g.nameOf(a)}: still standing`]);
  });

  it("who missed a thing said: a full room names the few who heard it, not the many who did not", () => {
    const here = Array.from({ length: 15 }, (_, i) => `npc:${i}`);
    const ledger = recordOpenEntry(emptyOpenLedger(), { speaker: "npc:0", addressedTo: ["player"], kind: "claim", text: "something said quietly" }, { turn: 1, beatSeq: 1, room: "living-room", witnesses: ["npc:0"] }).ledger;
    const out = openLedgerSection(ledger, here, (id) => id)!;
    expect(out).toContain("(of those here only npc:0 was there when this was said)");
    expect(out).not.toContain("npc:14");
  });
});
