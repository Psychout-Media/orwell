import { describe, it, expect } from "vitest";
import { playedGame } from "../support/playedGame";
import type { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";

/**
 * ORW-1318 (found tracing why "RIGHT NOW" showed only in the afternoon): the Show Brief's routine lines came from a pick stored by the last house-life stretch (about every 1.5 game hours), so once the part of
 * day turned or the player walked to another room the stored pick no longer fit and the section went empty until the next stretch. REAL PATH: a played, seeded season; after each turn every houseguest is given
 * an authored routine (strength 1) for the CURRENT part of day and the player's CURRENT room, and the brief is read. Whenever an awake houseguest is in the room, the section must be there, in every part of day.
 * Roles only; the cast comes from a seed.
 */
type Priv = { live: { timeOfDay?: string; routines?: Record<string, unknown[]> }; house: { npcs: Array<{ id: string }> } };

describe("the Show Brief's RIGHT NOW section is there in every part of day (played)", () => {
  it("with an awake houseguest in the room and a routine for this part and room, the section is shown (morning, afternoon and evening alike)", () => {
    const g = playedGame({ seed: 5, user: "right-now-1318" });
    const s = g.s as GameSessionAdapter;
    const p = s as unknown as Priv;
    for (let i = 0; i < 400 && p.live.timeOfDay === undefined; i++) g.turn();
    const ids = p.house.npcs.map((n) => n.id);
    const seen: Record<string, { turns: number; shown: number }> = {};
    for (let turn = 0; turn < 300; turn++) {
      g.turn();
      const room = s.whereabouts()?.room, part = p.live.timeOfDay;
      const awake = (s as unknown as { awakeNow(): Set<string> | undefined }).awakeNow(), at = (s as unknown as { presence: Map<string, string> }).presence;
      if (!room || !part || !ids.some((i) => at.get(i) === room && (awake?.has(i) ?? true))) continue; // a whole-house gathering (a ceremony) seats people outside the room map: that is a scene, not routine texture
      for (const id of ids) p.live.routines = { ...(p.live.routines ?? {}), [id]: [{ slot: part, place: room, action: "stretching", company: "alone", strength: 1, source: "authored" }] };
      const c = (seen[part] ??= { turns: 0, shown: 0 });
      c.turns++;
      if (/RIGHT NOW, what they are doing/.test(s.getMomentPrompt({ brief: {} }).showBrief?.text ?? "")) c.shown++;
    }
    expect(Object.keys(seen).sort(), "the season played through more than the afternoon").toEqual(expect.arrayContaining(["afternoon", "evening", "morning"]));
    for (const [part, c] of Object.entries(seen)) expect(c.shown, `${part}: shown on ${c.shown} of ${c.turns} turns with an awake houseguest in the room`).toBe(c.turns);
  }, 240000);
});
