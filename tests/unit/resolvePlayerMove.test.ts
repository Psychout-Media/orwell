import { describe, it, expect } from "vitest";
import { advancePremiere } from "../support/premiereAdvance";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { GameSessionRegistry } from "../../src/composition/registry";
import { EngineCommandsAdapter } from "../../src/adapters/engine/EngineCommandsAdapter";
import { McpServer } from "../../src/adapters/mcp/McpServer";
import { PLAYER_TOOLS, PLAYER_AGENT_LEVERS } from "../../src/surfaces/tools/registry";
import { resolvePending } from "../../features/support/answerPending";
import { freeBedIn } from "../../src/engine/bedClaims";
import type { BedsState } from "../../src/engine/beds";
import type { Room } from "../../src/domain/house";
import { buildSandbox } from "../support/sandbox";

// ORW-419 - intent-first moves: the engine resolves the player's own move BEFORE the narrator. ORW-1300 slice 2: no move is read from the words; what is left is the typed bed claim (a fresh claim is a move to that bedroom).
// Roles only. The boundary test dispatches through McpServer.callTool (the four-place wiring rule).

type Live = { playedGame?: boolean; beds?: BedsState; premiereEntrance?: { stage?: string }; pending?: unknown; nightDepth?: number; timeOfDay?: string };
const liveOf = (s: GameSessionAdapter) => (s as unknown as { live: Live }).live;
const step = (s: GameSessionAdapter) => { const v = advancePremiere(s); if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req)); };

/** A started game past the premiere (beds open, no house event in session), the player standing in some room. */
function started(_seed: number): { s: GameSessionAdapter; here: string; bedroom: Room } {
  const s = new GameSessionRegistry().sandboxFor(`rpm-${Math.random()}`).session as GameSessionAdapter;
  s.setPremiereEntrancesEnabled(true);
  s.setBedRushEnabled(false);
  s.createCharacter({ playerName: "The Player", seed: _seed });
  liveOf(s).playedGame = true;
  for (let i = 0; i < 80 && liveOf(s).premiereEntrance?.stage !== "done"; i++) step(s);
  (s as unknown as { ensureBeds(): unknown }).ensureBeds();
  for (let i = 0; i < 60 && s.whereabouts()?.houseEvent; i++) step(s);
  const here = s.whereabouts()!.room;
  const bedroom = (["bedroom-a", "bedroom-b", "bedroom-c"] as Room[]).find((r) => r !== here && freeBedIn(liveOf(s).beds ?? { owner: {}, claims: [] }, r, new Set(s.livingIds())) !== undefined)!;
  return { s, here, bedroom };
}
const room = (s: GameSessionAdapter): string => s.whereabouts()!.room;

describe("ORW-419 resolvePlayerMove (engine)", () => {
  it("a typed bed claim moves the player and the state shows from/to", () => {
    const { s, here, bedroom } = started(21);
    const r = s.resolvePlayerMove({ text: "I take a bed", bed: { kind: "claim", room: bedroom } });
    expect(r.playerMove).toMatchObject({ from: here, to: bedroom });
    expect(room(s)).toBe(bedroom);
    expect(s.getGameState().playerMove).toMatchObject({ from: here, to: bedroom });
  });

  it("a later message with no move clears last turn's move", () => {
    const { s, bedroom } = started(24);
    s.resolvePlayerMove({ text: "I take a bed", bed: { kind: "claim", room: bedroom } });
    const r = s.resolvePlayerMove({ text: "I say hello" });
    expect(r.playerMove).toBeNull();
    expect(room(s)).toBe(bedroom);
    expect(s.getGameState().playerMove).toBeUndefined();
  });

  it("is refused in fiction during a house event: no move, presence and the clock unchanged", () => {
    const { s, bedroom } = started(25);
    const live = liveOf(s);
    live.pending = { kind: "eviction-vote", by: s.snapshot().house!.player.id };
    const clockBefore = JSON.stringify([live.nightDepth, live.timeOfDay]);
    const presBefore = JSON.stringify(s.whereabouts());
    const r = s.resolvePlayerMove({ text: "I take a bed", bed: { kind: "claim", room: bedroom } });
    expect(r.playerMove).toMatchObject({ refused: true });
    expect((r.playerMove as { reason: string }).reason.length).toBeGreaterThan(5);
    expect(JSON.stringify([live.nightDepth, live.timeOfDay])).toBe(clockBefore);
    expect(JSON.stringify(s.whereabouts())).toBe(presBefore);
  });

  it("is idempotent per idempotencyKey (a repeat does not re-move or re-resolve)", () => {
    const { s, bedroom } = started(26);
    const first = s.resolvePlayerMove({ text: "I take a bed", bed: { kind: "claim", room: bedroom }, idempotencyKey: "m1" });
    s.movePlayer("hallway");
    const again = s.resolvePlayerMove({ text: "I take a bed", bed: { kind: "claim", room: bedroom }, idempotencyKey: "m1" });
    expect(again).toEqual(first);
    expect(room(s)).toBe("hallway");
  });

  it("round-trips through a save", () => {
    const { s, here, bedroom } = started(27);
    s.resolvePlayerMove({ text: "I take a bed", bed: { kind: "claim", room: bedroom } });
    const core = s.snapshot();
    const s2 = new GameSessionAdapter();
    s2.restore(core);
    expect(s2.getGameState().playerMove).toMatchObject({ from: here, to: bedroom });
  });

  it("is null before a game starts", () => {
    expect(new GameSessionAdapter().resolvePlayerMove({ text: "I go to the kitchen" })).toEqual({ playerMove: null, whereabouts: null });
  });
});

describe("ORW-419 resolvePlayerMove (the MCP boundary)", () => {
  it("is a player tool and an INFRA lever (not a model lever)", () => {
    expect(PLAYER_TOOLS.map((t) => t.name)).toContain("resolvePlayerMove");
    expect(PLAYER_AGENT_LEVERS).not.toContain("resolvePlayerMove");
  });
  it("dispatches through McpServer.callTool, moves the player on a typed bed claim, and refuses a bad shape", async () => {
    const sb = buildSandbox(1);
    const { s: session, here, bedroom } = started(31);
    const commands = new EngineCommandsAdapter(sb.engine.events, sb.engine.knowledge);
    const srv = new McpServer("player", { player: sb.player, admin: sb.admin, summary: sb.summary, commands, session });
    const res = (await srv.callTool("resolvePlayerMove", { text: "I take a bed", bed: { kind: "claim", room: bedroom }, idempotencyKey: "k1" })) as { playerMove: { from: string; to: string } };
    expect(res.playerMove).toMatchObject({ from: here, to: bedroom });
    await expect(srv.callTool("resolvePlayerMove", {})).rejects.toThrow(/text/);
  });
});
