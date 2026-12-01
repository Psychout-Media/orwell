import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { HOUSE_ADJACENCY } from "../../src/domain/house";
import { FakeClock } from "../../src/adapters/time/FakeClock";

/**
 * World first, slice S5: with the setting off (no message opts in) a conversation partner and a private talk behave exactly as on the base. The fixture REACHES the code S5 touched: a tethered conversation with two
 * partners (the old tether pins them through the society ticks), then a one-to-one private talk (the lock holds the partner and keeps the others out), remembered favours and grudges (the movement tunables), a
 * routine with a hard slot for a partner (the S5 pull must not fire), and the overheard-lines step (the locked room). Nothing pins a digest of the export or of prompt text
 * (other branches change both): runs made in the same test run are compared with each other.
 */
async function start(seed: number, user: string) {
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "Wren Alder", seed, archetype: "floater" });
  const sb = reg.sandboxFor(user) as any;
  await mcp.callTool("noteMessage", { messageId: "warm" });
  await mcp.callTool("advanceGame", {});
  return { mcp, sess: sb.session as any, sb };
}

type Mode = "plain" | "absent" | "false" | "optin";
const optArgs = (m: Mode): { worldFirst?: boolean } => (m === "absent" || m === "plain" ? {} : { worldFirst: m === "optin" });
type Out = { exportJson: string; prompts: string[]; tethered: number; locked: number; pinReads: number; lockReads: number; lockedSeen: number };

/** `plain` never calls the settle or the minute step; `absent` / `false` call both without an opt-in; `optin` is the control. */
async function run(mode: Mode): Promise<Out> {
    const { mcp, sess, sb } = await start(52, "s5-off");
    sess.setNpcMemoryEnabled(true); sess.setNpcMemoryStandaloneEnabled(true);
    const me: string = sess.house.player.id;
    const ids: string[] = sess.livingIds().filter((i: string) => i !== me);
    sess.live.npcMemory = {};
    ids.slice(0, 6).forEach((holder, k) => { sess.live.npcMemory[holder] = { [ids[(k + 1) % ids.length]!]: [{ kind: "veto-saved", week: sess.live.week, severity: 1 }], [ids[(k + 2) % ids.length]!]: [{ kind: "deal-broken", week: sess.live.week, severity: 1 }] }; });
    expect(Math.abs(sess.memoryTiltFor(ids[1], ids[0]))).toBeGreaterThan(0.02); // a tilt is really exercised
    const [x, y] = ids as [string, string];
    const put = (id: string, room: string) => { sess.presence.set(id, room); sess.presenceBase?.set(id, room); };
    const prompts: string[] = [];
    let tethered = 0, locked = 0, pinReads = 0, lockReads = 0, lockedSeen = 0;
    const partnerIdsHere = sess.partnerIdsHere.bind(sess); sess.partnerIdsHere = (...a: unknown[]) => { pinReads++; return partnerIdsHere(...a); }; // does the partner pin ever read who the partners are?
    for (let i = 1; i <= 40; i++) {
      await mcp.callTool("noteMessage", { messageId: `m${i}`, ...optArgs(mode) });
      if (i === 5) { const here = sess.presence.get(me); put(x, here); put(y, here); sess.noteConversationPartners([x, y]); tethered = sess.tetheredIds().size; }
      if (i === 15) {
        const here = sess.presence.get(me);
        for (const id of ids) if (id !== x && sess.presence.get(id) === here) put(id, here === "backyard" ? "kitchen" : "backyard");
        put(x, here); sess.noteConversationPartners([x]); locked = sess.live.talkHold?.private ? 1 : 0;
        const rs = (sess.live.routines ??= {}); rs[x] = [...(rs[x] ?? []), { slot: "evening", place: "kitchen", action: "cook", company: "alone", strength: 0.99, source: "authored" }]; // a hard slot for the partner: only an opted-in step may act on it
      }
      if (sess.live.talkHold?.private) { lockedSeen++; if (sess.privateTalkRoom() !== undefined) lockReads++; } // while a private talk is open: does the session report a locked room?
      if (i % 4 === 0) sess.presenceTick();
      if (i % 3 === 0) { sess.live.nightDepth = (sess.live.nightDepth ?? 8) + 1; sess.houseLifeStretch(sb.engine.events, ids, i); } // the hourly house-life plan walk (the partner skip of S5 sits here)
      if (i >= 16 && i <= 30) { // a scene the player records in the private talk's room while a houseguest stands next door: the overhear step (the lock of S5 sits here)
        const here = sess.presence.get(me), ear = (HOUSE_ADJACENCY.get(here) as string[])[0]!;
        if (ids.length > 2 && sess.presence.get(ids[2]!) !== ear) { put(ids[2]!, ear); sess.sendOccupancy?.set(ids[2]!, ear); } // the listener next door, in the picture the scene is judged against too
        for (let k = 0; k < 6; k++) sb.commands.recordInteraction({ initiator: me, witnessSet: [me, x], content: `Wren Alder and ${x} talk over line ${i}.${k} of the plan` }); // 0.1 a scene to be overheard: enough scenes that some are
      }
      if (mode !== "plain" && i % 7 === 0) { sess.settleWorld({ messageId: `m${i}`, ...optArgs(mode) }); const stepped = sess.presenceStepForMinutes?.(90, 100 + i) ?? []; if (mode !== "optin") expect(stepped).toEqual([]); }
      if (i % 10 === 0) prompts.push(sess.getMomentPrompt({ moment: "social" }).systemPrompt);
    }
    return { pinReads, lockReads, lockedSeen, exportJson: JSON.stringify([sess.snapshot(), sb.engine.knowledge.serialize()]) /* the session export and the knowledge store (overheard lines land there) */, prompts, tethered, locked };
}

describe("world first off: partners and private talks move exactly as on the base", () => {
  it("a settle without opt-in and a refused minute step leave the export and the prompts the same as a run that never calls them (absent and explicit false alike)", async () => {
    const plain = await run("plain");
    expect(plain.tethered, "the conversation was tethered").toBeGreaterThan(0);
    expect(plain.locked, "the private talk was granted").toBe(1);
    for (const m of ["plain", "absent", "false"] as const) {
      const o = await run(m);
      expect(o.exportJson).toBe(plain.exportJson);
      expect(o.prompts).toEqual(plain.prompts);
      // the switch is inert WITHOUT the opt-in: neither the partner pin nor the private-talk lock is consulted or reported (mutation-proved: with either opt-in guard removed, these counts are not zero and this test fails)
      expect(o.pinReads, `${m}: the partner pin read nothing`).toBe(0);
      expect(o.lockedSeen, `${m}: a private talk was open`).toBeGreaterThan(0);
      expect(o.lockReads, `${m}: the lock reported no room`).toBe(0);
    }
  }, 240_000);

  it("control: a run that really opts in differs, so the comparison is not vacuous", async () => {
    const plain = await run("plain");
    const o = await run("optin");
    expect(o.exportJson === plain.exportJson && o.prompts.join("\n--\n") === plain.prompts.join("\n--\n")).toBe(false);
    expect(o.pinReads, "the pin is consulted when opted in, so the zero above is not vacuous").toBeGreaterThan(0);
    expect(o.lockReads, "the lock reports the room when opted in").toBeGreaterThan(0);
  }, 240_000);
});
