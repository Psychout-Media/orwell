import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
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
  return { mcp, sess: sb.session as any };
}

type Mode = "plain" | "absent" | "false" | "optin";
const optArgs = (m: Mode): { worldFirst?: boolean } => (m === "absent" || m === "plain" ? {} : { worldFirst: m === "optin" });
type Out = { exportJson: string; prompts: string[]; tethered: number; locked: number };

/** `plain` never calls the settle or the minute step; `absent` / `false` call both without an opt-in; `optin` is the control. */
async function run(mode: Mode): Promise<Out> {
    const { mcp, sess } = await start(52, "s5-off");
    sess.setNpcMemoryEnabled(true); sess.setNpcMemoryStandaloneEnabled(true);
    const me: string = sess.house.player.id;
    const ids: string[] = sess.livingIds().filter((i: string) => i !== me);
    sess.live.npcMemory = {};
    ids.slice(0, 6).forEach((holder, k) => { sess.live.npcMemory[holder] = { [ids[(k + 1) % ids.length]!]: [{ kind: "veto-saved", week: sess.live.week, severity: 1 }], [ids[(k + 2) % ids.length]!]: [{ kind: "deal-broken", week: sess.live.week, severity: 1 }] }; });
    expect(Math.abs(sess.memoryTiltFor(ids[1], ids[0]))).toBeGreaterThan(0.02); // a tilt is really exercised
    const [x, y] = ids as [string, string];
    const put = (id: string, room: string) => { sess.presence.set(id, room); sess.presenceBase?.set(id, room); };
    const prompts: string[] = [];
    let tethered = 0, locked = 0;
    for (let i = 1; i <= 40; i++) {
      await mcp.callTool("noteMessage", { messageId: `m${i}`, ...optArgs(mode) });
      if (i === 5) { const here = sess.presence.get(me); put(x, here); put(y, here); sess.noteConversationPartners([x, y]); tethered = sess.tetheredIds().size; }
      if (i === 15) {
        const here = sess.presence.get(me);
        for (const id of ids) if (id !== x && sess.presence.get(id) === here) put(id, here === "backyard" ? "kitchen" : "backyard");
        put(x, here); sess.noteConversationPartners([x]); locked = sess.live.talkHold?.private ? 1 : 0;
        const rs = (sess.live.routines ??= {}); rs[x] = [...(rs[x] ?? []), { slot: "evening", place: "kitchen", action: "cook", company: "alone", strength: 0.99, source: "authored" }]; // a hard slot for the partner: only an opted-in step may act on it
      }
      if (i % 4 === 0) sess.presenceTick();
      if (mode !== "plain" && i % 7 === 0) { sess.settleWorld({ messageId: `m${i}`, ...optArgs(mode) }); const stepped = sess.presenceStepForMinutes?.(90, 100 + i) ?? []; if (mode !== "optin") expect(stepped).toEqual([]); }
      if (i % 10 === 0) prompts.push(sess.getMomentPrompt({ moment: "social" }).systemPrompt);
    }
    return { exportJson: JSON.stringify(sess.snapshot()), prompts, tethered, locked };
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
    }
  }, 240_000);

  it("control: a run that really opts in differs, so the comparison is not vacuous", async () => {
    const plain = await run("plain");
    const o = await run("optin");
    expect(o.exportJson === plain.exportJson && o.prompts.join("\n--\n") === plain.prompts.join("\n--\n")).toBe(false);
  }, 240_000);
});
