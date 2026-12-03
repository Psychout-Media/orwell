import { describe, it, expect } from "vitest";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { FileSaveStore } from "../../src/adapters/engine/FileSaveStore";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { HOUSE_ADJACENCY } from "../../src/domain/house";
import { DIARY_RETURN_CUE, renderableCues } from "../../src/engine/roomEvents";

/**
 * World first S5, repairs after the independent review (ORW-1247): a production call of the conversation partner ends the talk and the tether and the return is an arrival; a partner taken by a gather carries
 * its exit flag and cue; the routine cue only for a habit the player has seen; a save without the world-first key gives fresh partner memory. Invented roles; fixtures built by state.
 */
const at = (day: number, hour: number): number => Math.round(((day - 1) * 24 + hour) * 60);
async function start(seed: number, user: string, dir?: string) {
  const rt = composeRuntime({ clock: new FakeClock(), seed, ...(dir ? { saveStore: new FileSaveStore(dir) } : {}) });
  const reg = rt.registry as GameSessionRegistry;
  let mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "Wren Alder", seed, archetype: "floater" });
  if (dir) { await mcp.callTool("noteMessage", { messageId: "warm" }); mcp = reg.resolver()("player", user); }
  return { mcp, sess: reg.sandboxFor(user).session as any };
}
function calm(sess: any): void {
  sess.live.premiereEntrance = undefined; sess.live.champagneCircle = undefined; sess.live.pending = undefined; sess.live.competition = undefined; sess.live.ceremony = undefined; sess.ceremonyBeat = null; sess.ceremonyHeld = null;
}
const put = (sess: any, id: string, room: string): void => { sess.presence.set(id, room); sess.presenceBase?.set(id, room); };
const routine = (slot: string, place: string, strength = 0.99) => ({ slot, place, action: "cook", company: "alone", strength, source: "authored" });
const withRoutines = (sess: any, id: string, rs: any[]): void => { const have = (sess.live.routines ??= {})[id] ?? []; sess.live.routines[id] = [...have, ...rs]; };

/** The player in the living room with ONE partner (a granted private talk: the lock), everyone else in the yard. */
async function aloneWith(seed: number, user: string, dir?: string) {
  const { mcp, sess } = await start(seed, user, dir);
  if (!dir) await mcp.callTool("noteMessage", { messageId: "warm" });
  await mcp.callTool("noteMessage", { messageId: "m1", worldFirst: true });
  calm(sess);
  const me = sess.house.player.id as string;
  const npcs = sess.house.npcs.map((n: any) => n.id as string);
  put(sess, me, "living-room");
  const a = npcs[0]!;
  for (const id of npcs) put(sess, id, id === a ? "living-room" : "backyard");
  for (const r of sess.live.routines?.[a] ?? []) r.strength = 0.2;
  sess.noteConversationPartners([a]);
  expect(sess.live.talkHold).toMatchObject({ npc: a, private: true });
  sess.settleWorld({ messageId: "m1", worldFirst: true });
  return { mcp, sess, me, a, npcs };
}
const callAway = (sess: any, who: string, hours = 1): void => { const abs = sess.inGameAbsHour() as number; sess.live.diaryCalls = { seen: [], byDay: {}, away: { who, since: abs, until: abs + hours, minutes: 20, moodBefore: 0.5, day: 1 } }; };
const facts = (sess: any, mcpId: string) => sess.turnFacts({ snapshotId: sess.settleWorld({ messageId: mcpId, worldFirst: true }).snapshotId });

describe("M1: production sends the partner away, the talk and the tether end, and the return is an arrival", () => {
  it("the reviewer's probe: the call ends the private talk; the return is a must-voice arrival with a public cue, said once", async () => {
    const { mcp, sess, a } = await aloneWith(61, "s5r-m1");
    sess.tetherMark([a]);
    callAway(sess, a);
    await mcp.callTool("noteMessage", { messageId: "m2", worldFirst: true });
    const f2 = facts(sess, "m2");
    expect(f2.mustVoice.find((m: any) => m.id === a)).toMatchObject({ kind: "departure", wasPartner: true });
    expect(sess.live.talkHold, "the private talk ended with the call").toBeUndefined();
    expect(sess.privateTalkRoom(), "nothing stays locked").toBeUndefined();
    expect(sess.convoTether.has(a), "the tether ended").toBe(false);
    sess.live.diaryCalls.away = undefined; // the call is over: they are back in the room
    await mcp.callTool("noteMessage", { messageId: "m3", worldFirst: true });
    const f3 = facts(sess, "m3");
    const back = f3.mustVoice.find((m: any) => m.id === a);
    expect(back, "the return is an item, nobody reappears silently").toMatchObject({ kind: "arrival", cue: DIARY_RETURN_CUE });
    expect(renderableCues(sess.live.houseTheme).has(back.cue)).toBe(true);
    expect(f3.here).toContain(a);
    expect([...sess.roomEventLog()].reverse().find((e: any) => e.id === a)).toMatchObject({ to: "living-room", cue: DIARY_RETURN_CUE });
    await mcp.callTool("noteMessage", { messageId: "m4", worldFirst: true });
    expect(facts(sess, "m4").mustVoice.filter((m: any) => m.id === a)).toEqual([]);
  }, 120_000);

  it("a save and reload while the partner is away: the return is still an arrival", async () => {
    const dir = mkdtempSync(join(tmpdir(), "orwell-s5r-"));
    const user = "s5r-reload";
    const { mcp, sess, a } = await aloneWith(62, user, dir);
    callAway(sess, a);
    await mcp.callTool("noteMessage", { messageId: "m2", worldFirst: true });
    await mcp.callTool("settleWorld", { messageId: "m2", worldFirst: true });
    expect(sess.live.talkHold).toBeUndefined();
    const rt = composeRuntime({ saveStore: new FileSaveStore(dir), clock: new FakeClock(), seed: 62 });
    const mcp2 = rt.registry.resolver()("player", user);
    const s2 = (rt.registry.sandboxFor(user) as any).session;
    expect([...s2.diaryAwayPartners], "the memory of who is away came back from the save").toEqual([a]);
    s2.live.diaryCalls.away = undefined;
    await mcp2.callTool("noteMessage", { messageId: "m3", worldFirst: true });
    const f = s2.turnFacts({ snapshotId: s2.settleWorld({ messageId: "m3", worldFirst: true }).snapshotId });
    expect(f.mustVoice.find((m: any) => m.id === a)).toMatchObject({ kind: "arrival", cue: DIARY_RETURN_CUE });
  }, 180_000);
});

