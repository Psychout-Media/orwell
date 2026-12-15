import { describe, it, expect } from "vitest";
import { playMixGame } from "../support/houseMixDriver";
import { markerRows } from "../support/whatFired/player";
import { OUTWARD_EVENT_KEYS } from "../../src/services/VisibleStateService";

/**
 * ORW-821 slice 4 (proof): the night wind-down and the capped fight-to-bed are what-fired kinds, counted apart from the social-fatigue switch. A played season (nothing hidden written
 * by hand) shows a houseguest's day changing that night: a wind-down comes only from a houseguest the day loaded, and never from one with a light day. Nothing of it leaves for the player.
 * Roles only.
 */
type Any = any; // eslint-disable-line @typescript-eslint/no-explicit-any
const EASY = new Set(["bed-talk", "tell-stories", "game-of-cards", "comfort"]);
const LEAK = /windDown|fightToBed|wind-down|fight-to-bed|dayLoad|spentOf/;

describe("the wind-down is counted (ORW-821 slice 4)", () => {
  it("the what-fired rows: a marker adds a kind row, never an event; the fight-to-bed counts come from the engine's own tally", () => {
    const rows = markerRows([{ windDown: true }, {}, { windDown: true, feud: "recur" }], { fightToBed: { pulled: 3, capped: 2 } });
    expect(rows).toEqual({ "night-wind-down": 2, "feud-recur": 1, "fight-to-bed": 3, "fight-to-bed-capped": 2 });
    expect(markerRows([{}], {}), "nothing marked, no rows").toEqual({});
  });

  it("a played season: a heavy day makes that night wind down, a light day does not; nothing of it reaches the player", async () => {
    const loadedAt = new Set<string>(); // `${houseguest}@${in-game hour}` the night-time planner saw a load for them
    const unloadedAt = new Set<string>();
    let sess: Any;
    const leaks: string[] = [];
    const upOn = new Set<number>(); // the days the player stayed up that night (a few, not every night: the scripted house otherwise sleeps through)
    await playMixGame(1, 400, {
      advanceEvery: 6, stopAtWeek: 2,
      onStep: (s) => {
        if (sess) return;
        sess = s;
        const real = sess.spentOf.bind(sess); // observe only: the value the planner reads, returned unchanged
        sess.spentOf = (id: string): number => {
          const v = real(id);
          const tod = sess.live?.timeOfDay;
          if (tod === "night" || tod === "late-night") (v > 0 ? loadedAt : unloadedAt).add(`${id}@${sess.inGameAbsHour()}`);
          return v;
        };
      },
      onMessage: async (call, i) => {
        // the player stays up through the night with whoever is still about (as a person does on a late night), so the house's night is played, not slept through
        const NIGHT = ["evening", "night", "late-night"];
        const day = sess?.live?.dayNumber;
        let stayedUp = false;
        if (day !== undefined && !upOn.has(day) && upOn.size < 4 && NIGHT.includes(((await call("gameStatus", {})) as Any)?.timeOfDay)) {
          upOn.add(day);
          stayedUp = true;
          for (let b = 0; b < 40 && NIGHT.includes(((await call("gameStatus", {})) as Any)?.timeOfDay); b++) {
            const r = (await call("hangOut", { maxBeats: 2 })) as Any;
            if (r?.stopReason !== "event-due") continue;
            // the evening's event is due: let it happen (answering what it asks the way the driver does), then stay up after it
            const adv = (await call("advanceGame", {})) as Any;
            const p = adv?.pending, o = (j: number): string | undefined => p?.options?.[j]?.id;
            if (p?.kind === "ceremony-step") await call("advanceGame", {});
            else if (p) {
              try {
                await call("submitDecision", p.kind === "nominations" ? { kind: p.kind, choice: [o(0), o(1)] } : p.kind === "veto-decision" ? { kind: p.kind, use: false } : p.kind === "comp-intent" || p.kind === "comp-round" ? { kind: p.kind, intent: "compete" } : p.kind === "goodbye-message" ? { kind: p.kind, vote: "respectful" } : { kind: p.kind, vote: o(0) });
              } catch { await call("advanceGame", {}); }
            }
          }
        }
        if (i % 25 !== 0 && !stayedUp) return;
        for (const [tool, args] of [["getGameState", {}], ["getMomentPrompt", {}], ["getVisibleStateFor", {}]] as const) {
          const out = JSON.stringify(await call(tool, args as Record<string, unknown>));
          const m = out.match(LEAK);
          if (m) leaks.push(`${tool}: ${m[0]}`);
        }
      },
    });
    const events = sess.record.events() as Any[];
    const winds = events.filter((e) => e.windDown === true);
    const timed = winds.filter((e) => e.houseLife?.at !== undefined);
    console.log(`WIND-DOWN events=${winds.length} timed=${timed.length} loadedNightHours=${loadedAt.size} unloaded=${unloadedAt.size} fightToBed=${JSON.stringify(sess.live.fightToBed ?? null)}`);
    expect(winds.length, "the wind-down fires in a played season").toBeGreaterThan(0);
    expect(timed.length).toBeGreaterThan(0);
    for (const e of timed) {
      expect(loadedAt.has(`${e.initiator}@${e.houseLife.at}`), "a wind-down comes from a houseguest the day loaded, that hour").toBe(true);
      expect(EASY.has(e.houseLife.action), "it is easy company").toBe(true);
      expect(e.hidden || e.witnessSet.includes("player")).toBe(true);
    }
    expect(unloadedAt.size, "light nights were played too").toBeGreaterThan(0);
    // the count is the marker, read the way what-fired reads it
    expect(markerRows(events, sess.live)["night-wind-down"]).toBe(winds.length);
    const ftb = sess.live.fightToBed as { pulled: number; capped: number } | undefined;
    expect(ftb?.pulled, "a night fight moved a bedtime").toBeGreaterThan(0);
    expect(ftb?.capped, "a second fight the same night was held by the one-hour cap").toBeGreaterThan(0);
    // Vault-free: the marker and the counts stay inside
    expect(OUTWARD_EVENT_KEYS as readonly string[]).not.toContain("windDown");
    expect(leaks).toEqual([]);
  }, 900_000);
});
