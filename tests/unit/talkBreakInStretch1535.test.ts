import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { PLAYER } from "../../src/domain/ids";
import type { Room } from "../../src/domain/house";
import { DESIRE } from "../../src/engine/desireClock";
import { TALK_WALK_IN } from "../../src/engine/talkWalkIn";

/**
 * ORW-1535 / ORW-1599: one entrance per stretch. A houseguest the arrival window kept out (talkHold.deferred) and a break-in on the same private talk must not both land in one stretch, and a talk
 * already broken into does not also bring in a kept-out houseguest. Staged by hand on a played season (the live runtime); roles only.
 */
async function staged(user: string) {
  const seed = 5;
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "P", seed, archetype: "floater" });
  const sess = reg.sandboxFor(user).session as any; // eslint-disable-line @typescript-eslint/no-explicit-any
  await mcp.callTool("noteMessage", { messageId: "warm" });
  sess.live.premiereEntrance = undefined; sess.live.champagneCircle = undefined; sess.live.pending = undefined; sess.live.competition = undefined; sess.ceremonyBeat = null; sess.ceremonyHeld = null;
  const npcs = sess.house.npcs.map((n: { id: string }) => n.id) as string[];
  const partner = npcs[0]!, visitor = npcs[1]!;
  const put = (id: string, room: Room): void => { sess.presence.set(id, room); sess.presenceBase?.set(id, room); };
  sess.awakeNow = () => new Set([PLAYER, ...npcs]);
  const room: Room = "bathroom";
  put(PLAYER, room); put(partner, room);
  for (const id of npcs.slice(1)) put(id, "living-room");
  sess.noteConversationPartners([partner], "strategy");
  expect(sess.live.talkHold).toMatchObject({ npc: partner, room, private: true });
  sess.live.talkHold.until = sess.absHour() + 4;
  sess.live.talkHold.since = sess.absHour() - (TALK_WALK_IN.arriveHours + 0.5); // the arrival window has passed
  sess.live.talkHold.deferred = [visitor];
  return { sess, partner, visitor, room };
}

describe("one entrance per stretch on a private talk", () => {
  it("a talk already broken into does not also bring in a kept-out houseguest; they stay queued", async () => {
    const { sess, partner, visitor, room } = await staged("orw1535-spent");
    sess.live.talkHold.brokenIn = npcOther(sess, partner, visitor);
    expect(sess.talkWalkInSweep().some((m: { id: string }) => m.id === visitor)).toBe(false);
    expect(sess.presence.get(visitor)).not.toBe(room);
    expect(sess.live.talkHold.deferred).toEqual([visitor]);
  }, 120_000);

  it("a stretch that brought a kept-out houseguest in lets no break-in land in the same stretch; the next stretch it may", async () => {
    const { sess, partner, visitor } = await staged("orw1535-stretch");
    const bold = { archetype: "hothead", strategyStyle: "aggressive" };
    sess.agendaCharacterOf = () => bold;
    const urgent = DESIRE.threshold + 0.9;
    // the break-in is a chance per quarter hour (ORW-1535 rate call): step to a quarter hour where this bold, pressing houseguest comes in
    const nextOpen = (): void => { for (let k = 0; k < 400 && !sess.breaksInNow(visitor, partner, urgent); k++) sess.live.nightDepth += TALK_WALK_IN.slotHours; };
    nextOpen();
    expect(sess.breaksInNow(visitor, partner, urgent), "the control: a bold, pressing want breaks in at some quarter hour").toBe(true);
    sess.talkWalkInSweep();
    expect(sess.live.talkHold.deferredAt).toBe(sess.absHour());
    expect(sess.breaksInNow(visitor, partner, urgent), "no break-in in the stretch an entrant came in").toBe(false);
    sess.live.nightDepth += TALK_WALK_IN.slotHours;
    nextOpen();
    expect(sess.breaksInNow(visitor, partner, urgent), "a later stretch").toBe(true);
  }, 120_000);
});

const npcOther = (sess: any, a: string, b: string): string => sess.house.npcs.map((n: { id: string }) => n.id).find((id: string) => id !== a && id !== b); // eslint-disable-line @typescript-eslint/no-explicit-any