describe("M2: a partner taken by a gather is flagged and carries its public cue", () => {
  it("a competition gather that takes the player and the partner out of the room", async () => {
    const { mcp, sess, a } = await aloneWith(63, "s5r-m2");
    await mcp.callTool("noteMessage", { messageId: "m2", worldFirst: true });
    sess.houseEventInSession = () => ({ kind: "hoh-competition" });
    const f = facts(sess, "m2");
    const item = f.mustVoice.find((m: any) => m.id === a);
    expect(item, "the partner's exit is an item").toMatchObject({ kind: "production", wasPartner: true });
    expect(renderableCues(sess.live.houseTheme).has(item.cue), "a render of the fixed table").toBe(true);
    expect(item.cue).toMatch(/called/);
  }, 120_000);
});

describe("M3: the routine cue only for a habit the player has seen", () => {
  const pullOnce = async (seed: number, user: string, days: number) => {
    const { mcp, sess, a } = await aloneWith(seed, user);
    const dest = (HOUSE_ADJACENCY.get("living-room") as string[]).find((r) => !r.startsWith("bedroom") && r !== "hoh-room" && r !== "diary-room" && r !== "backyard" && sess.roomAccessFor(r, a) === "open")!;
    const r = routine("evening", dest);
    withRoutines(sess, a, [r]);
    const key = `${r.slot}:${r.place}:${r.action}`;
    const seen = Array.from({ length: days }, (_, i) => i + 1);
    const { routineKey } = await import("../../src/engine/routineLife");
    (sess.live.routineSightings ??= {})[a] = days > 0 ? { [routineKey(r as any)]: seen } : {};
    void key;
    sess.tetherMark([a]);
    sess.lastStepAbsMinute = 15 * 60 + 50;
    await mcp.callTool("noteMessage", { messageId: "m2", worldFirst: true });
    const f = facts(sess, "m2");
    return { item: f.mustVoice.find((m: any) => m.id === a), sess, a, dest };
  };
  it("an unseen habit is never revealed by the cue: the plain cue", async () => {
    const { item, sess, a } = await pullOnce(64, "s5r-m3a", 0);
    expect(item).toMatchObject({ kind: "departure", wasPartner: true });
    expect(item.cue).toMatch(/^heads (out|to )/);
    expect(item.cue).not.toMatch(/as they do/);
    expect([...sess.roomEventLog()].reverse().find((e: any) => e.id === a)).toMatchObject({ kind: "plain" });
  }, 120_000);
  it("a habit seen on enough days keeps the routine cue (S3's own gate)", async () => {
    const { item } = await pullOnce(64, "s5r-m3b", 5);
    expect(item.cue).toMatch(/as they do at this time of day/);
  }, 120_000);
});

describe("M5: a save with no world-first key gives fresh partner memory, also on an adapter that was used", () => {
  it("restoring a plain save onto an adapter with partner memory resets every piece of it", async () => {
    const { mcp, sess, a } = await aloneWith(65, "s5r-m5");
    const plain = JSON.parse(JSON.stringify(sess.snapshot()));
    delete plain.worldFirst;
    sess.lastPartnerPullMinute = at(1, 16); sess.tetherMark([a]); sess.diaryAwayPartners.add(a); sess.playerTurnNo = 77;
    expect(sess.lastPartnerPullMinute).not.toBeNull();
    sess.restore(plain);
    expect(sess.lastPartnerPullMinute).toBeNull();
    expect(sess.convoTether.size).toBe(0);
    expect(sess.convoPartners).toBeNull();
    expect(sess.diaryAwayPartners.size).toBe(0);
    expect(sess.playerTurnNo).toBe(0);
    void mcp;
  }, 120_000);
});
