import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { HOUSE_ADJACENCY, WALKABLE_ROOMS, areAdjacent, areVisible, isPrivateRoom, type Room } from "../../src/domain/house";
import { PLAYER } from "../../src/domain/ids";
import type { EntityId } from "../../src/domain/ids";

/**
 * ORW-1604 (the rest of Ryne's 12-13 scope): (1) a change of subject mid-talk, (2) an ally counts blocs and high-trust bonds, (3) an asked-for private word takes its subject from the ask. Roles only; nothing the player sees carries a number or a reason.
 */
const ROOM: Room = "living-room";
const next = (HOUSE_ADJACENCY.get(ROOM) as Room[]).find((r) => r !== "diary-room" && !isPrivateRoom(r))!;
const unseen = (WALKABLE_ROOMS as readonly Room[]).find((r) => r !== ROOM && !areAdjacent(r, ROOM) && !areVisible(r, ROOM))!;
/** An open partner who likes everyone: left to their own wish (ORW-1523) they would NEVER ask anyone to go, so any ask below is the new rule's. */
const OPEN_PARTNER = { archetype: "social-butterfly", strategyStyle: "social" };
/** A closed partner: left to their own wish (ORW-1523) they WOULD ask anyone who walks in to go, so an ally not being asked is the new rule's. */
const CLOSED_PARTNER = { archetype: "villain", strategyStyle: "strategic" };
const INCURIOUS = { archetype: "peacemaker", strategyStyle: "loyal" };

/** The player alone with ONE houseguest (the partner), the walker next door, everyone else out of sight; a scene of `kind` is recorded through the player's channel. */
async function talk(seed: number, user: string, kind: string, about?: "walker", partnerSheet = OPEN_PARTNER) {
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "P", seed, archetype: "floater" });
  const sess = reg.sandboxFor(user).session as any;
  await mcp.callTool("noteMessage", { messageId: "warm" });
  sess.live.premiereEntrance = undefined; sess.live.champagneCircle = undefined; sess.live.pending = undefined; sess.live.competition = undefined; sess.ceremonyBeat = null; sess.ceremonyHeld = null;
  sess.live.playedGame = true;
  const npcs = sess.house.npcs.map((n: any) => n.id as string) as string[];
  const [partner, walker, third] = [npcs[0]!, npcs[1]!, npcs[2]!];
  const put = (id: string, room: Room): void => { sess.presence.set(id, room); sess.presenceBase?.set(id, room); };
  put(PLAYER, ROOM);
  for (const id of npcs) put(id, id === partner ? ROOM : id === walker ? next : unseen);
  sess.awakeNow = () => new Set([PLAYER, ...npcs]);
  sess.agendaCharacterOf = (id: string) => (id === partner ? partnerSheet : INCURIOUS);
  const likes: Record<string, number> = {};
  const threats: Record<string, number> = {};
  const real = sess.rel;
  sess.rel = new Proxy(real, { get: (t, k) => (k === "edge" ? (a: EntityId, b: EntityId) => ({ ...t.edge(a, b), affinity: likes[`${a}>${b}`] ?? 0.7, threat: threats[`${a}>${b}`] ?? 0.2 }) : typeof (t as any)[k] === "function" ? (t as any)[k].bind(t) : (t as any)[k]) });
  const record = async () => {
    const content = `a ${kind} talk`;
    await mcp.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, partner], content, kind, ...(about === "walker" ? { promise: { what: "keep it between us", subject: walker } } : {}) });
  };
  const walkIn = (): void => { expect(sess.recordHouseguestMove(walker, ROOM).status).toBe("moved"); };
  return { sess, mcp, partner, walker, third, likes, threats, record, walkIn };
}
const askedOf = (sess: any, id: string) => sess.talkAsked.find((x: any) => x.id === id);


const walkAndSweep = (t: Awaited<ReturnType<typeof talk>>, room: Room = ROOM): void => { expect(t.sess.recordHouseguestMove(t.walker, room).status).toBe("moved"); t.sess.talkWalkInSweep(); };

