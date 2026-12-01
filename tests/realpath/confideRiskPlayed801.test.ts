import { describe, it, expect, vi } from "vitest";
import { playUntil } from "./playedSeason";
import * as route from "../../src/engine/disclosureRoute";
import { PLAYER } from "../../src/domain/ids";

/**
 * ORW-801 (leftover of ORW-798) REAL PATH: the scripted talking player plays a season into week 4 (when bonds let houseguests open up), then walks to each houseguest and presses them (moveTo + confide, the real
 * levers). Every routed press is decided at the cost of telling that houseguest's own held secret carries (`confideRisk` of its kind), never one literal for everyone. Nothing set by hand.
 */
describe("a pressed confidence is routed at the cost of the secret it would tell (played)", () => {
  it("each routed press's risk is the pressed houseguest's own secret's, and the house's secrets give more than one value", async () => {
    const spy = vi.spyOn(route, "routeDisclosureFull");
    try {
      const at = await playUntil(2, (s) => (s.sess.live?.week ?? 0) >= 4 && !s.sess.getGameState().pending, { user: "wf-801", maxMessages: 2000 });
      const sess = at.sess;
      const seen: number[] = [];
      for (const id of (sess.livingIds() as string[]).filter((i) => i !== PLAYER)) {
        const room = sess.presence.get(id);
        if (room) await at.call("moveTo", { room });
        spy.mockClear();
        await at.call("confide", { npcId: id });
        const press = spy.mock.calls.map((c) => c[0]).filter((c) => c.pressure === 1);
        if (!press.length) continue; // no secret, not in the room, or not disclosed at the first gate: nothing routed
        const held = sess.house.npcs.find((n: { id: string }) => n.id === id).character.hiddenElements?.find((e: { kind: string }) => e.kind !== "trigger");
        const kind = sess.headlineSecretOf(sess.house.npcs.find((n: { id: string }) => n.id === id))?.kind ?? held?.kind;
        for (const c of press) { expect(c.risk, `${id}`).toBeCloseTo(route.confideRisk(kind), 12); seen.push(c.risk); }
      }
      expect(seen.length, "some presses were routed").toBeGreaterThan(0);
      expect(new Set(seen.map((x) => x.toFixed(4))).size, "the house's secrets do not all cost the same").toBeGreaterThan(1);
    } finally { spy.mockRestore(); }
  }, 600_000);
});
