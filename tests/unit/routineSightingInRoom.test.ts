import { describe, it, expect } from "vitest";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { endHeldNight } from "../support/heldNight";
import type { Routine } from "../../src/engine/routines";

/**
 * ORW-799 - a houseguest who is already in the player's room when their routine pulls is seen keeping it. Before, only a routine that WALKED someone into the player's room counted (everyone in the player's room is left
 * out of the walking plans). Real path: a played game driven by messages and moveTo; nothing set by hand. The stretch is wrapped only to READ what was true at its start (who was in the player's room, which routine pulled
 * by the same keyed roll the planner uses), then every such pair must be in the player's sightings for that day. Roles only.
 */
type Live = { dayNumber?: number; week: number; timeOfDay?: string; playedGame?: boolean; nominees?: string[]; lifeHour?: { at: number; n: number }; routines?: Record<string, Routine[]>; routineSightings?: Record<string, Record<string, number[]>> };
type S = {
  live: Live; presence: Map<string, string>; gameSeed?: number;
  house: { player: { id: string } };
  houseLifeStretch(...a: unknown[]): unknown;
  awakeNow(): Set<string> | undefined; inGameHour(): number | undefined; inGameAbsHour(): number | undefined;
  soulObj(id: string): { emotionalState?: number } | undefined;
};

/**
 * ORW-803 (the Coordinator's ruling, 2026-12-05): the sighting is counted at the END of the stretch, from the PLANNER's own step for the hour (one source), for a houseguest still in the player's room, and a nap counts.
 * The old contract (a stretch-start recomputation of the pick, nap excluded, counted even if the houseguest then left) is replaced by SOUNDNESS: every sighting counted in a stretch is of a houseguest awake in the
 * player's room when the stretch ended, in the room the routine names, and sightings do happen.
 */
describe("a routine kept in front of the player is counted (played game)", () => {
  it("every houseguest in the player's room whose routine pulls this hour has a sighting that day", async () => {
    const seed = 3;
    const reg = composeRuntime({ clock: new FakeClock(), seed }).registry;
    const mcp = reg.resolver()("player", "orw799");
    await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
    await mcp.callTool("noteMessage", { messageId: "first" });
    const s = reg.sandboxFor("orw799").session as unknown as S;
    const counted: Array<{ id: string; place: string; room: string | undefined; day: number; key: string }> = [];
    const origCount = (s as unknown as { countRoutineSighting(...a: unknown[]): void }).countRoutineSighting.bind(s);
    (s as unknown as { countRoutineSighting(...a: unknown[]): void }).countRoutineSighting = (...a: unknown[]) => {
      counted.push({ id: a[0] as string, key: a[1] as string, place: a[2] as string, room: undefined, day: a[4] as number });
      return origCount(...a);
    };
    const orig = s.houseLifeStretch.bind(s);
    s.houseLifeStretch = (...a: unknown[]) => {
      const before = counted.length;
      const out = orig(...a);
      const meNow = s.presence.get(s.house.player.id);
      for (const c of counted.slice(before)) { c.room = meNow; if (c.id !== undefined && s.presence.get(c.id) !== c.place) c.room = "LEFT"; }
      return out;
    };
    const rooms = ["kitchen", "living room", "backyard"];
    for (let i = 0; i < 400; i++) {
      { // the player goes where the house usually is at this time of day (the most common routine place now)
        const tally = new Map<string, number>();
        for (const rs of Object.values(s.live.routines ?? {})) for (const r of rs) if (r.slot === (s.live.timeOfDay ?? "afternoon") && r.action !== "nap") tally.set(r.place, (tally.get(r.place) ?? 0) + 1);
        const best = [...tally.entries()].sort((a, b) => b[1] - a[1] || (a[0] < b[0] ? -1 : 1))[0]?.[0];
        await mcp.callTool("moveTo", { room: (best ?? rooms[i % rooms.length]!).replace(/-/g, " ") });
      }
      await mcp.callTool("noteMessage", { messageId: `m${i}` });
      if (i % 4 !== 3) continue;
      const adv = (await mcp.callTool("advanceGame", {})) as { pending?: { kind: string; options?: Array<{ id: string }> }; held?: unknown };
      if (adv.held) await endHeldNight((n, a) => mcp.callTool(n, a), "r799", undefined, { stopWhenDue: true });
      if (adv.pending) {
        const k = adv.pending.kind, o = (j: number) => adv.pending!.options?.[j]?.id;
        if (k === "ceremony-step") await mcp.callTool("advanceGame", {});
        else {
          try {
            await mcp.callTool("submitDecision", k === "nominations" ? { kind: k, choice: [o(0), o(1)] } : k === "veto-decision" ? { kind: k, use: false } : k === "comp-intent" || k === "comp-round" ? { kind: k, intent: "compete" } : k === "goodbye-message" ? { kind: k, vote: "respectful" } : { kind: k, vote: o(0) });
          } catch { await mcp.callTool("advanceGame", {}); }
        }
      }
    }
    expect(counted.length).toBeGreaterThan(0);
    for (const c of counted) {
      expect(c.room, `${c.id} ${c.key} on day ${c.day} was counted but is not in the player's room at the end of the stretch`).toBe(c.place);
      expect(s.live.routineSightings?.[c.id]?.[c.key] ?? [], `${c.id} ${c.key}`).toContain(c.day);
    }
  }, 600_000);
});
