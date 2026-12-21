import { describe, it, expect } from "vitest";
import { COLD_WELCOME, coldWelcome, coldWelcomeRead } from "../../src/engine/coldWelcome";
import { currentReadOf } from "../../src/engine/relationships";
import { playMixGame } from "../support/houseMixDriver";
import { markerRows } from "../support/whatFired/player";

/**
 * ORW-1780 (Ryne 12-08, top-10 idea 6): a fresh grudge or betrayal turns a welcome cold. A holder's warm scenes with someone they hold a grievance against move their feelings less,
 * by the ONE grievance the engine keeps (ORW-607) and the holder's nature, fading as that grievance fades; exactly nothing changes with no grievance. Roles only.
 */
type Any = any; // eslint-disable-line @typescript-eslint/no-explicit-any
const LEAK = /coldWelcome|cold-welcome/i;

describe("the rule (pure)", () => {
  it("no grievance: the scene lands in full, for anyone", () => {
    expect(coldWelcome(0, false)).toBe(1);
    expect(coldWelcome(0, true)).toBe(1);
    expect(coldWelcome(Number.NaN, true), "a missing read is no grievance").toBe(1);
    expect(coldWelcome(-0.2, true)).toBe(1);
  });
  it("a gradient, not a switch: more grievance, colder; a grudge-keeper colder than a typical holder; never below the floor", () => {
    const steps = [0.05, 0.2, 0.4, 0.6, 0.8, 1];
    for (const keeper of [false, true]) {
      let prev = 1;
      for (const g of steps) { const s = coldWelcome(g, keeper); expect(s).toBeLessThan(prev); prev = s; }
    }
    for (const g of steps) expect(coldWelcome(g, true)).toBeLessThan(coldWelcome(g, false));
    expect(coldWelcome(1, true)).toBeGreaterThanOrEqual(COLD_WELCOME.floor);
    expect(coldWelcome(5, true)).toBe(coldWelcome(1, true));
    expect(coldWelcome(0.05, false), "a small grievance barely shows").toBeGreaterThan(0.95);
  });
});

describe("the read the narrator voices (0088 currentRead)", () => {
  const warm = { trust: 0.95, affinity: 0.95, threat: 0.1 };
  it("no grievance: the old read exactly", () => {
    expect(coldWelcomeRead(0, false)).toBe(1);
    expect(coldWelcomeRead(0.01, true), "a faded trace").toBe(1);
    expect(currentReadOf(warm, "neutral" as never, 0.5, undefined, 1)).toEqual(currentReadOf(warm, "neutral" as never, 0.5));
  });
  it("a fresh grudge (a caught lie, a broken deal: 0.35 and up) takes even a warm houseguest into a cool band; a grudge-keeper sooner and colder; an argument cools by a gradient, further for a keeper", () => {
    const word = (g: number, keeper: boolean) => currentReadOf(warm, "neutral" as never, 0.5, undefined, coldWelcomeRead(g, keeper)).toward;
    expect(word(0, false)).toBe("warm and open");
    for (const g of [0.36, 0.45]) expect(["guarded", "wary"]).toContain(word(g, false));
    expect(word(0.2, true), "a keeper is cold at a smaller grievance").toBe("wary");
    expect(["warm and open", "friendly"]).toContain(word(0.06, false));
    // An argument is a gradient, not a capped step: from full warmth a fresh one (0.1) drops a band; nearer a band edge it can drop two, a keeper's sooner.
    expect(word(0.1, true)).toBe("friendly");
    expect(["warm and open", "friendly"]).toContain(word(0.1, false));
    const near = { trust: 0.62, affinity: 0.62, threat: 0.1 }; // a read just inside "warm and open"
    const nearWord = (g: number, keeper: boolean) => currentReadOf(near, "neutral" as never, 0.5, undefined, coldWelcomeRead(g, keeper)).toward;
    expect(nearWord(0, false)).toBe("warm and open");
    expect(nearWord(0.1, false), "near a band edge the same argument can cross two").toBe("neutral");
    expect(nearWord(0.1, true), "a grudge-keeper's further still").toBe("neutral");
    expect(nearWord(0.15, true), "and a fresher one further again (three bands)").toBe("guarded");
    for (const g of [0.05, 0.1, 0.2, 0.3]) expect(coldWelcomeRead(g, true)).toBeLessThan(coldWelcomeRead(g, false));
  });
  it("the drift word is untouched (it reads the bond, not the carriage)", () => {
    expect(currentReadOf(warm, "neutral" as never, 0.5, 0.5, 0.2).drift).toBe(currentReadOf(warm, "neutral" as never, 0.5, 0.5).drift);
  });
});

describe("what-fired counts it", () => {
  it("the engine's own tally becomes two kind rows, never an event", () => {
    expect(markerRows([], { coldWelcome: { scenes: 7, toPlayer: 2 } })).toEqual({ "cold-welcome": 7, "cold-welcome-player": 2 });
    expect(markerRows([], {})).toEqual({});
  });
});

