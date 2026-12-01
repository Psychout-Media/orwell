import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { assignRooms } from "../../src/engine/presence";
import { CUE_TABLE, MOVE_CATEGORIES, PUBLIC_KINDS, classifyMove, classifyPlan, cueFor, kindForSource, renderableCues } from "../../src/engine/roomEvents";
import { roomRef } from "../../src/engine/roomLabels";
import { HOUSE_ROOMS } from "../../src/domain/house";
import { endHeldNight } from "../support/heldNight";
import { SeededRandom } from "../../src/adapters/random/SeededRandom";

/**
 * World first, slice S3 (ORW-1247 / TC-2.5): every engine move carries a reason category and a PUBLIC cue chosen from a fixed table.
 * The hidden reason (agenda, deal, secret, score) stays in the engine and can never be expressed in a cue.
 */
async function start(seed: number, user: string) {
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "Wren Alder", seed, archetype: "floater" });
  const sb = reg.sandboxFor(user) as any;
  const sess = sb.session as any;
  return { mcp, sess, sb };
}

describe("the cue table (pure)", () => {
  const ref = (r: any) => roomRef(r, undefined);
  it("has one row per public kind and every cue is a render of the table", () => {
    expect([...PUBLIC_KINDS].sort()).toEqual(Object.keys(CUE_TABLE).sort());
    const closed = renderableCues(undefined);
    for (const k of PUBLIC_KINDS) for (const to of [...HOUSE_ROOMS, undefined]) expect(closed.has(cueFor(k, to, ref))).toBe(true);
  });
  it("one cue per public kind", () => {
    expect(cueFor("production", "diary-room", ref)).toBe("is called to the diary room");
    expect(cueFor("production", undefined, ref)).toBe("is called away by production");
    expect(cueFor("summoned", undefined, ref)).toBe("comes over when you call");
    expect(cueFor("approach", "living-room", ref)).toBe("comes over to you");
    expect(cueFor("bedtime", undefined, ref)).toBe("heads to bed");
    expect(cueFor("wake", undefined, ref)).toBe("gets up");
    expect(cueFor("routine", "kitchen", ref)).toBe("heads to the kitchen, as they do at this time of day");
    expect(cueFor("plain", "kitchen", ref)).toBe("heads to the kitchen");
    expect(cueFor("plain", undefined, ref)).toBe("heads out");
  });
  it("no cue carries a category name or a furtive tell", () => {
    const all = [...renderableCues(undefined)].join("|").toLowerCase();
    for (const c of MOVE_CATEGORIES) expect(all).not.toContain(c);
    for (const w of ["slips", "quieter", "scheme", "as usual", "goes when called"]) expect(all).not.toContain(w);
  });
  it("sources map to public kinds; a walk-out and an unknown source are plain", () => {
    expect(kindForSource("ceremony-gather")).toBe("production");
    expect(kindForSource("tour")).toBe("production");
    expect(kindForSource("approach")).toBe("approach");
    expect(kindForSource("walk-in")).toBe("plain");
    expect(kindForSource("whatever")).toBe("plain");
  });
  it("classifies the winning pull (category, log only)", () => {
    expect(classifyMove({ pull: { scheme: true } })).toBe("scheme");
    expect(classifyMove({ pull: { routine: true } })).toBe("routine-personality");
    expect(classifyMove({ crowded: true })).toBe("scarcity");
    expect(classifyMove({ production: true })).toBe("show-pacing");
    expect(classifyMove({})).toBe("routine-personality");
    expect(classifyMove({ pull: { scheme: true }, crowded: true })).toBe("scheme");
    expect(classifyPlan({ routine: "morning:kitchen:workout" })).toBe("routine-personality");
    expect(classifyPlan({ goalId: "g1" })).toBe("scheme");
    expect(classifyPlan({ drawn: true })).toBe("scheme");
    expect(classifyPlan({})).toBe("routine-personality");
  });
  it("scarcity needs a full room left for a much emptier one with no pull", () => {
    const occ = (n: number, there: number) => { const m = new Map<string, string>(); for (let i = 0; i < n; i++) m.set(`h${i}`, "kitchen"); for (let i = 0; i < there; i++) m.set(`t${i}`, "lounge"); return m as any; };
    let scarce = 0, total = 0;
    for (let seed = 1; seed <= 60; seed++) {
      const prev = occ(7, 0); const reasons = new Map();
      const out = assignRooms([...prev.keys()], prev, { rng: new SeededRandom(seed), affinity: () => 0.5, reasonsOut: reasons });
      for (const [id, r] of reasons) { total++; if (r === "scarcity") scarce++; expect(out.get(id)).not.toBe("kitchen"); }
    }
    expect(total).toBeGreaterThan(0);
    // a half-full house (4 in the room) never reads as scarce
    const prev4 = occ(4, 0); const r4 = new Map();
    for (let seed = 1; seed <= 60; seed++) assignRooms([...prev4.keys()], prev4, { rng: new SeededRandom(seed), affinity: () => 0.5, reasonsOut: r4 });
    expect([...r4.values()]).not.toContain("scarcity");
  });
});

