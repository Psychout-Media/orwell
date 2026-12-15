import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { HOUSE_ADJACENCY, WALKABLE_ROOMS, areAdjacent, areVisible, isPrivateRoom, type Room } from "../../src/domain/house";
import { PLAYER } from "../../src/domain/ids";
import type { EntityId } from "../../src/domain/ids";
import { TALK_WALK_IN, candorOf, nosinessOf, partnerAsksForPrivacy, privacyAnswer, talkDriftChance } from "../../src/engine/talkWalkIn";
import { SeededRandom } from "../../src/adapters/random/SeededRandom";
import { resolvePending } from "../../features/support/answerPending";
import { BASE_GAME_MASTER_PROMPT } from "../../src/engine/momentPrompts";

/**
 * ORW-1523: a private talk has no lock. Anyone may walk in (a nosy houseguest more often); the player, or the houseguest in the talk, can ask for privacy; the one asked decides by who they are, and whatever they
 * hear is theirs. Roles only.
 */
const NOSY = { archetype: "social-butterfly", strategyStyle: "social" };
const INCURIOUS = { archetype: "peacemaker", strategyStyle: "loyal" };
const SLY = { archetype: "mastermind", strategyStyle: "strategic" };
const OPENLY_NOSY = { archetype: "social-butterfly", strategyStyle: "emotional" };

describe("the pure rules", () => {
  it("the narrator is told the lever that asks others out", () => {
    expect(BASE_GAME_MASTER_PROMPT).toContain("askForPrivacy asks others out.");
  });
  it("nosiness follows who they are, and the nosier drift in more often", () => {
    const nosy = nosinessOf(NOSY.archetype, NOSY.strategyStyle), quiet = nosinessOf(INCURIOUS.archetype, INCURIOUS.strategyStyle);
    expect(nosy).toBeGreaterThan(quiet + 0.5);
    expect(talkDriftChance(nosy, 0.3)).toBeGreaterThan(5 * talkDriftChance(quiet, 0.3));
  });
  it("most leave when asked politely; a nosy or hostile one lingers; a closed nosy one only seems to go", () => {
    const rng = new SeededRandom(11);
    let left = 0;
    for (let i = 0; i < 2000; i++) if (privacyAnswer({ nosiness: rng.next(), candor: rng.next(), affinityToAsker: 0.35 + 0.5 * rng.next(), threatFromAsker: 0.6 * rng.next() }) === "leaves") left++;
    expect(left / 2000).toBeGreaterThan(0.55);
    const sheet = (c: { archetype: string; strategyStyle: string }, affinityToAsker: number) => ({ nosiness: nosinessOf(c.archetype, c.strategyStyle), candor: candorOf(c.archetype, c.strategyStyle), affinityToAsker, threatFromAsker: 0.3 });
    expect(privacyAnswer(sheet(INCURIOUS, 0.6))).toBe("leaves");
    expect(privacyAnswer(sheet(OPENLY_NOSY, 0.5))).toBe("lingers");
    expect(privacyAnswer(sheet(INCURIOUS, 0.02))).toBe("lingers"); // hostile
    expect(privacyAnswer(sheet(SLY, 0.5))).toBe("listens");
  });
  it("a closed person wary of who walked in speaks up; an open one who likes them does not", () => {
    expect(partnerAsksForPrivacy({ candor: 0.15, affinityToWalkIn: 0.3, affinityToPlayer: 0.6 })).toBe(true);
    expect(partnerAsksForPrivacy({ candor: 0.85, affinityToWalkIn: 0.7, affinityToPlayer: 0.5 })).toBe(false);
  });
});

const ROOM: Room = "living-room";
const next = (HOUSE_ADJACENCY.get(ROOM) as Room[]).find((r) => r !== "diary-room" && !isPrivateRoom(r))!;
const unseen = (WALKABLE_ROOMS as readonly Room[]).find((r) => r !== ROOM && !areAdjacent(r, ROOM) && !areVisible(r, ROOM))!;
type Sheet = { archetype: string; strategyStyle: string };

