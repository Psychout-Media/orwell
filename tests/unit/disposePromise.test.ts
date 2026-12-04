import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER } from "../../src/domain/ids";
import { McpServer } from "../../src/adapters/mcp/McpServer";
import { EngineCommandsAdapter } from "../../src/adapters/engine/EngineCommandsAdapter";
import { PLAYER_TOOLS } from "../../src/surfaces/tools/registry";
import { buildSandbox } from "../support/sandbox";
import type { OpenLedger } from "../../src/engine/openLedger";
import type { DisposePromiseResult } from "../../src/ports/GameSession";

/**
 * ORW-1294 (TC-3.6): the player's promise is recorded the moment it is disposed, with who heard it, by the ENGINE. Real engine, no model. Roles only.
 */
type G = {
  movePlayer(room: string): { present: Array<{ id: string }> } | undefined;
  noteMessage(m: unknown): void; setAdvanceGateEnabled(on: boolean): void; setPromiseTermsEnabled(on: boolean): void;
  snapshot(): { openLedger?: OpenLedger };
};
function started() {
  const sb = new GameSessionRegistry().sandboxFor(`dp-${Math.random()}`);
  sb.session.createCharacter({ playerName: "The Player", archetype: "floater", seed: 7 });
  sb.session.advanceGame(); sb.session.advanceGame();
  const g = sb.session as unknown as G;
  (sb.session as unknown as { live: { playedGame?: boolean } }).live.playedGame = true;
  g.setAdvanceGateEnabled(false);
  sb.session.setAssurancesEnabled(true);
  g.setPromiseTermsEnabled(true);
  g.noteMessage({ messageId: "m1" });
  const present = g.movePlayer("living-room")!.present.map((p) => p.id).filter((i) => i !== PLAYER);
  if (present.length < 3) throw new Error("need three houseguests present");
  return { sb, g, present, session: sb.session };
}
const entries = (g: G) => (g.snapshot().openLedger?.entries ?? []) as unknown as Array<{ kind?: string; speaker?: string; addressedTo?: string[]; witnesses?: string[]; term?: { what: string; to: string; by: string } }>;
const promises = (g: G) => entries(g).filter((e) => e.term);

describe("disposePromise (TC-3.6)", () => {
  it("records one typed promise with the earshot as witnesses, at once", () => {
    const { session, g, present } = started();
    const [promisee, other] = present as [string, string];
    const r = session.disposePromise({ what: "no-nominate", to: [promisee], text: "I'll keep you safe this week" }) as DisposePromiseResult;
    expect(r.outcome).toBe("recorded");
    expect(r.what).toBe("no-nominate");
    expect(r.heardBy.map((h) => h.id)).toContain(other); // the others in earshot heard it
    const rows = promises(g);
    expect(rows).toHaveLength(1);
    expect(rows[0]!.term).toMatchObject({ what: "no-nominate", to: promisee, by: PLAYER });
    expect(rows[0]!.witnesses).toEqual(expect.arrayContaining([other]));
  });

  it("'I won't put you up' is a no-nominate promise, never its opposite", () => {
    const { session, g, present } = started();
    const r = session.disposePromise({ what: "no-nominate", to: [present[0]!], text: "I won't put you up" }) as DisposePromiseResult;
    expect(r.outcome).toBe("recorded");
    expect(promises(g).map((e) => e.term!.what)).toEqual(["no-nominate"]);
  });

  it("a conditional is refused and writes nothing", () => {
    const { session, g, present } = started();
    const r = session.disposePromise({ what: "no-nominate", to: [present[0]!], conditional: true, text: "if you win, I'd keep you" }) as DisposePromiseResult;
    expect(r).toMatchObject({ outcome: "refused", reason: "conditional" });
    expect(promises(g)).toHaveLength(0);
  });

  it("refuses an unknown kind, a missing listener and someone out of the room", () => {
    const { session, g } = started();
    expect((session.disposePromise({ what: "make-it-rain", to: ["x"] }) as DisposePromiseResult).reason).toBe("malformed");
    expect((session.disposePromise({ what: "no-nominate", to: [] }) as DisposePromiseResult).reason).toBe("malformed");
    expect((session.disposePromise({ what: "no-nominate", to: ["nobody-here"] }) as DisposePromiseResult).reason).toBe("no-listener");
    expect(promises(g)).toHaveLength(0);
  });

  it("the caller cannot name the witnesses: only who is in earshot hears it", () => {
    const { session, present } = started();
    const r = session.disposePromise({ what: "no-evict-vote", to: [present[0]!] } as never) as DisposePromiseResult;
    expect(r.heardBy.every((h) => present.includes(h.id as string))).toBe(true);
  });

  it("a repeated idempotency key replays the first outcome and writes nothing more", () => {
    const { session, g, present } = started();
    const a = session.disposePromise({ what: "final-two", to: [present[0]!], idempotencyKey: "k1" }) as DisposePromiseResult;
    const b = session.disposePromise({ what: "final-two", to: [present[0]!], idempotencyKey: "k1" }) as DisposePromiseResult;
    expect(a.outcome).toBe("recorded");
    expect(b).toEqual(a);
    expect(promises(g)).toHaveLength(1);
  });

  it("is on the player channel, and dispatches through McpServer.callTool (not 'not available')", async () => {
    expect(PLAYER_TOOLS.map((t) => t.name)).toContain("disposePromise");
    const sb = buildSandbox(1);
    const { GameSessionAdapter } = await import("../../src/adapters/engine/GameSessionAdapter");
    const session = new GameSessionAdapter();
    const commands = new EngineCommandsAdapter(sb.engine.events, sb.engine.knowledge);
    const server = new McpServer("player", { player: sb.player, admin: sb.admin, summary: sb.summary, commands, session });
    session.createCharacter({ playerName: "The Player", seed: 5 });
    await expect(server.callTool("disposePromise", { what: "no-nominate", to: "not-a-list" })).rejects.toThrow(/to/);
    const res = await server.callTool("disposePromise", { what: "no-nominate", to: ["someone"], conditional: true });
    expect(res === null || (res as DisposePromiseResult).outcome === "refused").toBe(true);
  });
});