describe("assignRooms reasonsOut", () => {
  const ids = ["a", "b", "c", "d", "e", "f"];
  const deps = (seed: number) => ({
    rng: new SeededRandom(seed), affinity: () => 0.5,
    intent: (id: string) => (id === "a" ? [{ target: "b", weight: 0.9 }] : id === "c" ? [{ target: "d", weight: 0.9, avoid: true }] : null),
  });
  it("gives the same placement with or without it, and a category for every mover", () => {
    for (let seed = 1; seed <= 40; seed++) {
      const prev = assignRooms(ids, null, deps(seed));
      const plain = assignRooms(ids, prev, deps(seed));
      const reasons = new Map();
      const withR = assignRooms(ids, prev, { ...deps(seed), reasonsOut: reasons });
      expect([...withR]).toEqual([...plain]);
      for (const id of ids) {
        const moved = prev.get(id) !== plain.get(id);
        expect(reasons.has(id), `${seed}:${id}`).toBe(moved);
        if (moved) expect(MOVE_CATEGORIES).toContain(reasons.get(id));
      }
    }
  });
  it("a mover chasing an agenda target is a scheme move", () => {
    let seen = 0;
    for (let seed = 1; seed <= 200 && seen < 3; seed++) {
      const prev = new Map([["a", "kitchen"], ["b", "living-room"], ["c", "kitchen"]] as const) as any;
      const reasons = new Map();
      const out = assignRooms(["a", "c"], prev, { rng: new SeededRandom(seed), affinity: () => 0, intent: (id: string) => (id === "a" ? [{ target: "b", weight: 0.9 }] : null), reasonsOut: reasons }, new Map([["b", "living-room"]]) as any);
      if (out.get("a") === "living-room") { seen++; expect(reasons.get("a")).toBe("scheme"); }
    }
    expect(seen).toBeGreaterThan(0);
  });
});

