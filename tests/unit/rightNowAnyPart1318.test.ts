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
    const skipped = { asleep: 0, slipped: 0 };
    for (let turn = 0; turn < 300; turn++) {
      g.turn();
      const room = s.whereabouts()?.room, part = p.live.timeOfDay;
      const here = (s.whereabouts()?.present ?? []).filter((x) => !(x as { outOfEarshot?: boolean }).outOfEarshot); // awake, in the room and within earshot (the brief's own set)
      if (!room || !part || here.length === 0) continue; // a whole-house gathering (a ceremony) seats people outside the room map: that is a scene, not routine texture
      // The player is awake: a player who is asleep sees nothing, so the brief is meant to say nothing (routinePickNow).
      const sa = s as unknown as { awakeNow(): Set<string> | null; routinePickNow(id: string): { slot: string; place: string; source: string } | undefined };
      if (!(sa.awakeNow()?.has("player") ?? true)) { skipped.asleep++; continue; }
      // ADD a routine for this part and room, and lead the slot with it (never replace or remove: the save check forbids a houseguest's routines ever shrinking, sessionCore.routines).
      // The engine picks ONE routine per houseguest for the part of day: authored first, then the strongest, so an injected routine must outrank the ones it added on earlier turns in other rooms.
      for (const id of ids) {
        const mine = (p.live.routines?.[id] ?? []) as Array<{ slot: string; place: string; action: string; strength: number }>;
        const own = mine.find((r) => r.slot === part && r.place === room && r.action === "stretching");
        if (own) own.strength = 1_000_000 + turn;
        else p.live.routines = { ...(p.live.routines ?? {}), [id]: [...mine, { slot: part, place: room, action: "stretching", company: "alone", strength: 1_000_000 + turn, source: "authored" }] };
      }
      // The brief's precondition: an awake houseguest in earshot whose routine the ENGINE says is for this part and this room now (a habit it says has slipped on the block or at a low mood is never stated).
      if (!here.some((h) => { const pk = sa.routinePickNow(h.id); return pk !== undefined && pk.source === "authored" && pk.slot === part && pk.place === room; })) { skipped.slipped++; continue; }
      const c = (seen[part] ??= { turns: 0, shown: 0 });
      c.turns++;
      if (/RIGHT NOW, what they are doing/.test(s.getMomentPrompt({ brief: {} }).showBrief?.text ?? "")) c.shown++;
    }
    expect(Object.keys(seen).sort(), "the season played through more than the afternoon").toEqual(expect.arrayContaining(["afternoon", "evening", "morning"]));
    expect(Object.values(seen).reduce((n, c) => n + c.turns, 0), "non-vacuous: many turns met the precondition").toBeGreaterThan(60);
    for (const [part, c] of Object.entries(seen)) expect(c.shown, `${part}: shown on ${c.shown} of ${c.turns} turns with an awake houseguest whose routine is for this part and room (skipped: ${JSON.stringify(skipped)})`).toBe(c.turns);
  }, 240000);
});
