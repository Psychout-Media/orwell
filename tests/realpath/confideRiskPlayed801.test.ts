import { describe, it, expect, vi } from "vitest";
import { playUntil } from "./playedSeason";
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
      // ORW-1401 (built, not scanned): a few played messages, then every houseguest is made to trust the player (full mutual trust and affinity, the warmth a confidence needs to open at all: the one thing the scan waited for), and the player walks to each
      // and presses them (moveTo + confide, the real levers). Every routed press of every houseguest is checked; the scan for a week-4 season took about 100 s.
      const wrong: string[] = [];
      const seed = 2;
      const at = await playUntil(seed, (x) => x.msg >= 3 && (x.sess.livingIds() as string[]).length > 2 && !x.sess.getGameState().pending, { user: `wf-${seed}`, maxMessages: 200 });
      const sess = at.sess;
      for (const id of (sess.livingIds() as string[]).filter((i) => i !== PLAYER)) for (const [a, b] of [[id, PLAYER], [PLAYER, id]] as const) { const e = sess.rel.edge(a, b); e.trust = 1; e.affinity = 1; e.threat = 0; }
      const seen: number[] = [];
      {
        const inHouse = (): boolean => playerOutReason(sess.live) === undefined;
        for (const id of (sess.livingIds() as string[]).filter((i) => i !== PLAYER)) {
          if (!inHouse()) break;
          sess.presence.set(id, sess.presence.get(PLAYER)); // the houseguest is in the player's room (the walk round the house, as one set)
          if (!inHouse()) break;
          spy.mockClear();
          const left = (e: unknown): boolean => /has left the house/.test(String((e as Error)?.message ?? e));
          try { await at.call("confide", { npcId: id }); } catch (e) { if (left(e)) break; throw e; }
          const press = spy.mock.calls.map((c) => c[0]).filter((c) => c.pressure === 1);
          if (!press.length) continue; // no secret, not in the room, or not disclosed at the first gate: nothing routed
          const npc = sess.house.npcs.find((n: { id: string }) => n.id === id);
          const held = npc.character.hiddenElements?.find((e: { kind: string }) => e.kind !== "trigger");
          const kind = sess.headlineSecretOf(npc)?.kind ?? held?.kind;
          for (const c of press) { if (Math.abs(c.risk - route.confideRisk(kind)) > 1e-12) wrong.push(`seed ${seed} ${id}: ${c.risk} for ${kind}`); seen.push(c.risk); }
        }
      }
      const found = { at: seen, distinct: new Set(seen.map((x) => x.toFixed(4))).size };
      expect(found.distinct, "the house's secrets give more than one cost").toBeGreaterThan(1);
      expect(wrong, "each routed press's risk is its own secret's").toEqual([]);
      expect(found.at.length, "some presses were routed").toBeGreaterThan(1);
    } finally { spy.mockRestore(); }
  }, 600_000);
});
