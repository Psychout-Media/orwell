import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { PLAYER } from "../../src/domain/ids";
import { HOH_ROOM } from "../../src/engine/hohRoom";

/**
 * ORW-1286 (TC-2.9 acceptance 5, R2-3): after a crown, the engine's public HOH-room events reach the narrator as world-block items on the next world-first settle: the room opened to the house and
 * the photos and letter are must-voice; a snub or a slip is optional detail. While the room stays open (HOH_ROOM.openHours) the block says so. With the HOH room off, nothing changes (byte-identical).
 */
async function crowned(seed: number, user: string, on: boolean, hostile = false) {
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  const sess = reg.sandboxFor(user).session as any;
  sess.setHohRoomEnabled(on);
  await mcp.callTool("noteMessage", { messageId: "warm" });
  await mcp.callTool("noteMessage", { messageId: "m1", worldFirst: true });
  sess.settleWorld({ messageId: "m1", worldFirst: true });
  const npcs: string[] = sess.livingIds().filter((i: string) => i !== PLAYER);
  const hoh = npcs[0]!;
  if (hostile) for (const id of npcs.slice(1)) { const e = sess.rel.edge(id, hoh); e.affinity = -0.25; e.threat = 0.7; }
  sess.recordHohRoom(hoh); // the crown (the beat commit's own call)
  const next = async (msg: string) => {
    await mcp.callTool("noteMessage", { messageId: msg, worldFirst: true });
    const v = sess.settleWorld({ messageId: msg, worldFirst: true });
    return sess.getMomentPrompt({ moment: "social", worldFirst: true, snapshotId: v.snapshotId }) as { worldBlock?: string; worldBlockItems?: { hohRoom?: { hoh: string; open: boolean; mustVoice: string[] } } };
  };
  return { sess, mcp, hoh, hohName: sess.nameOf(hoh) as string, next };
}

describe("ORW-1286 R2-3: the crown's HOH-room events in the world block", () => {
  it("the next settle hands over the open line and the letter as must-voice items, names the HOH, and says the room is open", async () => {
    const r = await crowned(5, "r23-a", true);
    const p = await r.next("m2");
    expect(p.worldBlock).toContain(`${r.hohName}'s room is opened to the whole house`);
    expect(p.worldBlock).toMatch(new RegExp(`${r.hohName}'s room is opened to the whole house[^;]*\\(must voice\\)`));
    expect(p.worldBlock).toMatch(/photos and letter[^;]*\(must voice\)/);
    expect(p.worldBlockItems?.hohRoom).toEqual({ hoh: r.hohName, open: true, mustVoice: ["open", "letter"] });
  }, 120_000);

  it("the lines are handed over once; the room stays open until its hours pass, then the block says nothing of it", async () => {
    const r = await crowned(5, "r23-b", true);
    await r.next("m2");
    const p3 = await r.next("m3");
    expect(p3.worldBlock).not.toContain("is opened to the whole house");
    expect(p3.worldBlock).toContain(`${r.hohName}'s HOH room is open to the house right now`);
    expect(p3.worldBlockItems?.hohRoom).toEqual({ hoh: r.hohName, open: true, mustVoice: [] });
    r.sess.live.nightDepth = (r.sess.live.nightDepth ?? 9) + HOH_ROOM.openHours + 1; // the room's hours pass
    const p4 = await r.next("m4");
    expect(p4.worldBlock ?? "").not.toContain("HOH room is open");
    expect(p4.worldBlockItems?.hohRoom).toBeUndefined();
  }, 120_000);

  it("snubs and slips are detail, never must-voice", async () => {
    let details = 0;
    for (const seed of [2, 5, 7]) {
      const r = await crowned(seed, `r23-c-${seed}`, true, true);
      const p = await r.next("m2");
      const prod = /Production this turn: (.*)/.exec(p.worldBlock ?? "")?.[1] ?? "";
      for (const part of prod.split("; ")) if (/did not come up|slipped in/.test(part)) { details++; expect(part).not.toContain("(must voice)"); }
      expect(p.worldBlockItems?.hohRoom?.mustVoice).not.toContain("detail");
    }
    expect(details).toBeGreaterThan(0);
  }, 240_000);

  it("the wall holds: no relationship number, mask, feeling or chance reaches the block or its items", async () => {
    const r = await crowned(5, "r23-d", true, true);
    const p = await r.next("m2");
    const surfaces = JSON.stringify(p.worldBlock) + JSON.stringify(p.worldBlockItems);
    expect(surfaces).not.toMatch(/acting|mask|feelingAgainst|affinity|threat|grudge|chance|\d\.\d/i);
  }, 120_000);

  it("a reload between the crown and the next settle keeps the lines (saved with the world-first memory)", async () => {
    const r = await crowned(5, "r23-e", true);
    const saved = JSON.parse(JSON.stringify(r.sess.snapshot()));
    expect(saved.worldFirst?.hohRoom?.pending?.length).toBeGreaterThan(0);
    expect(Object.keys(saved.live.hohRoom).sort()).toEqual(["done", "used"]);
  }, 120_000);

  it("HOH room off: the next prompt is byte-identical to a game with no crown at all", async () => {
    const off = await crowned(5, "r23-f", false);
    const pOff = await off.next("m2");
    expect(pOff.worldBlockItems?.hohRoom).toBeUndefined();
    expect(pOff.worldBlock ?? "").not.toMatch(/HOH room is open|opened to the whole house|photos and letter/);
    expect(off.sess.snapshot().worldFirst?.hohRoom).toBeUndefined();
    // the same game with no crown call at all gives the same prompt, byte for byte
    const reg = composeRuntime({ clock: new FakeClock(), seed: 5 }).registry as GameSessionRegistry;
    const mcp = reg.resolver()("player", "r23-f");
    await mcp.callTool("createCharacter", { playerName: "The Player", seed: 5, archetype: "floater" });
    const sess = reg.sandboxFor("r23-f").session as any;
    sess.setHohRoomEnabled(false);
    await mcp.callTool("noteMessage", { messageId: "warm" });
    await mcp.callTool("noteMessage", { messageId: "m1", worldFirst: true });
    sess.settleWorld({ messageId: "m1", worldFirst: true });
    await mcp.callTool("noteMessage", { messageId: "m2", worldFirst: true });
    const v = sess.settleWorld({ messageId: "m2", worldFirst: true });
    expect(JSON.stringify(sess.getMomentPrompt({ moment: "social", worldFirst: true, snapshotId: v.snapshotId }))).toBe(JSON.stringify(pOff));
    expect(JSON.stringify(sess.snapshot())).toBe(JSON.stringify(off.sess.snapshot()));
  }, 120_000);
});
