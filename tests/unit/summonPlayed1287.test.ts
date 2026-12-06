import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { HOUSE_ROOMS } from "../../src/domain/house";
import { roomRef } from "../../src/engine/roomLabels";
import { SUMMON_CUES, SUMMON_ARRIVAL_CUE } from "../../src/engine/summonRule";

/**
 * ORW-1287 (TC-2.10), the played sweep. Everything the unit file summonRule.test.ts pins is built by placing three houseguests by hand; this sweeps the REAL placement of a played game, through the player channel only:
 * for every houseguest not in the player's room, over several seeds and several turns (the houseguests really move, sleep or hold between turns), the engine's answer to a call obeys the rule: one of the three
 * outcomes, a cue from the fixed table, no room word in any cue, a room only inside a `lead` and only when the answer is not-coming, the same answer on a repeat call, and for someone out of sight every
 * not-coming carries the one noAnswer cue whatever the hidden reason. Roles only.
 */
const start = async (seed: number, user: string) => {
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  return { mcp, sess: reg.sandboxFor(user).session as any };
};
const ROOM_WORDS = HOUSE_ROOMS.flatMap((r) => [roomRef(r, undefined, true), roomRef(r, undefined, false)]);
const cues = new Set<string>([...Object.values(SUMMON_CUES), SUMMON_ARRIVAL_CUE]);

describe("ORW-1287 played: the game decides whether a called houseguest comes, and says only what the player could perceive", () => {
  it("over real placements and turns every answer keeps to the rule", async () => {
    const seen = { comes: 0, "on-the-way": 0, "not-coming": 0, lead: 0 };
    for (const seed of [11, 23, 37]) {
      const { mcp, sess } = await start(seed, `orw1287-${seed}`);
      await mcp.callTool("noteMessage", { messageId: "warm" });
      for (let t = 0; t < 14; t++) {
        const mid = `t${t}`;
        await mcp.callTool("noteMessage", { messageId: mid, worldFirst: true });
        const me = sess.house.player.id as string;
        const mine = sess.presence.get(me);
        const others = sess.house.npcs.map((n: any) => n.id as string).filter((id: string) => sess.presence.get(id) !== undefined && sess.presence.get(id) !== mine);
        if (others.length === 0) { await mcp.callTool("settleWorld", { messageId: mid, worldFirst: true }); continue; }
        const id = others[t % others.length]!;
        const first = (await mcp.callTool("summonHouseguest", { id, messageId: mid })) as any;
        if (first === null) { await mcp.callTool("settleWorld", { messageId: mid, worldFirst: true }); continue; } // the rule does not apply to this one (not in the house yet, an unknown seat)
        expect(["comes", "on-the-way", "not-coming"], `seed ${seed} turn ${t}`).toContain(first.outcome);
        expect(cues.has(first.cue), `seed ${seed} turn ${t}: cue ${first.cue} is from the fixed table`).toBe(true);
        for (const w of ROOM_WORDS) expect(first.cue.toLowerCase(), `a cue never names a room`).not.toContain(w.toLowerCase());
        if (first.lead) { expect(first.outcome, "a lead rides only a not-coming answer").toBe("not-coming"); seen.lead++; }
        const sightedVisible = first.cue === SUMMON_CUES.staysPut || first.cue === SUMMON_CUES.asleepInView;
        if (first.outcome === "not-coming" && !sightedVisible) expect(first.cue, "out of sight, every refusal reads the same").toBe(SUMMON_CUES.noAnswer);
        expect(await mcp.callTool("summonHouseguest", { id, messageId: mid }), "a repeat call answers the same").toEqual(first);
        (seen as any)[first.outcome]++;
        await mcp.callTool("settleWorld", { messageId: mid, worldFirst: true });
      }
    }
    expect(seen.comes + seen["on-the-way"] + seen["not-coming"], "the sweep made real calls").toBeGreaterThanOrEqual(3);
    console.log("[orw1287 sweep]", JSON.stringify(seen));
  }, 120_000);
});