/** The player alone with ONE houseguest (a one-to-one talk), `walker` in the room next door and everyone else out of sight. Personalities and feelings are set by the test. */
async function talk(seed: number, user: string) {
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "P", seed, archetype: "floater" });
  const sess = reg.sandboxFor(user).session as any;
  const engine = (reg.sandboxFor(user) as any).engine;
  await mcp.callTool("noteMessage", { messageId: "warm" });
  sess.live.premiereEntrance = undefined; sess.live.champagneCircle = undefined; sess.live.pending = undefined; sess.live.competition = undefined; sess.ceremonyBeat = null; sess.ceremonyHeld = null;
  const npcs = sess.house.npcs.map((n: any) => n.id as string) as string[];
  const [partner, walker] = [npcs[0]!, npcs[1]!];
  const put = (id: string, room: Room): void => { sess.presence.set(id, room); sess.presenceBase?.set(id, room); };
  put(PLAYER, ROOM);
  for (const id of npcs) put(id, id === partner ? ROOM : id === walker ? next : unseen);
  sess.awakeNow = () => new Set([PLAYER, ...npcs]);
  const sheets: Record<string, Sheet> = { [partner]: { archetype: "loyalist", strategyStyle: "loyal" } };
  const likes: Record<string, number> = {};
  sess.agendaCharacterOf = (id: string) => sheets[id] ?? INCURIOUS;
  const real = sess.rel;
  sess.rel = new Proxy(real, { get: (t, k) => (k === "edge" ? (a: EntityId, b: EntityId) => ({ ...t.edge(a, b), affinity: likes[`${a}>${b}`] ?? 0.6, threat: 0.3 }) : typeof (t as any)[k] === "function" ? (t as any)[k].bind(t) : (t as any)[k]) });
  sess.noteConversationPartners([partner], "strategy");
  expect(sess.live.talkHold).toMatchObject({ npc: partner, private: true, room: ROOM });
  const walkIn = (): void => { expect(sess.recordHouseguestMove(walker, ROOM).status).toBe("moved"); };
  const say = async (content: string) => { await mcp.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, partner], content }); return engine.events.queryAll().find((e: any) => e.content === content); };
  return { mcp, sess, engine, partner, walker, npcs, sheets, likes, put, walkIn, say };
}
const room = (sess: any, id: string): string => sess.presence.get(id);

describe("a walk-in, a polite request, a refusal (through the player's channel)", () => {
  it("anyone may walk in: the talk stays, the whereabouts name who can hear, and they are a witness of what is said", async () => {
    const t = await talk(61, "w1523-in");
    t.walkIn();
    const w = t.sess.whereabouts();
    expect(w.privateTalk.with.id).toBe(t.partner);
    expect(w.privateTalk.others.map((o: any) => o.id)).toEqual([t.walker]);
    const scene = await t.say("a long quiet word about who goes on the block this week");
    expect(scene.witnessSet).toContain(t.walker);
  }, 120_000);

  it("a polite request: an agreeable one steps next door, it is recorded, they do not come straight back, and may come back later", async () => {
    const t = await talk(62, "w1523-polite");
    t.walkIn();
    const r = (await t.mcp.callTool("askForPrivacy", {})) as any;
    expect(r.outcome).toBe("asked");
    expect(r.answers).toEqual([{ id: t.walker, name: expect.any(String), left: true }]);
    expect(areAdjacent(room(t.sess, t.walker) as Room, ROOM)).toBe(true);
    expect(room(t.sess, t.partner)).toBe(ROOM);
    const asked = t.engine.events.queryAll().find((e: any) => /asked .* for some privacy/.test(e.content));
    expect([...asked.witnessSet].sort()).toEqual([PLAYER, t.partner, t.walker].sort());
    expect(t.sess.recordHouseguestMove(t.walker, ROOM).status, "they gave the talk room: not walked straight back").toBe("illegal");
    const scene = await t.say("now that it is only the two of us, here is what I really think");
    expect(scene.witnessSet).not.toContain(t.walker);
    t.sess.live.nightDepth += TALK_WALK_IN.backAfterHours + 0.1;
    t.sess.live.talkHold.until += 2;
    expect(t.sess.recordHouseguestMove(t.walker, ROOM).status, "later they may").toBe("moved");
  }, 120_000);

  it("a refusal: a hostile one stays, and hears what follows", async () => {
    const t = await talk(63, "w1523-refuse");
    t.likes[`${t.walker}>${PLAYER}`] = 0.02;
    t.walkIn();
    const r = (await t.mcp.callTool("askForPrivacy", { npcIds: [t.walker] })) as any;
    expect(r.answers[0].left).toBe(false);
    expect(room(t.sess, t.walker)).toBe(ROOM);
    const scene = await t.say("a long quiet word about the vote that is coming");
    expect(scene.witnessSet).toContain(t.walker);
    expect(((await t.mcp.callTool("askForPrivacy", {})) as any).answers[0].left, "asking again the same quarter hour changes nothing").toBe(false);
  }, 120_000);

  it("one who only seems to go looks the same to the player, and keeps what they heard", async () => {
    const t = await talk(64, "w1523-listen");
    t.sheets[t.walker] = SLY;
    t.walkIn();
    const r = (await t.mcp.callTool("askForPrivacy", {})) as any;
    expect(r.answers).toEqual([{ id: t.walker, name: expect.any(String), left: true }]);
    expect(t.sess.talkEavesdroppers()).toEqual([t.walker]);
    const scene = await t.say("the plan is to put the strongest player up on Thursday and keep our hands clean");
    expect(scene.witnessSet).not.toContain(t.walker);
    const heard = t.engine.knowledge.knownTo(t.walker).filter((k: any) => String(k.content).startsWith("(overheard, muffled) the plan"));
    expect(heard.length).toBe(1);
    expect(String(heard[0].content)).not.toContain("hands clean"); // a fragment, never the whole line
    expect(JSON.stringify([t.sess.whereabouts(), t.sess.getGameState()])).not.toMatch(/listening|eavesdrop|nosiness/);
  }, 120_000);

  it("the houseguest in the talk can ask on their own, and the turn tells what happened", async () => {
    const t = await talk(65, "w1523-partner");
    t.sheets[t.partner] = SLY;
    t.likes[`${t.partner}>${t.walker}`] = 0.2;
    t.walkIn();
    t.sess.talkWalkInSweep();
    expect(room(t.sess, t.walker)).not.toBe(ROOM);
    const asked = t.sess.talkAsked.find((x: any) => x.id === t.walker);
    expect(asked).toMatchObject({ left: true });
    t.sess.playerTurnNo = asked.turn; // the reply it is told in
    expect(t.sess.whereabouts().privateTalk.asked).toContainEqual({ name: t.sess.nameOf(t.walker), left: true });
    expect(t.engine.events.queryAll().some((e: any) => /asked .* for some privacy; .* stepped out/.test(e.content) && e.witnessSet.includes(PLAYER))).toBe(true);
  }, 120_000);

  it("nobody to ask is a plain answer, and a bad npcIds is refused at the boundary", async () => {
    const t = await talk(66, "w1523-nobody");
    expect(((await t.mcp.callTool("askForPrivacy", {})) as any)).toMatchObject({ outcome: "nobody", answers: [] });
    await expect(async () => t.mcp.callTool("askForPrivacy", { npcIds: "x" })).rejects.toThrow(/npcIds/);
  }, 120_000);

  it("a nosy houseguest next door drifts in far more often than an incurious one", async () => {
    const t = await talk(67, "w1523-nosy");
    const base = t.sess.live.nightDepth;
    const drifted = (sheet: Sheet): number => {
      t.sheets[t.walker] = sheet;
      let n = 0;
      for (let seed = 1; seed <= 200; seed++) {
        t.sess.gameSeed = seed;
        t.sess.live.nightDepth = base + TALK_WALK_IN.slotHours;
        t.sess.live.talkHold = { npc: t.partner, room: ROOM, until: t.sess.absHour() + 5, private: true, since: t.sess.absHour() - TALK_WALK_IN.slotHours };
        t.put(t.walker, next);
        n += t.sess.talkWalkInSweep().length;
      }
      return n;
    };
    const nosy = drifted(NOSY), quiet = drifted(INCURIOUS);
    expect(nosy).toBeGreaterThan(40);
    expect(nosy).toBeGreaterThan(4 * Math.max(1, quiet));
    expect(unseen).not.toBe(next);
  }, 120_000);
});

