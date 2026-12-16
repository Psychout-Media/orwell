import { describe, it, expect, vi } from "vitest";

const steer: { actor?: string; plan?: Record<string, unknown> } = {};
vi.mock("../../src/engine/houseLife", async (orig) => {
  const real = await orig<typeof import("../../src/engine/houseLife")>();
  return { ...real, chooseHourAction: (hv: { owner: string }, seed: number) => (steer.actor && hv.owner === steer.actor && steer.plan ? (steer.plan as never) : real.chooseHourAction(hv as never, seed)) };
});

import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { PLAYER } from "../../src/domain/ids";
import type { Room } from "../../src/domain/house";
import { TALK_WALK_IN } from "../../src/engine/talkWalkIn";

/**
 * ORW-1671: a houseguest of the HOH's court whose approach the private talk's arrival window delays keeps the approach with them (before, only a goal, night-owl or attraction approach was kept, so the court came in as a plain visitor). Roles only.
 */
describe("ORW-1671: a delayed court visitor keeps the court approach", () => {
  async function stage(user: string, _unused?: never) { // eslint-disable-line @typescript-eslint/no-explicit-any
    const seed = 5;
    const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
    const mcp = reg.resolver()("player", user);
    await mcp.callTool("createCharacter", { playerName: "P", seed, archetype: "floater" });
    const sess = reg.sandboxFor(user).session as any; // eslint-disable-line @typescript-eslint/no-explicit-any
    await mcp.callTool("noteMessage", { messageId: "warm" });
    sess.live.premiereEntrance = undefined; sess.live.champagneCircle = undefined; sess.live.pending = undefined; sess.live.competition = undefined; sess.ceremonyBeat = null; sess.ceremonyHeld = null;
    const npcs = sess.house.npcs.map((n: { id: string }) => n.id) as string[];
    const [partner, visitor] = [npcs[0]!, npcs[1]!];
    const put = (id: string, room: Room): void => { sess.presence.set(id, room); sess.presenceBase?.set(id, room); };
    sess.awakeNow = () => new Set([PLAYER, ...npcs]);
    sess.setClaimsToPlayerEnabled(true);
    for (const id of [partner, visitor]) { const e = sess.rel.edge(id, PLAYER); e.trust = 0.9; e.affinity = 0.9; e.threat = 0.1; }
    const room: Room = "bathroom";
    put(PLAYER, room); put(partner, room);
    for (const id of npcs.slice(1)) put(id, "living-room");
    sess.noteConversationPartners([partner], "strategy");
    expect(sess.live.talkHold).toMatchObject({ npc: partner, room, private: true });
    sess.live.talkHold.since = sess.absHour() - 0.001; // still arriving

    steer.actor = visitor;
    steer.plan = { actor: visitor, kind: "plant", with: [PLAYER], place: room, manner: "warm", truthful: true, court: true };
    sess.houseLifeStretch(reg.sandboxFor(user).engine.events, npcs, 0, reg.sandboxFor(user).engine.knowledge);
    steer.actor = undefined;
    expect(sess.presence.get(visitor), "the arrival window kept them out").not.toBe(room);
    expect(sess.live.talkHold.deferred).toContain(visitor);
    expect(sess.live.talkHold.deferredApproach?.[visitor], "the court approach is kept with the id").toBeDefined();
    sess.live.talkHold.since = sess.absHour() - (TALK_WALK_IN.arriveHours + 0.01);
    sess.live.talkHold.until = sess.absHour() + 2;
    sess.talkWalkInSweep();
    return { sess, visitor };
  }
  it("a court plan the arrival window delays is raised at the entrance as the court's approach", async () => {
    const { sess, visitor } = await stage("orw1671-court");
    expect(sess.live.goalApproaches?.[visitor], "the court comes to the player once the visitor is in").toMatchObject({ goalId: "court" });
  });
});
