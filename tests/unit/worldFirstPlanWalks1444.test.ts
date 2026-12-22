import { describe as describe0, it, expect, beforeEach } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";

/**
 * ORW-1444 (world first, item 2 of ORW-1381): a houseguest's PLAN WALK that would enter or leave the player's room while the picture is frozen goes through `engineMoveNpc`: the society's base map takes it at once,
 * the player-facing map holds it for the next settle, where it is voiced. Nothing writes the player-facing map directly while frozen. Also the acceptance of ORW-1381 items 2-4: an interleaved property (with a
 * message that does not opt in resetting the per-turn memory, and a reload), a save written with the setting off adds no key, and the public edge carries nothing of the held walk but the voiced arrival. Roles only.
 */
let MINUTE_MAP = true;
const describe = (name: string, f: () => void): void => { for (const on of [false, true]) describe0(`${name} [minute map ${on ? "on" : "off"}]`, () => { beforeEach(() => { MINUTE_MAP = on; }); f(); }); };
const open = (m: string) => ({ messageId: m, worldFirst: true });

async function start(seed: number, user: string) {
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  const sess = reg.sandboxFor(user).session as any;
  sess.setMinuteMapEnabled(MINUTE_MAP);
  return { mcp, sess };
}
function calm(sess: any): void {
  sess.live.premiereEntrance = undefined; sess.live.champagneCircle = undefined; sess.live.pending = undefined; sess.live.competition = undefined; sess.live.ceremony = undefined; sess.ceremonyBeat = null;
  sess.ceremonyHeld = null; for (const [id, room] of sess.presenceBase ?? []) if (sess.presence.has(id)) sess.presence.set(id, room);
}
const occupants = (sess: any): string[] => { const me = sess.house.player.id; const r = sess.presence.get(me); return sess.house.npcs.map((n: any) => n.id as string).filter((id: string) => sess.presence.get(id) === r).sort(); };

describe("plan walks while the picture is frozen", () => {
  it("never change who is in the player's room between two settles; they wait as plan-walk moves and the next settle voices them", async () => {
    if (!MINUTE_MAP) return; // the old per-tick re-seat (a test-only mode) moves the player-facing map in the tick's own weighted pass; the shipped setting is the minute map
    let waited = 0, applied = 0, checked = 0, exact = 0;
    for (const seed of [32, 35, 37, 41]) {
      const { mcp, sess } = await start(seed, `pw-${seed}`);
      await mcp.callTool("noteMessage", { messageId: "warm" });
      calm(sess); sess.live.playedGame = true;
      for (let i = 1; i <= 40; i++) {
        const board = occupants(sess);
        const queuedBefore = new Set(sess.deferredRoomMoves);
        await mcp.callTool("noteMessage", open(`m${i}`)); // the opted-in message's own tick runs here, behind the previous picture
        const plan = sess.deferredRoomMoves.filter((d: any) => d.cause.source === "plan-walk");
        waited += plan.length;
        for (const d of plan) expect(d.cause.category).toBeTruthy();
        // The walks THIS message queued: the society's base map took the walk at once, or (ORW-702: a later society re-seat of the same houseguest in the same tick) has moved them on since; it never still shows them where the walk started.
        for (const d of plan.filter((x: any) => !queuedBefore.has(x))) {
          const base = sess.presenceBase.get(d.id);
          checked++; if (base === d.to) exact++;
          expect(base === d.to || base !== d.from, "the society's base map has the walk at once (or the society has moved them on since)").toBe(true);
        }
        for (let k = 0; k < 3; k++) sess.presenceTick(); // more ticks behind the frozen picture
        if (i > 1) expect(occupants(sess), `seed ${seed} message ${i}: the player's room changed behind the picture`).toEqual(board); // nothing is frozen before the first settle
        const v = sess.settleWorld(open(`m${i}`));
        applied += v.deferredApplied;
      }
    }
    expect(checked, "walks queued by a message were checked").toBeGreaterThan(0);
    expect(exact, "most walks are in the base map exactly").toBeGreaterThan(checked / 2);
    expect(waited, "the generator really held planned walks").toBeGreaterThan(0);
    expect(applied).toBeGreaterThan(0);
  });

  it("a held plan walk reaches the public edge only as the voiced arrival or departure (no source, no goal, no vault word)", async () => {
    if (!MINUTE_MAP) return;
    const { mcp, sess } = await start(35, "pw-edge");
    await mcp.callTool("noteMessage", { messageId: "warm" });
    calm(sess); sess.live.playedGame = true;
    let seen = 0;
    for (let i = 1; i <= 30; i++) {
      await mcp.callTool("noteMessage", open(`m${i}`));
      const v = await mcp.callTool("settleWorld", open(`m${i}`)) as any;
      const facts = await mcp.callTool("turnFacts", { snapshotId: v.snapshotId });
      const wire = JSON.stringify([v, facts]);
      expect(wire).not.toMatch(/plan-walk|goalId|goalKind|vault|secret|presenceBase|routine-personality|"source"/i);
      seen += (facts as any).mustVoice.filter((m: any) => m.kind === "arrival" || m.kind === "departure").length;
    }
    expect(seen).toBeGreaterThan(0);
  });
});