describe("in a played game, a granted private talk is walked in on", () => {
  type S = any;
  const step = (s: S) => { const v = s.advanceGame(); if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req)); };
  it("over granted talks kept up message after message, houseguests walk in, the partner stays, and arrivals are told", () => {
    let talks = 0, walkIns = 0, told = 0, n = 0;
    for (let seed = 1; seed < 80 && talks < 12; seed++) {
      const s = new GameSessionRegistry().sandboxFor(`orw1523-played-${n++}`).session as S;
      s.setPremiereEntrancesEnabled(true);
      s.setBedRushEnabled(false);
      s.createCharacter({ playerName: "P", seed });
      s.live.playedGame = true;
      s.noteMessage({ messageId: "m0" });
      for (let i = 0; i < 80 && s.live.premiereEntrance.stage !== "done"; i++) step(s);
      for (let i = 0; i < 60 && s.whereabouts()?.houseEvent; i++) step(s);
      const w = s.whereabouts();
      if (!w || w.houseEvent || !w.present?.length) continue;
      const partner = w.present[0].id as string;
      if (s.askToTalkAlone({ npcId: partner })?.outcome !== "accepted") continue;
      talks++;
      for (let i = 0; i < 16; i++) {
        const messageId = `t${i}`;
        s.noteMessage({ messageId, worldFirst: true });
        const facts = s.turnFacts({ snapshotId: s.settleWorld({ messageId, worldFirst: true }).snapshotId });
        if (!s.live.talkHold) break;
        const here = s.presence.get(PLAYER);
        expect(s.presence.get(partner), `seed ${seed} message ${i}: the partner stays`).toBe(here);
        const thirds = [...s.presence].filter(([id, r]) => r === here && id !== PLAYER && id !== partner);
        if (thirds.length) walkIns++;
        told += facts.mustVoice.filter((m: any) => m.kind === "arrival").length;
        s.noteConversationPartners([partner], "strategy"); // the talk goes on
      }
    }
    expect(talks).toBeGreaterThan(5);
    expect(walkIns, "someone walked in on a granted talk").toBeGreaterThan(0);
    expect(told, "an arrival is told").toBeGreaterThan(0);
  }, 600_000);
});
