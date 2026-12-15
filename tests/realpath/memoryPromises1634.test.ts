import { describe, it, expect } from "vitest";
import { playedGame } from "../support/playedGame";

/**
 * ORW-1634: MEMORY_PROMISES (B22) reached through play. A season is played through the player's levers until the player stands in a room with two awake houseguests; the player
 * then gives one of them a casual assurance through the real `recordInteraction` tool (the MCP player channel, a scene with both named), and the engine stores the OTHER houseguest
 * as someone who heard it (`heardBy`), so they remember its keeping or breaking too. Nothing is set by hand; the switch stays at its default (on). Run with ORWELL_MEMORY_PROMISES=0
 * no witness is stored and this test fails. Roles only.
 */
type Row = { from: string; to: string; kind: string; heardBy?: string[] };
describe("a promise made in front of a third houseguest is heard by them (played)", () => {
  it("the assurance row names the other houseguest in the room as a witness", async () => {
    const g = playedGame({ seed: 3, user: "orw1634-promises" });
    let pair: string[] = [];
    g.playUntil(() => {
      const near = ((g.s.whereabouts()?.present ?? []) as Array<{ id: string; outOfEarshot?: boolean; asleep?: boolean }>).filter((p) => !p.outOfEarshot && !p.asleep).map((p) => p.id);
      pair = near.slice(0, 2);
      return pair.length === 2;
    }, 1500, "the player in a room with two awake houseguests");
    const [to, other] = pair as [string, string];
    const res = await g.sb.mcp.player.callTool("recordInteraction", { initiator: "player", witnessSet: ["player", to, other], content: "I will keep you safe this week.", assurance: { kind: "safe" } });
    expect(res, "the scene was recorded").toBeTruthy();
    const rows = ((g.s.snapshot() as unknown as { live: { assurances?: { items: Row[] } } }).live.assurances?.items ?? []).filter((r) => r.from === "player" && r.to === to);
    expect(rows.length, "the assurance is on the ledger").toBeGreaterThan(0);
    expect(rows[rows.length - 1]!.heardBy, "the houseguest who was there heard it").toEqual([other]);
  }, 600_000);
});
