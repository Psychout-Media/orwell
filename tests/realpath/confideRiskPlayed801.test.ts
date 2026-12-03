import { describe, it, expect, vi } from "vitest";
import { playUntil, wfScan } from "./playedSeason";
import { firstSeedWhere } from "../support/firstSeedWhere";
import * as route from "../../src/engine/disclosureRoute";
import { PLAYER } from "../../src/domain/ids";
import { playerOutReason } from "../../src/engine/inHouse";

/**
 * ORW-801 (leftover of ORW-798) REAL PATH: the scripted talking player plays a season into week 4 (when bonds let houseguests open up), then walks to each houseguest and presses them (moveTo + confide, the real
 * levers). Every routed press is decided at the cost of telling that houseguest's own held secret carries (`confideRisk` of its kind), never one literal for everyone. Nothing set by hand.
 */
describe("a pressed confidence is routed at the cost of the secret it would tell (played)", () => {
  it("each routed press's risk is the pressed houseguest's own secret's, and the house's secrets give more than one value", async () => {
    const spy = vi.spyOn(route, "routeDisclosureFull");
    try {
      // ORW-1130: one toast a turn moved the played seasons and the old fixed season now evicts the player before week 4, so the season is picked: the first one where the player is still in the house then and the presses
      // route secrets of more than one cost. Every routed press of every season tried is checked (a wrong risk is kept and fails below, whichever season is picked).
      const wrong: string[] = [];
      const found = await firstSeedWhere(async (seed) => {
        const at = await playUntil(seed, (x) => (x.sess.live?.week ?? 0) >= 4 && !x.sess.getGameState().pending, { user: `wf-${seed}`, maxMessages: 2000 });
        const sess = at.sess;
        // ORW-1086: livingIds always lists the player; the player is in the house until evicted (or the season ends). The walk round the house moves the clock, so a week-4 eviction can also take
        // the player out part way: the presses made before it are checked, and no more are made.
        const inHouse = (): boolean => playerOutReason(sess.live) === undefined;
        if (!inHouse()) return undefined;
        const seen: number[] = [];
        for (const id of (sess.livingIds() as string[]).filter((i) => i !== PLAYER)) {
          if (!inHouse()) break;
          const room = sess.presence.get(id);
          // ORW-1364: the walk round the house moves the clock, and the engine can put the player out of the house a beat before `playerOutReason` reads it (an eviction rolling in on this move): the refusal
          // ends the walk like the check above does. Any other refusal is still a failure.
          const left = (e: unknown): boolean => /has left the house/.test(String((e as Error)?.message ?? e));
          try { if (room) await at.call("moveTo", { room }); } catch (e) { if (left(e)) break; throw e; }
          if (!inHouse()) break;
          spy.mockClear();
          try { await at.call("confide", { npcId: id }); } catch (e) { if (left(e)) break; throw e; }
          const press = spy.mock.calls.map((c) => c[0]).filter((c) => c.pressure === 1);
          if (!press.length) continue; // no secret, not in the room, or not disclosed at the first gate: nothing routed
          const npc = sess.house.npcs.find((n: { id: string }) => n.id === id);
          const held = npc.character.hiddenElements?.find((e: { kind: string }) => e.kind !== "trigger");
          const kind = sess.headlineSecretOf(npc)?.kind ?? held?.kind;
          for (const c of press) { if (Math.abs(c.risk - route.confideRisk(kind)) > 1e-12) wrong.push(`seed ${seed} ${id}: ${c.risk} for ${kind}`); seen.push(c.risk); }
        }
        return new Set(seen.map((x) => x.toFixed(4))).size > 1 ? seen : undefined;
      }, wfScan([2], "a played season with the player still in the house in week 4 whose presses route secrets of more than one cost"));
      expect(wrong, "each routed press's risk is its own secret's").toEqual([]);
      expect(found.at.length, "some presses were routed").toBeGreaterThan(1);
    } finally { spy.mockRestore(); }
  }, 600_000);
});