describe("interleaved property: a message that does not opt in, a reload, ticks and settles", () => {
  it("the board matches the picture after every settle, the per-turn memory is gone after a non-opted message, and a reload continues the same step", async () => {
    const { mcp, sess } = await start(37, "pw-prop");
    await mcp.callTool("noteMessage", { messageId: "warm" });
    calm(sess); sess.live.playedGame = true;
    let n = 0;
    let r = 4242; const rnd = (k: number) => { r = (r * 1103515245 + 12345) & 0x7fffffff; return r % k; };
    let cur = sess;
    for (let i = 0; i < 120; i++) {
      const op = rnd(6);
      n++;
      if (op === 0) { // a message that does not opt in: the per-turn memory ends, the step counters stay
        const before = { minute: cur.lastStepAbsMinute, msgNo: cur.worldFirstMsgNo, touches: JSON.stringify(cur.playerRoomTouches) };
        await mcp.callTool("noteMessage", { messageId: `u${n}` });
        expect(cur.frozen).toBeNull(); expect(cur.deferredRoomMoves).toEqual([]); expect(cur.facts).toEqual([]);
        expect({ minute: cur.lastStepAbsMinute, msgNo: cur.worldFirstMsgNo, touches: JSON.stringify(cur.playerRoomTouches) }).toEqual(before);
      } else if (op === 1) { // a reload: the saved game continues the same step counters and the same waiting walks
        const save = JSON.parse(JSON.stringify(cur.snapshot()));
        const was = { minute: cur.lastStepAbsMinute, msgNo: cur.worldFirstMsgNo, touches: JSON.stringify(cur.playerRoomTouches), waiting: JSON.stringify(cur.deferredRoomMoves) };
        cur.restore(JSON.parse(JSON.stringify(save)));
        expect({ minute: cur.lastStepAbsMinute, msgNo: cur.worldFirstMsgNo, touches: JSON.stringify(cur.playerRoomTouches), waiting: JSON.stringify(cur.deferredRoomMoves) }).toEqual(was);
      } else if (op === 2) cur.presenceTick();
      else {
        await mcp.callTool("noteMessage", open(`o${n}`));
        const v = cur.settleWorld(open(`o${n}`));
        const f = cur.turnFacts({ snapshotId: v.snapshotId });
        const present = new Set<string>(cur.whereabouts().present.map((p: any) => p.id));
        if (cur.houseEventInSession() !== null) expect(new Set([...f.here, ...f.asleep])).toEqual(present);
        else expect(new Set(f.here)).toEqual(present);
        expect(new Set(f.mustVoice.filter((m: any) => m.kind !== "production").map((m: any) => m.id)).size).toBe(f.mustVoice.filter((m: any) => m.kind !== "production").length);
        if (MINUTE_MAP) { const board = occupants(cur); cur.presenceTick(); expect(occupants(cur)).toEqual(board); }
      }
    }
  });
});

describe0("a save written with the setting off", () => {
  const keys = (v: unknown, out = new Set<string>()): Set<string> => { if (Array.isArray(v)) v.forEach((x) => keys(x, out)); else if (v && typeof v === "object") for (const [k, x] of Object.entries(v)) { out.add(k); keys(x, out); } return out; };
  it("has no world-first key and no key a held plan walk would add, after play with ticks", async () => {
    const reg = composeRuntime({ clock: new FakeClock(), seed: 35 }).registry as GameSessionRegistry;
    const mcp = reg.resolver()("player", "pw-off");
    await mcp.callTool("createCharacter", { playerName: "The Player", seed: 35, archetype: "floater" });
    const sess = reg.sandboxFor("pw-off").session as any;
    calm(sess); sess.live.playedGame = true;
    for (let i = 1; i <= 40; i++) { await mcp.callTool("noteMessage", { messageId: `m${i}` }); if (i % 4 === 0) sess.presenceTick(); }
    const save = JSON.parse(JSON.stringify(sess.snapshot()));
    expect(save.worldFirst).toBeUndefined();
    const all = keys(save);
    for (const k of ["worldFirst", "deferredRoomMoves", "roomEvents", "shownHere", "frozen", "lastStepAbsMinute", "playerRoomTouches", "pendingProduction"]) expect(all.has(k), k).toBe(false);
    // and what the setting-off reload keeps is the same save, byte for byte
    sess.restore(JSON.parse(JSON.stringify(save)));
    expect(JSON.stringify(sess.snapshot())).toBe(JSON.stringify(save));
  });
});