describe("a played season (ORW-1780)", () => {
  it("fresh grievances cool warm scenes in play, toward the player and between houseguests alike; switching it off folds them in full; nothing of it leaks", async () => {
    let sess: Any;
    const leaks: string[] = [];
    const acts = { bonding: 0, conflict: 0 };
    await playMixGame(3, 900, {
      advanceEvery: 6, stopAtWeek: 3,
      onStep: (s) => { sess ??= s; },
      onMessage: async (call, i) => {
        // the player keeps company with the house (their own acts): a friendly word with whoever is first in the room, every few messages
        // and now and then they pick a fight with someone (a grievance the player earned, nothing written by hand)
        if (i % 5 === 2) {
          const wa = (await call("whereabouts", {}).catch(() => null)) as { present?: Array<{ id: string }> } | null;
          const id = (wa?.present ?? []).map((x) => x.id).find((x) => x !== "player");
          const kind = i % 45 === 2 ? "conflict" : "bonding";
          if (id) { const r = (await call("recordInteraction", { initiator: "player", witnessSet: ["player", id], kind, content: kind === "conflict" ? "a sharp argument, voices raised" : "a long easy talk, warm and open" }).catch(() => null)); if (r) acts[kind]++; }
        }
        if (i % 40 !== 0) return;
        for (const tool of ["getGameState", "getMomentPrompt", "getVisibleStateFor"]) {
          const m = JSON.stringify(await call(tool, {})).match(LEAK);
          if (m) leaks.push(`${tool}: ${m[0]}`);
        }
      },
    });
    const cw = sess.live.coldWelcome as { scenes: number; toPlayer: number } | undefined;
    console.log(`COLD-WELCOME ${JSON.stringify(cw ?? null)} week=${sess.live.week} acts=${JSON.stringify(acts)}`);
    expect(cw?.scenes, "a fresh grievance cooled warm scenes in a played season").toBeGreaterThan(0);
    expect(cw!.toPlayer, "toward the player, after the player's own fights").toBeGreaterThan(0);
    expect(cw!.scenes - cw!.toPlayer, "between houseguests too (parity)").toBeGreaterThan(0);

    // On the state the season actually reached: the share a principal takes is below 1 exactly where the holder carries a grievance (at or above the faded-trace line), and with
    // the switch off there is no share at all (every scene folds in full). Read-only: the share is computed, nothing is folded, and the tally is restored after.
    sess.foldAtCommit();
    const store = sess.live.bonds as Record<string, unknown>;
    const ids = [sess.house.player.id, ...sess.house.npcs.map((n: Any) => n.id)].filter((id: string) => !sess.live.evictionOrder.includes(id));
    const tally = JSON.stringify(sess.live.coldWelcome);
    const share = sess.coldWelcomeShare(store);
    let cooled = 0, cooledToPlayer = 0, checked = 0;
    for (const h of ids) for (const o of ids) {
      if (h === o || h === sess.house.player.id) continue;
      const g = sess.grievanceOf(h, o) as number;
      const a = share(h, o, "bonding") as number;
      checked++;
      if (g >= COLD_WELCOME.minGrievance) { expect(a, `${h}->${o} holds a grievance`).toBeLessThan(1); cooled++; if (o === sess.house.player.id) cooledToPlayer++; }
      else expect(a).toBe(1);
      expect(share(h, o, "conflict"), "a fight is not a welcome: unchanged").toBe(1);
    }
    expect(share(sess.house.player.id, ids[1], "bonding"), "the player is never a holder").toBe(1);
    const ORDER = ["wary", "guarded", "neutral", "friendly", "warm and open"];
    let readCooler = 0;
    for (const h of ids) {
      if (h === sess.house.player.id) continue;
      const on = sess.npcVoice(h)?.currentRead?.toward as string | undefined;
      sess.setColdWelcomeEnabled(false);
      const off = sess.npcVoice(h)?.currentRead?.toward as string | undefined;
      sess.setColdWelcomeEnabled(true);
      if (!on || !off) continue;
      expect(ORDER.indexOf(on), `${h}: never warmer with it on`).toBeLessThanOrEqual(ORDER.indexOf(off));
      if (sess.grievanceOf(h, sess.house.player.id) < COLD_WELCOME.minGrievance) expect(on).toBe(off);
      if (ORDER.indexOf(on) < ORDER.indexOf(off)) readCooler++;
    }
    console.log(`COLD-WELCOME read cooler for ${readCooler} houseguests at the end`);
    sess.live.coldWelcome = JSON.parse(tally);
    sess.setColdWelcomeEnabled(false);
    expect(sess.coldWelcomeShare(store), "switched off: no share, the old fold").toBeUndefined();
    sess.setColdWelcomeEnabled(true);
    console.log(`COLD-WELCOME pairs checked=${checked} cooled=${cooled} toPlayer=${cooledToPlayer}`);
    expect(cooled).toBeGreaterThan(0);
    expect(cooledToPlayer, "a houseguest the player fought with is cooler to the player's next warm scene").toBeGreaterThan(0);
    expect(leaks).toEqual([]);
  }, 900_000);
});

describe("the fold (ORW-1780 review)", () => {
  it("the share cuts only the warmth a principal takes: never the repair, never a bystander's view", async () => {
    const { foldScene, emptyBond } = await import("../../src/engine/bondRecord");
    const start = () => ({ "a|b": { ...emptyBond(), resentment: 0.5, strain: 0.4, peakResentment: 0.5 }, "w|b": { ...emptyBond(), resentment: 0.5, peakResentment: 0.5 } } as Any);
    const full = start(), cold = start();
    foldScene(full, "bonding", ["a", "b"], { bystanders: ["w"] });
    foldScene(cold, "bonding", ["a", "b"], { bystanders: ["w"], warmFor: () => 0.5 });
    expect(cold["a|b"].warmth).toBeLessThan(full["a|b"].warmth);
    expect(cold["a|b"].resentment, "the repair is untouched").toBe(full["a|b"].resentment);
    expect(cold["a|b"].strain).toBe(full["a|b"].strain);
    expect(cold["w|b"], "a bystander's view is untouched").toEqual(full["w|b"]);
    const none = start();
    foldScene(none, "bonding", ["a", "b"], { bystanders: ["w"], warmFor: () => 1 });
    expect(none, "a share of 1 is the old fold").toEqual(full);
  });
});
