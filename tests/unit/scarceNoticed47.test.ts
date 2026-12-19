import { describe, it, expect } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER } from "../../src/domain/ids";
import { ABSENCE, commonRoom, scarceBar } from "../../src/engine/absence";
import { areVisible, HOUSE_ROOMS } from "../../src/domain/house";
import { playMixGame } from "../support/houseMixDriver";

/** ORW-47 slice 1: somebody with a stake in the player notices the player has not been around, comes over about it, and cools a little if it runs into the night. Roles only. */
type Any = any; // eslint-disable-line @typescript-eslint/no-explicit-any

function game() {
  const s = new GameSessionRegistry().sandboxFor(`scarce-${Math.random()}`).session as GameSessionAdapter;
  s.createCharacter({ playerName: "The Player", seed: 7 });
  const x = s as unknown as Any;
  x.live.playedGame = true;
  const [ally, stranger] = s.livingIds().filter((id) => id !== PLAYER);
  x.rel.edge(ally, PLAYER).affinity = 0.9;
  x.rel.edge(stranger, PLAYER).affinity = 0.2;
  let hour = 100;
  x.inGameAbsHour = () => hour;
  x.awakeNow = () => undefined;
  x.houseEventInSession = () => undefined;
  const hours = (n: number, allyRoom: string, playerRoom = "storage-room") => {
    for (let i = 0; i < n; i++) { hour++; x.presence = new Map([[PLAYER, playerRoom], [ally, allyRoom], [stranger, "kitchen"]]); x.countAbsences([ally, stranger], playerRoom); }
  };
  const long = scarceBar(x.agendaCharacterOf(ally)?.archetype);
  return { x, ally: ally!, stranger: stranger!, hours, long };
}

describe("the player's absence is noticed (ORW-47)", () => {
  it("builds only for someone with a stake, out in the common rooms, and one shared room ends it", () => {
    const g = game();
    g.hours(g.long, "kitchen");
    expect(g.x.scarceNow(g.ally)).toBe(true);
    expect(g.x.scarceNow(g.stranger), "no stake, never noticed").toBe(false);
    g.hours(1, "storage-room");
    expect(g.x.scarceNow(g.ally)).toBe(false);
  });

  it("their own bedroom hours and the player's Diary Room hours do not count", () => {
    const g = game();
    g.hours(g.long * 2, "bedroom-a");
    expect(g.x.scarceNow(g.ally)).toBe(false);
    g.hours(g.long * 2, "kitchen", "diary-room");
    expect(g.x.scarceNow(g.ally)).toBe(false);
  });

  it("hours the player is in their eyeshot do not count", () => {
    const g = game();
    const seen = HOUSE_ROOMS.flatMap((a) => HOUSE_ROOMS.map((b) => [a, b] as const)).find(([a, b]) => commonRoom(a) && areVisible(a, b))!;
    g.hours(g.long * 2, seen[0], seen[1]);
    expect(g.x.scarceNow(g.ally)).toBe(false);
  });

  it("still missing at night cools them a little; not otherwise", () => {
    const g = game();
    const before = g.x.rel.edge(g.ally, PLAYER).affinity;
    g.x.scarceNight();
    expect(g.x.rel.edge(g.ally, PLAYER).affinity).toBe(before);
    g.hours(g.long, "kitchen");
    g.x.scarceNight();
    const after = g.x.rel.edge(g.ally, PLAYER).affinity;
    expect(after).toBeLessThan(before);
    expect(before - after).toBeLessThanOrEqual(Math.abs(ABSENCE.overnightAffinity) * 3);
  });

  it("somebody says the player has not been around, once a day, as a bare fact", () => {
    const g = game();
    const heard: Array<{ to: string; content: string }> = [];
    const knowledge = new Proxy({}, { get: (_t, k) => (...args: Any[]) => {
      if (typeof k === "string" && /seed|tell|surface|record/i.test(k)) heard.push({ to: String(args[0]), content: JSON.stringify(args) });
      return [];
    } });
    g.x.rel.edge(g.ally, g.stranger).affinity = 0.9;
    g.x.sayPlayerScarce(knowledge);
    expect(heard, "nobody is missing anyone yet").toHaveLength(0);
    g.hours(g.long, "kitchen");
    g.x.live.dayNumber = 3;
    g.x.sayPlayerScarce(knowledge);
    expect(g.x.live.scarce.toldDay).toBe(3);
    const first = heard.length;
    expect(heard.some((h) => h.content.includes("hasn't been around much")), "it travels to someone").toBe(true);
    g.x.sayPlayerScarce(knowledge);
    expect(heard.length, "once a day").toBe(first);
  });

  it("played seasons: somebody comes over about it", async () => {
    let visits = 0;
    // a rare visit: scan, do not pin seeds. ORW-1681: the seed that reaches it today (4) is tried first; seeds 1-3 were played and thrown away (about 50 s). Same twelve seeds, only the order moved.
    for (const seed of [4, 1, 2, 3, 5, 6, 7, 8, 9, 10, 11, 12]) {
      if (visits > 0) break;
      const seen = new Set<string>();
      await playMixGame(seed, 900, { advanceEvery: 6, stopAtWeek: 4,
        // the player befriends whoever is in the room for the first stretch (the real tool), then simply goes about the game
        onMessage: async (call, i) => {
          if (i > 200) { // then keeps out of everyone's way: whenever somebody is with them, off to another room
            const here = (await call("whereabouts", {}).catch(() => null)) as { present?: unknown[] } | null;
            if (here?.present?.length) await call("moveTo", { room: ["storage-room", "bathroom", "backyard", "dining-room", "hallway"][i % 5] }).catch(() => null);
            return;
          }
          if (i % 4 !== 1) return;
          const wa = (await call("whereabouts", {}).catch(() => null)) as { present?: Array<{ id: string }> } | null;
          const npc = (wa?.present ?? []).map((x) => x.id).find((id) => id !== PLAYER);
          if (npc) await call("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, npc], content: "a long easy talk, warm and open", kind: "bonding" }).catch(() => null);
        },
        onStep: (s) => { for (const [id, a] of Object.entries(((s as Any).live?.approachAsked ?? {}) as Record<string, { q: string }>)) if (a.q.startsWith("scarce|")) seen.add(`${id}|${a.q}`); } });
      visits += seen.size;
    }
    console.log(`SCARCE visits: ${visits}`);
    expect(visits).toBeGreaterThan(0);
  }, 900_000);
});
