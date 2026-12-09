import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { PLAYER } from "../../src/domain/ids";
import { APPOINTMENT_HOURS } from "../../src/engine/invitations";

/**
 * ORW-1313 (TC-5.3 acceptance 4, the R2-6 case): a houseguest tells the player where to find them. The words are recorded with the room; the houseguest goes there and waits, and keeps to it for a few hours
 * or until the player has been there. Roles only; the cast comes from a seed.
 */
async function scene(seed: number, user: string) {
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  const sess = reg.sandboxFor(user).session as any;
  await mcp.callTool("noteMessage", { messageId: "warm" });
  const here: string = sess.whereabouts().room;
  const there = ["kitchen", "backyard", "living-room"].find((r) => r !== here)!;
  const speaker: string = sess.livingIds().find((i: string) => i !== PLAYER);
  sess.presence.set(speaker, here);
  sess.houseEventInSession = () => false; sess.ceremonyHeld = null; // the premiere circle is over: the house is free to walk
  const say = (place: unknown, who = speaker, to: string[] = [PLAYER]) =>
    sess.recordOpenLedger({ text: "I'll be waiting there, come find me.", speaker: who, addressedTo: to, kind: "plan", ...(place !== undefined ? { place } : {}) });
  return { sess, here, there, speaker, say };
}

describe("ORW-1313 acceptance 4: the room crosses the tool door", () => {
  it("recordOpenLedger through the MCP boundary carries the place; a non-string place is refused", async () => {
    const reg = composeRuntime({ clock: new FakeClock(), seed: 11 }).registry as GameSessionRegistry;
    const mcp = reg.resolver()("player", "u1313g");
    await mcp.callTool("createCharacter", { playerName: "The Player", seed: 11, archetype: "floater" });
    const sess = reg.sandboxFor("u1313g").session as any;
    await mcp.callTool("noteMessage", { messageId: "warm" });
    const here: string = sess.whereabouts().room;
    const there = ["kitchen", "backyard", "living-room"].find((r) => r !== here)!;
    const speaker: string = sess.livingIds().find((i: string) => i !== PLAYER);
    sess.presence.set(speaker, here);
    const ok: any = await mcp.callTool("recordOpenLedger", { text: "Come find me there.", speaker, addressedTo: [PLAYER], kind: "plan", place: there });
    expect(ok).toMatchObject({ accepted: true });
    expect(sess.live.appointments).toHaveLength(1);
    await expect(mcp.callTool("recordOpenLedger", { text: "x", speaker, addressedTo: [PLAYER], kind: "plan", place: 7 })).rejects.toThrow();
  });
});

describe("ORW-1313 acceptance 4: an invitation with a place is kept", () => {
  for (const seed of [11, 23]) {
    it(`seed ${seed}: the speaker goes to the room they named and is held there`, async () => {
      const { sess, here, there, speaker, say } = await scene(seed, `u1313a-${seed}`);
      expect(say(there)).toMatchObject({ accepted: true });
      expect(sess.live.appointments).toHaveLength(1);
      sess.invitationSweep();
      expect(sess.presence.get(speaker)).toBe(there);
      expect(sess.presence.get(speaker)).not.toBe(here);
      expect(sess.tetheredIds().has(speaker)).toBe(true); // held: the engine's own movement does not take them elsewhere
    });
  }

  it("a room that is not in the house, a player speaker, or an invitation to no one in particular writes no stand", async () => {
    const { sess, speaker, there, say } = await scene(11, "u1313b");
    expect(say("the moon")).toMatchObject({ accepted: true });
    expect(sess.live.appointments ?? []).toHaveLength(0);
    expect(sess.recordOpenLedger({ text: "Come find me there.", speaker: PLAYER, addressedTo: [speaker], kind: "plan", place: there })).toMatchObject({ accepted: true });
    expect(sess.live.appointments ?? []).toHaveLength(0);
    expect(say(undefined)).toMatchObject({ accepted: true }); // no place: exactly as before
    expect(sess.live.appointments ?? []).toHaveLength(0);
  });

  it("the stand ends after its window and no longer holds them", async () => {
    const { sess, there, speaker, say } = await scene(11, "u1313c");
    say(there);
    sess.invitationSweep();
    expect(sess.tetheredIds().has(speaker)).toBe(true);
    sess.live.appointments[0].hour = sess.absHour() - APPOINTMENT_HOURS - 1;
    expect(sess.tetheredIds().has(speaker)).toBe(false);
    expect(sess.live.appointments).toHaveLength(0);
  });

  it("the stand ends once the player has been there with them (met)", async () => {
    const { sess, there, speaker, say } = await scene(11, "u1313d");
    say(there);
    sess.invitationSweep();
    sess.presence.set(PLAYER, there);
    expect(sess.tetheredIds().has(speaker)).toBe(false);
    expect(sess.live.appointments).toHaveLength(0);
  });

  it("a houseguest the engine cannot move (asleep, away) stays put and the stand holds nothing", async () => {
    const { sess, here, there, speaker, say } = await scene(11, "u1313e");
    say(there);
    sess.awakeNow = () => new Set<string>([PLAYER]); // everyone else asleep
    sess.invitationSweep();
    expect(sess.presence.get(speaker)).toBe(here);
  });

  it("a headless game (not a played one) writes no stand", async () => {
    const { sess, there, say } = await scene(11, "u1313f");
    sess.live.playedGame = false;
    say(there);
    expect(sess.live.appointments ?? []).toHaveLength(0);
  });
});
