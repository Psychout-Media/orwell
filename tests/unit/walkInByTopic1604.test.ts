import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { HOUSE_ADJACENCY, WALKABLE_ROOMS, areAdjacent, areVisible, isPrivateRoom, type Room } from "../../src/domain/house";
import { PLAYER } from "../../src/domain/ids";
import type { EntityId } from "../../src/domain/ids";
import { walkInTake } from "../../src/engine/talkWalkIn";
import { renderGameContext } from "../../src/engine/momentPrompts";
import { buildWorldBlock, renderWorldBlock } from "../../src/engine/worldBlock";

/**
 * ORW-1604 slice 2 (Ryne, live play): in a mundane talk a walk-in simply joins; in a private strategy, deal or secret talk an ally is drawn in, while a rival, an outsider or the one the talk is about is asked for a minute
 * by the houseguest in the talk. Decided from the record the engine already holds; nothing the player sees carries a number or the reason. Roles only.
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

describe("the pure rule", () => {
  const base = { isTarget: false, allyOfPartner: false, allyOfPlayer: false, partnerThreat: 0.2, partnerAffinity: 0.6, partnerAgainst: false, outsider: false };
  it("a mundane talk welcomes anyone, even a rival or the one it is about", () => {
    expect(walkInTake({ ...base, topic: "bonding", isTarget: true, partnerThreat: 0.9, partnerAffinity: 0.05, outsider: true })).toBe("welcome");
  });
  it("a private talk: an ally is drawn in, a rival, an outsider or the target is deflected, anyone else is left to the partner", () => {
    expect(walkInTake({ ...base, topic: "strategy", allyOfPartner: true })).toBe("welcome");
    expect(walkInTake({ ...base, allyOfPlayer: true })).toBe("welcome"); // an ask-made talk reads as strategy
    expect(walkInTake({ ...base, topic: "alliance", partnerThreat: 0.8 })).toBe("deflect");
    expect(walkInTake({ ...base, topic: "gossip", partnerAffinity: 0.1, allyOfPlayer: true })).toBe("deflect"); // the partner's rival, even if the player's ally
    expect(walkInTake({ ...base, topic: "strategy", outsider: true })).toBe("deflect");
    expect(walkInTake({ ...base, topic: "strategy", isTarget: true, allyOfPartner: true })).toBe("deflect");
    expect(walkInTake({ ...base, topic: "strategy" })).toBe("open");
  });
  it("an ally the partner is working to get out is not drawn in; an ally the partner merely fears or cools on still is", () => {
    expect(walkInTake({ ...base, topic: "strategy", allyOfPartner: true, partnerAgainst: true })).toBe("deflect");
    expect(walkInTake({ ...base, topic: "strategy", allyOfPartner: true, partnerThreat: 0.9 })).toBe("welcome");
    expect(walkInTake({ ...base, topic: "strategy", allyOfPartner: true, partnerAffinity: 0.1 })).toBe("welcome");
  });
});

describe("a walk-in by what the talk is (ORW-1604)", () => {
  it("(a) a mundane talk: an ally, a rival and a stranger who walk in all simply join; nobody is asked for a minute, and it is no private talk", async () => {
    for (const who of ["ally", "rival", "stranger"] as const) {
      const t = await talk(71, `w1604-mundane-${who}`, "bonding");
      if (who === "ally") t.sess.alliances.add("pact", t.partner, [t.partner, t.walker], 0);
      if (who === "rival") { t.likes[`${t.partner}>${t.walker}`] = 0.05; t.threats[`${t.partner}>${t.walker}`] = 0.9; }
      await t.record();
      expect(t.sess.live.talkHold?.private, who).not.toBe(true);
      t.walkIn();
      for (let i = 0; i < 3; i++) t.sess.talkWalkInSweep();
      expect(t.sess.talkAsked.length, who).toBe(0);
      expect(t.sess.presence.get(t.walker), who).toBe(ROOM);
      expect(t.sess.whereabouts()?.privateTalk, who).toBeUndefined();
    }
  }, 120_000);

  it("(b) a strategy talk: an ally of the partner, or of the player, who walks in is drawn in, not asked to leave, and the turn says so", async () => {
    for (const side of ["partner", "player"] as const) {
      const t = await talk(72, `w1604-ally-${side}`, "strategy", undefined, CLOSED_PARTNER);
      const al = t.sess.alliances.add("pact", side === "partner" ? t.partner : PLAYER, side === "partner" ? [t.partner, t.walker] : [PLAYER, t.walker], 0);
      if (side === "player") t.sess.alliances.reveal(al.id, t.partner); // the partner knows of the player's alliance (a member knows their own)
      await t.record();
      expect(t.sess.live.talkHold).toMatchObject({ npc: t.partner, private: true, topic: "strategy" });
      t.walkIn();
      t.sess.talkWalkInSweep();
      expect(askedOf(t.sess, t.walker), side).toBeUndefined();
      expect(t.sess.presence.get(t.walker), side).toBe(ROOM);
      expect(t.sess.live.talkHold.joined[t.walker], side).toMatchObject({ drawnIn: true });
      const pt = t.sess.whereabouts().privateTalk;
      expect(pt.others.map((o: any) => o.id), side).toEqual([t.walker]);
      expect(pt.drawnIn, side).toEqual([t.sess.nameOf(t.walker)]);
      expect(pt.asked, side).toBeUndefined();
      expect(JSON.stringify(pt)).not.toMatch(/alliance|threat|affinity|rival|ally|\d\.\d/);
    }
  }, 120_000);

  it("the drawn-in beat is told once: in the game context when world first is off, only in the THIS TURN block when it is on", async () => {
    const t = await talk(79, "w1604-drawn-once", "strategy", undefined, CLOSED_PARTNER);
    t.sess.alliances.add("pact", t.partner, [t.partner, t.walker], 0);
    await t.record();
    t.walkIn();
    t.sess.talkWalkInSweep();
    const name = t.sess.nameOf(t.walker);
    const view = t.sess.getGameState();
    expect(view.whereabouts.privateTalk.drawnIn).toEqual([name]);
    const justNow = new RegExp(`JUST NOW[^\\n]*${name} walked in and [^\\n]*drew them into the talk`);
    expect(renderGameContext(view as never)).toMatch(justNow);
    expect(renderGameContext({ ...view, worldBlockOn: true } as never)).not.toMatch(justNow);
    const block = renderWorldBlock(buildWorldBlock({ snapshotId: "1:m1", room: ROOM, roomName: "the living room", here: [], asleep: [], moves: [], privateTalk: { with: t.sess.nameOf(t.partner), others: [name], drawnIn: [name] } } as never));
    expect(block.match(new RegExp(`drew ${name} into the talk`, "g"))?.length).toBe(1);
  }, 120_000);

  it("(c) a strategy talk: a rival of the partner who walks in is asked for a minute, through the turn's facts like any ask", async () => {
    const t = await talk(73, "w1604-rival", "strategy");
    t.likes[`${t.partner}>${t.walker}`] = 0.6; // civil on the surface (the old wish alone would not ask), but the partner reads them as a threat
    t.threats[`${t.partner}>${t.walker}`] = 0.85;
    await t.record();
    t.walkIn();
    t.sess.talkWalkInSweep();
    const asked = askedOf(t.sess, t.walker);
    expect(asked, "the partner asked the rival for a minute").toBeDefined();
    t.sess.playerTurnNo = asked.turn; // the reply it is told in
    const pt = t.sess.whereabouts().privateTalk;
    expect(pt.asked).toContainEqual({ name: t.sess.nameOf(t.walker), left: asked.left });
    expect(pt.drawnIn).toBeUndefined();
    expect(JSON.stringify(pt)).not.toMatch(/threat|affinity|rival|\d\.\d/);
  }, 120_000);

  it("(c) a strategy talk about someone: when that one walks in, even as the partner's ally, they are asked for a minute", async () => {
    const t = await talk(74, "w1604-target", "strategy", "walker");
    t.sess.alliances.add("pact", t.partner, [t.partner, t.walker], 0);
    await t.record();
    expect(t.sess.live.talkHold.about).toContain(t.walker);
    t.walkIn();
    t.sess.talkWalkInSweep();
    const asked = askedOf(t.sess, t.walker);
    expect(asked, "the one the talk is about is asked for a minute").toBeDefined();
    t.sess.playerTurnNo = asked.turn;
    expect(t.sess.whereabouts().privateTalk.asked).toContainEqual({ name: t.sess.nameOf(t.walker), left: asked.left });
    expect(JSON.stringify(t.sess.whereabouts())).not.toMatch(/"about"/);
  }, 120_000);

  it("(c) an outsider: one in a named alliance neither of the two is in, that the partner knows of, is asked for a minute", async () => {
    const t = await talk(75, "w1604-outsider", "gossip");
    t.likes[`${t.walker}>${PLAYER}`] = 0.3; // not a friend of the player's (a high-trust bond with the player counts as an ally, ORW-1604 rest): only the alliance is in question
    t.likes[`${t.partner}>${t.walker}`] = 0.4; // and no close bond with the partner either
    const al = t.sess.alliances.add("other", t.walker, [t.walker, t.third], 0);
    t.sess.alliances.reveal(al.id, t.partner);
    await t.record();
    t.walkIn();
    t.sess.talkWalkInSweep();
    expect(askedOf(t.sess, t.walker)).toBeDefined();
  }, 120_000);

  it("a secret alliance the partner has never learned of makes nobody an outsider, and a player's alliance the partner does not know draws nobody in", async () => {
    const o = await talk(76, "w1604-secret-outsider", "gossip"); // an open partner who would never ask by their own wish
    o.likes[`${o.walker}>${PLAYER}`] = 0.3; // not a friend of the player's (a high-trust bond with the player counts as an ally, ORW-1604 rest)
    o.sess.alliances.add("other", o.walker, [o.walker, o.third], 0); // known only to its members
    await o.record();
    o.walkIn();
    for (let i = 0; i < 3; i++) o.sess.talkWalkInSweep();
    expect(askedOf(o.sess, o.walker), "not asked for an alliance the partner cannot know").toBeUndefined();
    const p = await talk(77, "w1604-secret-player-ally", "strategy", undefined, CLOSED_PARTNER);
    p.likes[`${p.walker}>${PLAYER}`] = 0.3;
    p.sess.alliances.add("pact", PLAYER, [PLAYER, p.walker], 0); // the partner is not told
    await p.record();
    p.walkIn();
    p.sess.talkWalkInSweep();
    expect(p.sess.live.talkHold.joined[p.walker]?.drawnIn, "not drawn in for an alliance the partner cannot know").toBeUndefined();
  }, 120_000);

  it("a strategy pitch about a third party (consequence.aboutEdges): when that one walks in, even as the partner's ally, they are asked for a minute", async () => {
    const t = await talk(78, "w1604-about-edge", "strategy");
    t.sess.alliances.add("pact", t.partner, [t.partner, t.walker], 0);
    await t.mcp.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, t.partner], content: "a strategy talk", kind: "strategy", consequence: { aboutEdges: [{ holder: t.partner, about: t.walker, direction: "more-threatened" }] } });
    expect(t.sess.live.talkHold.about).toContain(t.walker);
    t.walkIn();
    t.sess.talkWalkInSweep();
    expect(askedOf(t.sess, t.walker), "the one the pitch was about is asked for a minute").toBeDefined();
  }, 120_000);
});