describe("moves in a world-first played game", () => {
  it("every move over three game days has a category and a public cue (TC-2.5 crit 1)", async () => {
    const { mcp, sess } = await start(11, "s3-days");
    await mcp.callTool("noteMessage", { messageId: "warm" });
    const me = sess.house.player.id as string;
    const last = new Map<string, string>(sess.presence);
    const unexplained: string[] = [];
    let changes = 0, played = 0;
    for (let i = 0; i < 864; i++) { // 864 five-minute messages = three game days
      await mcp.callTool("noteMessage", { messageId: `d${i}`, worldFirst: true });
      sess.settleWorld({ messageId: `d${i}`, worldFirst: true });
      for (const [id, room] of sess.presence as Map<string, string>) {
        if (id === me || last.get(id) === room) { last.set(id, room); continue; }
        changes++;
        const ev = [...sess.roomEventLog()].reverse().find((e: any) => e.id === id && e.to === room);
        if (!ev) unexplained.push(`${i}:${id}:${last.get(id)}->${room}`);
        last.set(id, room);
      }
      if (i % 24 === 23) { // a night or a ceremony is driven by messages that did not opt in (no record is promised for them): resync
        const adv = (await mcp.callTool("advanceGame", {})) as any; if (adv?.held) await endHeldNight((n, a) => mcp.callTool(n, a), "r-s3", undefined, { stopWhenDue: true }); if (adv?.pending) await mcp.callTool("advanceGame", {}).catch(() => undefined);
        for (const [id, room] of sess.presence as Map<string, string>) last.set(id, room);
      }
      played = i + 1;
    }
    expect(played).toBe(864);
    expect(changes).toBeGreaterThan(5);
    const log = sess.roomEventLog();
    expect(log.length).toBeGreaterThan(0);
    const closed = renderableCues(sess.live.houseTheme);
    for (const e of log) { expect(MOVE_CATEGORIES).toContain(e.category); expect(closed.has(e.cue), e.cue).toBe(true); }
    expect(unexplained).toEqual([]);
  }, 600_000);

  it("a routine move to its room at its time is routine-personality (TC-2.5 crit 2)", async () => {
    let found: { cat: string; cue: string; kind: string } | undefined;
    for (const seed of [11, 12, 13, 14, 15, 16]) {
      const { mcp, sess, sb } = await start(seed, `s3-routine-${seed}`);
      await mcp.callTool("noteMessage", { messageId: "warm" });
      await mcp.callTool("noteMessage", { messageId: "m1", worldFirst: true });
      const me = sess.house.player.id as string;
      const ids = sess.livingIds().filter((i: string) => i !== me) as string[];
      const holder = ids[0]!;
      for (const id of ids) sess.presence.set(id, "backyard");
      sess.presence.set(me, "living-room");
      sess.live.hoh = ids[1]; sess.live.nominees = [ids[2], ids[3]];
      const tod = sess.live.timeOfDay ?? "afternoon";
      sess.live.routines = { ...(sess.live.routines ?? {}), [holder]: [{ slot: tod, place: "kitchen", action: "work-out", company: "alone", strength: 1, source: "authored" }] };
      for (let i = 0; i < 12 && !sess.roomEventLog().some((e: any) => e.id === holder); i++) {
        sess.live.nightDepth = (sess.live.nightDepth ?? 8) + 1;
        sess.houseLifeStretch(sb.engine.events, ids, i);
      }
      const ev = sess.roomEventLog().find((e: any) => e.id === holder && e.to === "kitchen");
      if (ev) { found = { cat: ev.category, cue: ev.cue, kind: ev.kind }; break; }
    }
    expect(found, "a seed whose routine walked the holder to its room").toBeTruthy();
    expect(found!.cat).toBe("routine-personality");
    expect(found!.kind).toBe("plain"); // the player has not seen this routine, so the house cannot see it: a plain cue
  }, 120_000);

  it("a routine the player has seen on enough days is a routine cue", async () => {
    let kind: string | undefined;
    for (const seed of [11, 12, 13, 14, 15, 16]) {
      const { mcp, sess, sb } = await start(seed, `s3-known-${seed}`);
      await mcp.callTool("noteMessage", { messageId: "warm" });
      await mcp.callTool("noteMessage", { messageId: "m1", worldFirst: true });
      const me = sess.house.player.id as string;
      const ids = sess.livingIds().filter((i: string) => i !== me) as string[];
      const holder = ids[0]!;
      for (const id of ids) sess.presence.set(id, "backyard");
      sess.presence.set(me, "living-room");
      sess.live.hoh = ids[1]; sess.live.nominees = [ids[2], ids[3]];
      const tod = sess.live.timeOfDay ?? "afternoon";
      const r = { slot: tod, place: "kitchen", action: "work-out", company: "alone", strength: 1, source: "authored" };
      sess.live.routines = { ...(sess.live.routines ?? {}), [holder]: [r] };
      sess.live.routineSightings = { [holder]: { [`${tod}:kitchen:work-out`]: [1, 2, 3, 4] } };
      for (let i = 0; i < 12 && !sess.roomEventLog().some((e: any) => e.id === holder); i++) { sess.live.nightDepth = (sess.live.nightDepth ?? 8) + 1; sess.houseLifeStretch(sb.engine.events, ids, i); }
      const ev = sess.roomEventLog().find((e: any) => e.id === holder && e.to === "kitchen");
      if (ev) { kind = ev.kind; break; }
    }
    expect(kind).toBe("routine");
  }, 120_000);

  it("a scheme-driven move's cue holds no hidden field (TC-2.5 crit 3, the Vault wall)", async () => {
    const { mcp, sess } = await start(12, "s3-wall");
    await mcp.callTool("noteMessage", { messageId: "warm" });
    await mcp.callTool("noteMessage", { messageId: "m1", worldFirst: true });
    const [t1, t2] = sess.house.npcs.map((n: any) => n.id as string);
    const secrets = ["Bo Kestrel", "Juno Pike", "Tal Moss", "vote Ida Vance out", "deal:Bo-Juno", "edge 0.83"];
    // a scheme-driven mover whose agenda, deal and secret all carry recognisable strings
    sess.live.agendas = { ...(sess.live.agendas ?? {}), [t1]: { goal: "vote Ida Vance out", secret: "Bo Kestrel holds the deal Juno Pike made", edge: 0.83 } };
    const to = (sess.presence.get(t1) === "kitchen" ? "lounge" : "kitchen");
    const from = sess.presence.get(t1);
    sess.engineMoveNpc(t1, to, { category: "scheme", source: `deal:Bo-Juno target:${t2} edge 0.83 vote Ida Vance out` });
    const ev = sess.roomEventLog().find((e: any) => e.id === t1 && e.to === to);
    expect(ev, "the scheme move is recorded").toBeTruthy();
    expect(ev.category).toBe("scheme");
    expect(ev.from).toBe(from);
    const closed = renderableCues(sess.live.houseTheme);
    expect(closed.has(ev.cue)).toBe(true);
    const blob = JSON.stringify(sess.roomEventLog().map((e: any) => e.cue)).toLowerCase();
    for (const s of secrets) expect(blob).not.toContain(s.toLowerCase());
    expect(blob).not.toContain(String(t2).toLowerCase());
    expect(blob).not.toMatch(/\d\.\d/);
    expect(ev.kind).toBe("plain");
    for (const c of MOVE_CATEGORIES) expect(blob).not.toContain(c); // the category name never appears in a cue
    // the public departure line the narrator reads is built from the cue, not from the source label
    expect(Object.keys(ev).sort()).toEqual(["atMinute", "category", "cue", "from", "id", "kind", "msg", "to"]);
  });

  it("a scheme move and a plain wander between the same rooms read the same", async () => {
    const { mcp, sess } = await start(15, "s3-same");
    await mcp.callTool("noteMessage", { messageId: "warm" });
    await mcp.callTool("noteMessage", { messageId: "m1", worldFirst: true });
    const [a, b] = sess.house.npcs.map((n: any) => n.id as string);
    const me = sess.house.player.id as string;
    for (const to of ["kitchen", "lounge", "backyard"]) {
      sess.presence.set(a, "dining-room"); sess.presence.set(b, "dining-room");
      sess.engineMoveNpc(a, to, { category: "scheme", source: "x" });
      sess.engineMoveNpc(b, to, { category: "routine-personality", source: "y" });
      const log = sess.roomEventLog();
      const ca = [...log].reverse().find((e: any) => e.id === a && e.to === to);
      const cb = [...log].reverse().find((e: any) => e.id === b && e.to === to);
      expect(ca.cue).toBe(cb.cue);
      expect(ca.kind).toBe(cb.kind);
    }
    expect(sess.presence.get(me)).toBeTruthy();
  });

  it("a departure never takes a cue from an older turn", async () => {
    const { mcp, sess } = await start(16, "s3-stale");
    await mcp.callTool("noteMessage", { messageId: "warm" });
    await mcp.callTool("noteMessage", { messageId: "m1", worldFirst: true });
    const me = sess.house.player.id as string;
    const room = sess.presence.get(me);
    const t = sess.house.npcs[0].id as string;
    const to = (["kitchen", "living-room", "lounge"].find((r) => r !== room)) as string;
    sess.presence.set(t, room); sess.sendOccupancy = new Map(sess.presence);
    sess.engineMoveNpc(t, to, { category: "routine-personality", source: "test" }); // recorded on m1
    await mcp.callTool("noteMessage", { messageId: "m2", worldFirst: true }); // a later turn
    sess.presence.set(t, room); sess.sendOccupancy = new Map(sess.presence);
    sess.presence.set(t, to); // an unrecorded path moves them to the same room on m2
    const mine = sess.departuresFromRoom(me, room, sess.sendOccupancy).find((l: any) => l.id === t);
    expect(mine?.why).toBeUndefined();
  });

  it("a move with no valid category stays put and is counted", async () => {
    const { mcp, sess } = await start(13, "s3-refuse");
    await mcp.callTool("noteMessage", { messageId: "warm" });
    await mcp.callTool("noteMessage", { messageId: "m1", worldFirst: true });
    const t = sess.house.npcs[0].id as string;
    const from = sess.presence.get(t);
    const to = from === "kitchen" ? "lounge" : "kitchen";
    const ok = sess.engineMoveNpc(t, to, { category: "because", source: "x" });
    expect(ok).toBe(false);
    expect(sess.presence.get(t)).toBe(from);
    expect(sess.roomEventStats().refused).toBe(1);
  });

  it("a departure the player watched carries the public cue as its reason", async () => {
    const { mcp, sess } = await start(14, "s3-why");
    await mcp.callTool("noteMessage", { messageId: "warm" });
    await mcp.callTool("noteMessage", { messageId: "m1", worldFirst: true });
    const me = sess.house.player.id as string;
    const room = sess.presence.get(me);
    const t = sess.house.npcs[0].id as string;
    sess.presence.set(t, room); sess.sendOccupancy = new Map(sess.presence);
    const to = (["kitchen", "living-room", "lounge"].find((r) => r !== room)) as string;
    sess.engineMoveNpc(t, to, { category: "routine-personality", source: "test" });
    const left = sess.departuresFromRoom(me, room, sess.sendOccupancy);
    const mine = left.find((l: any) => l.id === t);
    expect(mine?.why).toBeTruthy();
    expect(renderableCues(sess.live.houseTheme).has(mine.why)).toBe(true);
  });
});

describe("world first off: moves leave no record and change nothing", () => {
  it("records nothing, and the run is the same with the opt-in absent or false (ORW-480: compared, not pinned, the #3632 way)", async () => {
    const runOff = async (user: string, opt: { worldFirst?: boolean }) => {
      const { mcp, sess } = await start(41, user);
      const prompts: string[] = [];
      for (let i = 1; i <= 40; i++) {
        await mcp.callTool("noteMessage", { messageId: `m${i}`, ...opt });
        if (i % 5 === 0) sess.presenceTick();
        if (i % 10 === 0) prompts.push(sess.getMomentPrompt({ moment: "social" }).systemPrompt);
      }
      return { log: sess.roomEventLog(), e: JSON.stringify(sess.snapshot()), p: prompts.join("\n--\n") };
    };
    const a = await runOff("s3-off", {});
    const b = await runOff("s3-off", { worldFirst: false });
    expect(a.log).toEqual([]);
    expect(b.log).toEqual([]);
    expect(b.e === a.e, "the engine export is the same with the opt-in absent or false").toBe(true);
    expect(b.p === a.p, "every assembled prompt is the same with the opt-in absent or false").toBe(true);
  }, 120_000);
});
