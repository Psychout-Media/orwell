import { describe, it, expect } from "vitest";
import { playUntil, wfScan } from "./playedSeason";
import { firstSeedWhere } from "../support/firstSeedWhere";
import { dodgeStakes } from "../../src/engine/dodging";
import { severityOf } from "../../src/engine/leverage";
import { PLAYER } from "../../src/domain/ids";

/**
 * ORW-802 (leftover of ORW-798) - the on-the-block term of a dodge's stakes, reached in a played game: the scripted talking player plays until the HOH has named nominees, then presses every other houseguest
 * (moveTo + confide, the real levers). A nominated houseguest who turns the press aside carries higher stakes than the same secret would off the block, and everyone else carries the off-block value.
 * Nothing is set by hand. Roles only.
 *
 * ORW-1645: which houseguests dodge is theirs, so the seasons are scanned with no hint until the sample holds a dodge on the block, one off it and one by a power holder (every season tried is
 * still judged); a season that never names nominees is skipped.
 */
describe("a dodger on the block reads higher stakes (played)", () => {
  it("every dodge recorded while someone is nominated is staked by their secret and by whether they are on the block", async () => {
    let nominated = 0, offBlock = 0, powerHolders = 0;
    await firstSeedWhere(async (seed, sandbox) => {
      const at = await playUntil(seed, (s) => (s.sess.live?.nominees?.length ?? 0) >= 2 && !s.sess.getGameState().pending, { user: sandbox, maxMessages: 1200 });
      const sess = at.sess;
      const block = new Set<string>(sess.live.nominees);
      const rows = () => sess.dodgeLog.length as number;
      const before = rows(); // ORW-1194: only the dodges this press loop records are judged against the state it presses in (an earlier premiere dodge was staked before its houseguest held power)
      for (const id of (sess.livingIds() as string[]).filter((i) => i !== PLAYER)) {
        const room = sess.presence.get(id);
        if (room) await at.call("moveTo", { room });
        await at.call("confide", { npcId: id });
      }
      expect(rows() - before, `seed ${seed}: pressing the house produced dodges`).toBeGreaterThan(0);
      for (const d of (sess.dodgeLog as Array<{ npc: string; stakes?: number; week: number }>).slice(before)) {
        const held = sess.house.npcs.find((n: { id: string }) => n.id === d.npc).character.hiddenElements?.find((e: { kind: string }) => e.kind !== "trigger");
        const on = block.has(d.npc);
        const power = sess.live.hoh === d.npc || sess.live.vetoHolder === d.npc; // ORW-802: a power holder's dodge carries +0.15
        expect(d.stakes).toBeCloseTo(dodgeStakes(severityOf(held?.kind), on, power), 10);
        if (power) powerHolders++;
        if (on) { nominated++; expect(d.stakes!).toBeGreaterThan(dodgeStakes(severityOf(held?.kind), false, power)); } else offBlock++;
      }
      return nominated > 0 && offBlock > 0 && powerHolders > 0 ? seed : undefined; // the sample so far holds every kind of dodge
    }, { ...wfScan([], "a sample of pressed houseguests with a dodge on the block, one off it and one by a power holder"), wide: { maxSeasons: 8, budgetMs: 1_200_000, reason: "the claim is on a sample of seasons: each season adds the dodges its press drew until every kind is seen (the old fixed sample was six seasons)" } });
    expect(nominated, "a nominated houseguest dodged a press").toBeGreaterThan(0);
    expect(offBlock, "a houseguest off the block dodged a press").toBeGreaterThan(0);
    expect(powerHolders, "the HOH or the veto holder dodged a press (ORW-802 power-holder term)").toBeGreaterThan(0);
  }, 1_800_000);
});
