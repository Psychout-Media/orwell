import { describe, it, expect } from "vitest";
import { advancePremiere } from "../support/premiereAdvance";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { GameSessionRegistry } from "../../src/composition/registry";
import { McpServer } from "../../src/adapters/mcp/McpServer";
import { EngineCommandsAdapter } from "../../src/adapters/engine/EngineCommandsAdapter";
import { buildSandbox } from "../support/sandbox";
import { resolvePending } from "../../features/support/answerPending";
import { roomOfBed, type BedsState } from "../../src/engine/beds";
import { freeBedIn } from "../../src/engine/bedClaims";
import type { Room } from "../../src/domain/house";

/**
 * ORW-1659 (slice 1, the reading's claim): the turn's reading makes the bed claim and hands the engine a bedroom it named by meaning. That structured claim IS the
 * intent: the player's words are not read for one. A reading with a room commits the claim even when the words carry no bed word; the room must be a real bedroom.
 * Roles only.
 */
type Live = { playedGame?: boolean; beds?: BedsState; premiereEntrance?: { stage?: string } };
const liveOf = (s: GameSessionAdapter) => (s as unknown as { live: Live }).live;
const step = (s: GameSessionAdapter) => { const v = advancePremiere(s); if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req)); };

function inside(): GameSessionAdapter {
  const s = new GameSessionRegistry().sandboxFor(`orw1659-${Math.random()}`).session as GameSessionAdapter;
  s.setPremiereEntrancesEnabled(true);
  s.setBedRushEnabled(false);
  s.createCharacter({ playerName: "P", seed: 11 });
  liveOf(s).playedGame = true;
  for (let i = 0; i < 80 && liveOf(s).premiereEntrance?.stage !== "done"; i++) step(s);
  (s as unknown as { ensureBeds(): unknown }).ensureBeds();
  for (let i = 0; i < 60 && s.whereabouts()?.houseEvent; i++) step(s);
  return s;
}
const freeBedroom = (s: GameSessionAdapter): Room => {
  const room = (["bedroom-a", "bedroom-b", "bedroom-c"] as Room[]).find((r) => freeBedIn(liveOf(s).beds ?? { owner: {}, claims: [] }, r, new Set(s.livingIds())) !== undefined);
  expect(room, "a bedroom with a free spot").toBeDefined();
  return room!;
};

describe("ORW-1659: the reading's structured claim is the bed intent", () => {
  it("a claim the reading made commits with words that name no bed", () => {
    const s = inside();
    const room = freeBedroom(s);
    s.resolvePlayerMove({ text: "dibs on that one", bed: { kind: "claim", room } });
    expect(roomOfBed(liveOf(s).beds!.owner["player"]!)).toBe(room);
  });
  it("a made-up room claims nothing", () => {
    const s = inside();
    s.resolvePlayerMove({ text: "dibs", bed: { kind: "claim", room: "kitchen" } });
    expect(liveOf(s).beds!.owner["player"]).toBeUndefined();
  });
  it("the claim comes through the MCP door, and a malformed one is refused there", async () => {
    const s = inside();
    const room = freeBedroom(s);
    const sb = buildSandbox(1);
    const server = new McpServer("player", { player: sb.player, admin: sb.admin, summary: sb.summary, commands: new EngineCommandsAdapter(sb.engine.events, sb.engine.knowledge), session: s });
    const bad = await server.callTool("resolvePlayerMove", { text: "x", bed: { kind: "swap", room } }).then(() => "ok", (e: Error) => String(e.message));
    expect(bad).toMatch(/bed/);
    expect(liveOf(s).beds!.owner["player"]).toBeUndefined();
    await server.callTool("resolvePlayerMove", { text: "dibs", bed: { kind: "claim", room } });
    expect(roomOfBed(liveOf(s).beds!.owner["player"]!)).toBe(room);
  });
});
