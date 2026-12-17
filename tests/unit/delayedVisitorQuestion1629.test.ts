import { describe, it, expect, vi } from "vitest";

const steer: { actor?: string; plan?: Record<string, unknown> } = {};
vi.mock("../../src/engine/houseLife", async (orig) => {
  const real = await orig<typeof import("../../src/engine/houseLife")>();
  return { ...real, chooseHourAction: (hv: { owner: string }, seed: number) => (steer.actor && hv.owner === steer.actor && steer.plan ? (steer.plan as never) : real.chooseHourAction(hv as never, seed)) };
});

import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { PLAYER } from "../../src/domain/ids";
import type { Room } from "../../src/domain/house";
import { TALK_WALK_IN } from "../../src/engine/talkWalkIn";

/**
 * ORW-1629 (item 8): a visitor the private talk's arrival window delays keeps what the plan carried. The stretch splices the plan out and used to keep only the id, so the
 * visitor came in later with no goal approach, no aimed step and no saved line: they arrived with no question. Staged by hand on the live runtime; roles only.
 */
describe("ORW-1629: a delayed visitor still arrives with its question", () => {
  async function stage(user: string, staleOnWait?: (sess: any, ids: { partner: string; visitor: string; goal: any }) => void) { // eslint-disable-line @typescript-eslint/no-explicit-any
    const seed = 5;
    const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
    const mcp = reg.resolver()("player", user);
    await mcp.callTool("createCharacter", { playerName: "P", seed, archetype: "floater" });
    const sess = reg.sandboxFor(user).session as any; // eslint-disable-line @typescript-eslint/no-explicit-any
    await mcp.callTool("noteMessage", { messageId: "warm" });
    sess.live.premiereEntrance = undefined; sess.live.champagneCircle = undefined; sess.live.pending = undefined; sess.live.competition = undefined; sess.ceremonyBeat = null; sess.ceremonyHeld = null;
    const npcs = sess.house.npcs.map((n: { id: string }) => n.id) as string[];
    const [partner, visitor] = [npcs[0]!, npcs[1]!];
    const put = (id: string, room: Room): void => { sess.presence.set(id, room); sess.presenceBase?.set(id, room); };
    sess.awakeNow = () => new Set([PLAYER, ...npcs]);
    sess.setClaimsToPlayerEnabled(true);
    for (const id of [partner, visitor]) { const e = sess.rel.edge(id, PLAYER); e.trust = 0.9; e.affinity = 0.9; e.threat = 0.1; }
    const room: Room = "bathroom";
    put(PLAYER, room); put(partner, room);
    for (const id of npcs.slice(1)) put(id, "living-room");
    sess.noteConversationPartners([partner], "strategy");
    expect(sess.live.talkHold).toMatchObject({ npc: partner, room, private: true });
    sess.live.talkHold.since = sess.absHour() - 0.001; // still arriving

    const goal = { id: "goal-x", owner: visitor, horizon: "week", kind: "pull-them-in", target: partner, why: [], test: { kind: "secret-kept" }, commitment: 0.8, status: "active", formedDay: 1, formedWeek: 1 };
    sess.live.agendas = { ...(sess.live.agendas ?? {}), [visitor]: { owner: visitor, goals: [goal], history: [], formedForWeek: sess.live.week } };
    // the visitor's hour: a step meant for the player, in the talk's room, with something to say
    steer.actor = visitor;
    steer.plan = { actor: visitor, kind: "plant", with: [PLAYER], place: room, manner: "warm", truthful: true, goalId: "goal-x", goalKind: "pull-them-in" };
    sess.houseLifeStretch(reg.sandboxFor(user).engine.events, npcs, 0, reg.sandboxFor(user).engine.knowledge);
    steer.actor = undefined;
    expect(sess.presence.get(visitor), "the arrival window kept them out").not.toBe(room);
    expect(sess.live.talkHold.deferred).toContain(visitor);

    staleOnWait?.(sess, { partner, visitor, goal });
    // the window passes; the sweep brings them in by an ordinary entrance
    sess.live.talkHold.since = sess.absHour() - (TALK_WALK_IN.arriveHours + 0.01);
    sess.live.talkHold.until = sess.absHour() + 2;
    sess.talkWalkInSweep();
    return { reg, user, sess, visitor, partner, room };
  }
  it("the held-back approach is raised at the entrance: goal approach, aimed step and saved line, and the player's interruption view carries the line", async () => {
    const { sess, visitor } = await stage("orw1629-visitor");
    const g = sess.live.goalApproaches?.[visitor];
    expect(g, "the approach the plan carried is raised at the entrance").toMatchObject({ goalId: "goal-x" });
    expect(g.say, "and so is the line they meant to say").toMatchObject({ kind: "plant", truthful: true });
    expect(sess.live.aimedAtPlayer?.some((r: { actor: string; goalId: string }) => r.actor === visitor && r.goalId === "goal-x"), "and the aimed step").toBe(true);

    // the player's turn: the desire clock lets them step up, and the interruption (what the narrator is handed) carries the saved line
    sess.desireApproach = () => ({ npc: visitor, desire: g.desire });
    sess.advanceClockPerConversation();
    expect(sess.live.interruption).toMatchObject({ npc: visitor, say: { kind: "plant" } });

    // ORW-1671: the saved line is only the plan; what the player is handed is the TELLING. Assert tellAimedSpeech's result (a told claim with its closed fields, no truth or intent), and that the line is consumed once.
    sess.live.playedGame = true; // a played game: the told claim is only recorded once the player has played (claimsToPlayerOn)
    const third = sess.house.npcs[4].id as string; // a lie needs no held belief: the plan is a planted untruth about a third houseguest
    sess.live.interruption.say = { ...sess.live.interruption.say, truthful: false, about: third };
    const told = sess.tellAimedSpeech(visitor);
    expect(told, "the aimed step is told when the houseguest steps up").toBeDefined();
    expect(told).toMatchObject({ kind: expect.any(String), subject: expect.any(String), certainty: expect.anything() });
    expect(Object.keys(told)).not.toEqual(expect.arrayContaining(["truthful"]));
    expect(sess.live.interruption?.say, "consumed: the line is told once").toBeUndefined();
    expect(sess.tellAimedSpeech(visitor), "and not told twice").toBeUndefined();
  }, 120_000);
  it("a visitor whose goal's target left the house while they waited arrives with no question", async () => {
    const { sess, visitor, room } = await stage("orw1629-stale-target", (s, { goal }) => { const target = s.house.npcs[3].id as string; goal.target = target; s.presence.delete(target); s.presenceBase?.delete(target); expect(s.live.talkHold, "the talk itself still stands").toBeTruthy(); });
    expect(sess.live.goalApproaches?.[visitor], "no goal approach").toBeUndefined();
    expect(sess.live.aimedAtPlayer?.some((r: { actor: string }) => r.actor === visitor) ?? false, "no aimed step").toBe(false);
    expect(sess.live.talkHold?.deferredApproach?.[visitor], "the saved approach is pruned").toBeUndefined();
    sess.desireApproach = () => ({ npc: visitor, desire: "probe" });
    sess.advanceClockPerConversation();
    expect(sess.live.interruption?.say, "no saved line at the interruption").toBeUndefined();
    void room;
  }, 120_000);

  it("a visitor whose goal was served or dropped while they waited arrives with no question", async () => {
    const { sess, visitor } = await stage("orw1629-stale-goal", (s, { goal }) => { goal.status = "achieved"; void s; });
    expect(sess.live.goalApproaches?.[visitor]).toBeUndefined();
    expect(sess.live.talkHold?.deferredApproach?.[visitor]).toBeUndefined();
  }, 120_000);

  it("a visitor the player no longer trusts enough to approach (the rule asked again) arrives with no question", async () => {
    const { sess, visitor } = await stage("orw1629-stale-rule", (s, { visitor: v }) => { s.rel.edge(v, PLAYER).trust = 0; });
    expect(sess.live.goalApproaches?.[visitor]).toBeUndefined();
    expect(sess.live.talkHold?.deferredApproach?.[visitor]).toBeUndefined();
  }, 120_000);
});
