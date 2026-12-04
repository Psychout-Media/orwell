import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { WORLD_BLOCK_HEADING, buildWorldBlock, renderWorldBlock } from "../../src/engine/worldBlock";
import { renderHardConstraints } from "../../src/engine/momentPrompts";

/**
 * World first, slice S7 (ORW-1285 / TC-2.8 crit 1): with this turn's world block going to the narrator, the prompt holds exactly ONE list of who is here. The game context, the hard constraints and the
 * Show Brief point at the block instead of repeating it, so no two lists can disagree. Without the block (the setting off, or no snapshot) every one of them still lists who is here, as before.
 */

/** A line that lists who is with the player, in any of the blocks the narrator is handed. */
const WHO_IS_HERE = /^\s*(?:With you|Here with you|HERE with you|Already inside the house[^:\n]*):|The ONLY people with the player right now(?: \(at the player's end\))? are: /gm;
const count = (t: string | undefined): number => (t ? (t.match(WHO_IS_HERE) ?? []).length : 0);

async function turn(user: string, seed: number) {
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  const sess = reg.sandboxFor(user).session as any;
  await mcp.callTool("noteMessage", { messageId: "warm" });
  await mcp.callTool("noteMessage", { messageId: "m1", worldFirst: true });
  return { sess, v: sess.settleWorld({ messageId: "m1", worldFirst: true }) as { snapshotId: string } };
}

const lists = (mp: any): number => count(mp.systemPrompt) + count(mp.hardConstraints) + count(mp.showBrief?.text) + count(mp.worldBlock);

describe("TC-2.8 crit 1: one list of who is here", () => {
  for (const seed of [23, 41, 77]) {
    it(`seed ${seed}: with the block, the game context, hard constraints and Show Brief point at it; without it they each list who is here`, async () => {
      const { sess, v } = await turn(`s7-${seed}`, seed);
      const off = sess.getMomentPrompt({ moment: "social", worldFirst: true, brief: {} });
      const on = sess.getMomentPrompt({ moment: "social", worldFirst: true, snapshotId: v.snapshotId, brief: {} });
      expect(on.worldBlock).toContain(WORLD_BLOCK_HEADING);
      expect(lists(off), "before S7, or with no snapshot: the lists repeat").toBeGreaterThanOrEqual(2);
      expect(count(on.worldBlock), "the block lists who is here").toBe(1);
      expect(lists(on), "with the block: exactly one list").toBe(1);
      // each old block points at the block instead
      expect(on.systemPrompt).toContain("the THIS TURN block at the end of the prompt");
      if (on.hardConstraints) expect(on.hardConstraints).toContain("the ones the THIS TURN block (the last message) lists with the player");
      if (on.showBrief) {
        expect(on.showBrief.text).toContain("the THIS TURN block (the last message)");
        expect(on.showBrief.text).not.toMatch(/^In view:/m);
        expect(on.showBrief.text).not.toMatch(/^Turned in for the night:/m);
      }
      expect(on.systemPrompt).not.toContain("In view (each room you can SEE INTO");
      expect(on.systemPrompt).not.toContain("SINCE YOU SPOKE (engine truth");
    });
  }

  it("the HUD view never carries the narration-only mark", async () => {
    const { sess, v } = await turn("s7-hud", 23);
    sess.getMomentPrompt({ moment: "social", worldFirst: true, snapshotId: v.snapshotId, brief: {} });
    expect((sess.getGameState() as { worldBlockOn?: unknown }).worldBlockOn).toBeUndefined();
  });
});

describe("S7 wires the block's remaining fields", () => {
  /** The summon test's turn: the player in the living room, a houseguest next door in the lounge, everyone awake, no whole-house event open. Roles only. */
  async function summonTurn(seed: number, user: string) {
    const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
    const mcp = reg.resolver()("player", user);
    await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
    const sess = reg.sandboxFor(user).session as any;
    await mcp.callTool("noteMessage", { messageId: "warm" });
    await mcp.callTool("noteMessage", { messageId: "m1", worldFirst: true });
    sess.live.pending = undefined; sess.live.competition = undefined; sess.live.ceremony = undefined; sess.live.champagneCircle = undefined; sess.live.finished = false; sess.ceremonyBeat = null;
    const me = sess.house.player.id as string;
    const near = sess.house.npcs[0].id as string;
    const put = (id: string, room: string) => { sess.presence.set(id, room); sess.presenceBase?.set(id, room); };
    put(me, "living-room"); put(near, "lounge");
    sess.awakeNow = () => new Set(sess.house.npcs.map((n: any) => n.id));
    sess.talkAloneConsent = () => true;
    return { sess, near };
  }

  it("the answer to the player's call in this message rides the block (slice S9's answer, in the block's shape)", async () => {
    const { sess, near } = await summonTurn(52, "s7-summon");
    const r = sess.summonHouseguest({ id: near, messageId: "m1" });
    expect(r.outcome).toBe("comes");
    const v = sess.settleWorld({ messageId: "m1", worldFirst: true });
    const on = sess.getMomentPrompt({ moment: "social", worldFirst: true, snapshotId: v.snapshotId });
    const line = on.worldBlock.split("\n").find((l: string) => l.startsWith("Your call:"));
    expect(line, "the block says the call's outcome").toBeDefined();
    expect(line).toContain(`${sess.nameOf(near)} comes`);
    expect(line).toContain(r.cue);
  });

  it("no call in this message: no call line", async () => {
    const { sess } = await summonTurn(53, "s7-nosummon");
    const v = sess.settleWorld({ messageId: "m1", worldFirst: true });
    const on = sess.getMomentPrompt({ moment: "social", worldFirst: true, snapshotId: v.snapshotId });
    expect(on.worldBlock).not.toMatch(/^Your call:/m);
  });

  it("each present houseguest's doing-now (the brief's routine rule) rides the block, and the brief then leaves its own list out", async () => {
    const { sess, v } = await turn("s7-doing", 23);
    const facts = sess.turnFacts({ snapshotId: v.snapshotId });
    expect(facts.here.length).toBeGreaterThan(0);
    const id = facts.here[0];
    const room = facts.room;
    sess.live.playedGame = true;
    const part = sess.live.timeOfDay;
    sess.routinePicks.set(id, { source: "authored", slot: part, place: room, action: "folding laundry" });
    const on = sess.getMomentPrompt({ moment: "social", worldFirst: true, snapshotId: v.snapshotId, brief: {} });
    expect(on.worldBlock).toContain("folding laundry");
    if (on.showBrief) expect(on.showBrief.text).not.toContain("RIGHT NOW, what they are doing");
    const off = sess.getMomentPrompt({ moment: "social", worldFirst: true, brief: {} });
    if (off.showBrief) expect(off.showBrief.text).toContain("folding laundry"); // without the block the brief still says it
  });
});

describe("before the player's own entrance (premiere): outside the door, nobody is with the player", () => {
  it("the block says who is already inside, never \"with you\"", () => {
    const t = renderWorldBlock(buildWorldBlock({ snapshotId: "3:m1", room: "living-room", roomName: "the living room", playerInside: false, here: [{ id: "npc:1", name: "Houseguest One" }], asleep: [], moves: [] }));
    expect(t).toContain("outside the door of the living room");
    expect(t).toContain("Already inside the house (they have not seen you yet): Houseguest One");
    expect(t).not.toMatch(/^(Here with you|With you):/m);
  });
  it("the hard constraints keep the player-outside line even with the block on", async () => {
    const { sess, v } = await turn("s7-outside", 23);
    const view = sess.getMomentPrompt({ moment: "social", worldFirst: true, snapshotId: v.snapshotId }) && (sess.getGameState() as any);
    const outside = { ...view, worldBlockOn: true, premiere: { ...(view.premiere ?? {}), entrance: { stage: "entrances", playerInside: false } } };
    const hc = renderHardConstraints(outside);
    if (hc) {
      expect(hc).toContain("The player is OUTSIDE the front door");
      expect(hc).not.toContain("the ones the THIS TURN block");
    }
  });
});
