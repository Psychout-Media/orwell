import { describe, it, expect } from "vitest";
import { createHash } from "node:crypto";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { assignRooms } from "../../src/engine/presence";
import { CUE_TABLE, MOVE_CATEGORIES, classifyMove, classifyPlan, cueFor, renderableCues } from "../../src/engine/roomEvents";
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
  it("has one entry per category and every cue is a render of the table", () => {
    expect([...MOVE_CATEGORIES].sort()).toEqual(Object.keys(CUE_TABLE).sort());
    const closed = renderableCues(undefined);
    for (const c of MOVE_CATEGORIES) for (const to of [...HOUSE_ROOMS, undefined]) for (const visible of [true, false]) {
      expect(closed.has(cueFor(c, visible ? to : undefined, (r) => roomRef(r, undefined)))).toBe(true);
    }
  });
  it("a scheme cue never names a destination, whether or not it is in view", () => {
    for (const to of HOUSE_ROOMS) expect(cueFor("scheme", to, (r) => roomRef(r, undefined))).toBe(cueFor("scheme", undefined, (r) => roomRef(r, undefined)));
  });
  it("classifies the winning pull", () => {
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
    let found: { cat: string; cue: string } | undefined;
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
      if (ev) { found = { cat: ev.category, cue: ev.cue }; break; }
    }
    expect(found, "a seed whose routine walked the holder to its room").toBeTruthy();
    expect(found!.cat).toBe("routine-personality");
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
    expect(ev.cue).not.toContain(sess.roomRefOf(to)); // a scheme move never names where
    // the public departure line the narrator reads is built from the cue, not from the source label
    expect(Object.keys(ev).sort()).toEqual(["atMinute", "category", "cue", "from", "id", "msg", "to"]);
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
  it("records nothing and keeps the fixed export and prompt digests", async () => {
    const { mcp, sess } = await start(41, "s3-off");
    const prompts: string[] = [];
    for (let i = 1; i <= 40; i++) {
      await mcp.callTool("noteMessage", { messageId: `m${i}` });
      if (i % 5 === 0) sess.presenceTick();
      if (i % 10 === 0) prompts.push(sess.getMomentPrompt({ moment: "social" }).systemPrompt);
    }
    expect(sess.roomEventLog()).toEqual([]);
    const h = (x: string) => createHash("sha256").update(x).digest("hex");
    expect({ e: h(JSON.stringify(sess.snapshot())), p: h(prompts.join("\n--\n")) }).toEqual({ e: "ccd9b64ec51f25029419b3f248954636df45cd12902c2288bd05b5135fde4177", p: "da69710d8d868456ced88ef0fc8095a57661dc98b6e244c7ec1b6701a898a504" });
  }, 120_000);
});
