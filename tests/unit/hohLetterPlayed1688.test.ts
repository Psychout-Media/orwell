import { describe, it, expect } from "vitest";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { PLAYER } from "../../src/domain/ids";
import { resolvePending } from "../../features/support/answerPending";
import { endHeldNight } from "../support/heldNight";

/**
 * ORW-1688 / ORW-1677, reached through play: a season is created, the player sends messages and answers what the engine asks until a houseguest wins HOH. From there the only inputs are the
 * player's own public calls (a message and its settle, a walk to the HOH room). Nothing on the session is set by hand; private state is only read. Roles only.
 */

/* eslint-disable @typescript-eslint/no-explicit-any */
async function playToCrown(seed: number, user: string) {
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry;
  const mcp = reg.resolver()("player", user);
  const call = (name: string, args: Record<string, unknown> = {}): Promise<any> => mcp.callTool(name, args) as Promise<any>;
  await call("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  const sb = reg.sandboxFor(user);
  let n = 0;
  const turn = async () => {
    const messageId = `m${++n}`;
    await call("noteMessage", { messageId, worldFirst: true });
    const v = await call("settleWorld", { messageId, worldFirst: true });
    return call("getMomentPrompt", { moment: "social", worldFirst: true, snapshotId: v.snapshotId });
  };
  const hohRoomEvents = () => sb.engine.events.queryAll().filter((e) => e.type === "hoh-room");
  for (let i = 0; i < 80 && hohRoomEvents().length === 0; i++) {
    await turn();
    const view = await call("advanceGame");
    if (view.pending) resolvePending(view.pending, (req) => void sb.session.submitDecision(req));
    if (view.held) await endHeldNight(call, user);
  }
  const state = await call("gameStatus");
  const hoh = state.hoh as { id: string; name: string };
  expect(hoh?.id, "a houseguest, not the player, holds the HOH").not.toBe(PLAYER);
  expect(hohRoomEvents().length, "the crown opened the HOH room").toBeGreaterThan(0);
  expect((await call("whereabouts")).room, "the player is not up there yet").not.toBe("hoh-room");
  const letters = () => hohRoomEvents().filter((e) => e.content.includes("photos and letter"));
  const noShows = () => hohRoomEvents().filter((e) => e.content.startsWith("The Player did not come up to"));
  /** The HOH's read of the player (read only). */
  const read = () => ({ ...(sb.session as any).rel.peek(hoh.id, PLAYER) }) as { affinity: number; trust: number };
  return { call, sb, hoh, turn, letters, noShows, read, nextMessageId: () => `m${++n}` };
}

describe("ORW-1677 through play: the HOH letter waits for the player's visit", () => {
  it("nothing is revealed until the player walks up; the walk delivers the letter once, to the player, and a visitor is never slighted afterwards", async () => {
    const r = await playToCrown(5, "orw1688-letter");
    const first = await r.turn();
    expect(first.worldBlock ?? "").not.toMatch(/photos and letter/);
    expect(r.letters()).toHaveLength(0);

    const moved = await r.call("moveTo", { room: "hoh-room" });
    expect(moved.moveRefused).toBeUndefined();
    expect(moved.room).toBe("hoh-room");
    expect(r.letters()).toHaveLength(1);
    expect(r.letters()[0]!.witnessSet).toContain(PLAYER);
    expect(r.letters()[0]!.content).toContain(r.hoh.name);
    const next = await r.turn();
    expect(next.worldBlock).toMatch(/photos and letter[^;]*\(must voice\)/);

    // leave, come back, and let the open hours run out
    await r.call("moveTo", { room: "kitchen" });
    await r.call("moveTo", { room: "hoh-room" });
    for (let i = 0; i < 48; i++) await r.turn();
    expect((await r.turn()).worldBlockItems?.hohRoom, "the open window has closed").toBeUndefined();
    expect(r.letters(), "once per reign").toHaveLength(1);
    expect(r.noShows()).toHaveLength(0);
  }, 240_000);

  it("a player who never goes up is slighted once when the open hours pass: the HOH's read drops and the house sees it; a late visit still finds the letter", async () => {
    const r = await playToCrown(5, "orw1688-noshow");
    let drop: { before: ReturnType<typeof r.read>; after: ReturnType<typeof r.read> } | undefined;
    for (let i = 0; i < 60 && !drop; i++) {
      // the slight lands in the settle, so the read is taken on both sides of that one call
      const messageId = r.nextMessageId();
      await r.call("noteMessage", { messageId, worldFirst: true });
      const before = r.read();
      await r.call("settleWorld", { messageId, worldFirst: true });
      if (r.noShows().length > 0) drop = { before, after: r.read() };
    }
    expect(drop, "the window closed with the player never up there").toBeDefined();
    expect(drop!.after.affinity).toBeLessThan(drop!.before.affinity);
    expect(drop!.after.trust).toBeLessThan(drop!.before.trust);
    expect(r.noShows()).toHaveLength(1);
    expect(r.noShows()[0]!.witnessSet).toEqual(expect.arrayContaining([PLAYER, r.hoh.id]));
    expect(r.letters(), "no visit, no letter").toHaveLength(0);
    for (let i = 0; i < 12; i++) await r.turn();
    expect(r.noShows(), "once").toHaveLength(1);

    const moved = await r.call("moveTo", { room: "hoh-room" });
    expect(moved.moveRefused, "the first visit of a reign is always let in").toBeUndefined();
    expect(r.letters()).toHaveLength(1);
  }, 240_000);
});