describe("the rest of ORW-1604", () => {
  it("(1) change of subject: the newest subject leads the talk, but anyone already named in this talk stays unwelcome until it ends; a new talk starts clean", async () => {
    const t = await talk(81, "wf-81", "strategy", "walker", CLOSED_PARTNER); // first about the walker
    t.sess.alliances.add("pact", t.partner, [t.partner, t.walker, t.third], 0); // both are the partner's allies: only being the subject keeps one out
    await t.record();
    expect(t.sess.live.talkHold.about).toEqual([t.walker]);
    await t.mcp.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, t.partner], content: "a strategy talk", kind: "strategy", promise: { what: "keep it between us", subject: t.third } });
    expect(t.sess.live.talkHold.about, "the newest leads; what was said stays said").toEqual([t.third, t.walker]);
    walkAndSweep(t); // the walker was named earlier in THIS talk: still asked to go
    expect(askedOf(t.sess, t.walker), "the earlier subject is still unwelcome").toBeDefined();
    const u = await talk(81, "wf-81-new", "strategy", "walker", CLOSED_PARTNER);
    u.sess.alliances.add("pact", u.partner, [u.partner, u.walker, u.third], 0);
    await u.record();
    await u.mcp.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, u.partner], content: "a strategy talk", kind: "strategy", promise: { what: "keep it between us", subject: u.walker === u.third ? u.partner : u.third } });
    // the new subject walking in is asked for a minute
    u.sess.recordHouseguestMove(u.third, ROOM);
    u.sess.talkWalkInSweep();
    expect(askedOf(u.sess, u.third), "the new subject is asked to go").toBeDefined();
    // the talk ends: the list goes with it, and the next talk starts clean
    t.sess.live.talkHold = undefined;
    await t.mcp.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, t.partner], content: "a strategy talk", kind: "strategy" });
    expect(t.sess.live.talkHold?.about, "a new talk starts with no subject").toBeUndefined();
  }, 120_000);

  it("(1) a scene that names no one leaves the subject as it was", async () => {
    const t = await talk(82, "wf-82", "strategy", "walker");
    await t.record();
    await t.mcp.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, t.partner], content: "a strategy talk", kind: "strategy" });
    expect(t.sess.live.talkHold.about).toEqual([t.walker]);
  }, 120_000);

  it("(2) a bloc-mate or a high-trust bond of the partner is an ally: drawn in, not asked; a lukewarm one is not drawn in", async () => {
    for (const how of ["bond", "bloc", "lukewarm"] as const) {
      const t = await talk(83, `wf-83-${how}`, "strategy", undefined, CLOSED_PARTNER);
      t.likes[`${t.walker}>${PLAYER}`] = 0.3; // not warm with the player either, so only the bond with the partner is in question
      if (how === "bond") t.likes[`${t.partner}>${t.walker}`] = 0.95; // the partner's own read of them: (trust + affinity) / 2 clears the alliance bar; the other way stays lukewarm, so no bloc
      if (how === "lukewarm") t.likes[`${t.partner}>${t.walker}`] = 0.3; // a closed partner who is cool on them: left to the old wish alone they would ask
      if (how === "bloc") { t.likes[`${t.partner}>${t.walker}`] = 0.95; t.likes[`${t.walker}>${t.partner}`] = 0.95; }
      await t.record();
      walkAndSweep(t);
      if (how === "lukewarm") expect(t.sess.live.talkHold.joined?.[t.walker]?.drawnIn, how).toBeUndefined(); // not drawn in (left to the partner's own wish, as before)
      else {
        expect(askedOf(t.sess, t.walker), how).toBeUndefined();
        expect(t.sess.live.talkHold.joined[t.walker], how).toMatchObject({ drawnIn: true });
      }
    }
  }, 120_000);

  it("(2) a houseguest who is warm with the player (high trust) is drawn in even with no named alliance; nothing the player sees carries why", async () => {
    const t = await talk(84, "wf-84", "strategy", undefined, CLOSED_PARTNER);
    t.likes[`${t.walker}>${PLAYER}`] = 0.95;
    await t.record();
    walkAndSweep(t);
    expect(t.sess.live.talkHold.joined[t.walker]).toMatchObject({ drawnIn: true });
    expect(JSON.stringify(t.sess.whereabouts().privateTalk)).not.toMatch(/trust|bloc|alliance|affinity|\d\.\d/);
  }, 120_000);

  it("(2) a high-trust bond never draws in the one the talk is about", async () => {
    const t = await talk(85, "wf-85", "strategy", "walker", CLOSED_PARTNER);
    t.likes[`${t.partner}>${t.walker}`] = 0.95;
    await t.record();
    walkAndSweep(t);
    expect(askedOf(t.sess, t.walker)).toBeDefined();
  }, 120_000);

  it("(3) an asked-for private word takes its subject from the ask: that one walking in is asked for a minute, an ally of the partner still", async () => {
    const t = await talk(86, "wf-86", "strategy", undefined, CLOSED_PARTNER);
    t.sess.alliances.add("pact", t.partner, [t.partner, t.walker], 0);
    const r = await t.mcp.callTool("askToTalkAlone", { npcId: t.partner, room: ROOM, about: [t.walker, PLAYER, t.partner, "npc:nobody"] });
    expect((r as any).outcome ?? JSON.stringify(r)).toMatch(/accepted/);
    expect(t.sess.live.talkHold).toMatchObject({ npc: t.partner, private: true, about: [t.walker] }); // never the player, the partner or a stranger id
    walkAndSweep(t, (r as any).room);
    expect(askedOf(t.sess, t.walker), "the one the ask named is asked for a minute").toBeDefined();
    expect(JSON.stringify(t.sess.whereabouts())).not.toMatch(/"about"/);
  }, 120_000);

  it("(3) an ask that names no one makes a talk with no subject, as before; a malformed `about` is refused at the boundary", async () => {
    const t = await talk(87, "wf-87", "strategy", undefined, CLOSED_PARTNER);
    t.sess.alliances.add("pact", t.partner, [t.partner, t.walker], 0);
    const r = await t.mcp.callTool("askToTalkAlone", { npcId: t.partner, room: ROOM });
    expect(t.sess.live.talkHold.about).toBeUndefined();
    walkAndSweep(t, (r as any).room);
    expect(t.sess.live.talkHold.joined[t.walker]).toMatchObject({ drawnIn: true });
    await expect(t.mcp.callTool("askToTalkAlone", { npcId: t.partner, about: "x" })).rejects.toThrow(/about/);
  }, 120_000);
});
