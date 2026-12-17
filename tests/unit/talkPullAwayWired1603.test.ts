import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { PLAYER } from "../../src/domain/ids";
import type { Room } from "../../src/domain/house";
import { markerRows } from "../support/whatFired/player";

/**
 * ORW-1603: the rare 'went' branch of a break-in's pull, proven end to end without a played season (the real-path scan in tests/realpath/talkPullAway1603.test.ts takes whichever pull a season shows; a went is a few percent of seasons).
 * The unit lane may set up state, so the case is PREPARED: a played-game session, the player in a private talk with the partner, an asker who is bonded to the partner and wary of the player, and the partner's reads set so the
 * answer is close (the asker's bond beats the player's by a margin the keyed jitter cannot cross, and the player's own words asking them to stay outweigh it). Everything after the set-up runs through the code the real path runs:
 * `noteBreakIn` (the break-in's ask), then the player's channel (`noteMessage` beats and `askForPrivacy {stay}`) and the session's own `settlePendingPull` / `resolvePull`. Roles only.
 */
type Edge = { trust: number; affinity: number; threat: number };

async function prepared(user: string) {
  const seed = 5;
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "P", seed, archetype: "floater" });
  const sb = reg.sandboxFor(user);
  const sess = sb.session as any; // eslint-disable-line @typescript-eslint/no-explicit-any
  await mcp.callTool("noteMessage", { messageId: "warm" });
  sess.live.premiereEntrance = undefined; sess.live.champagneCircle = undefined; sess.live.pending = undefined; sess.live.competition = undefined; sess.ceremonyBeat = null; sess.ceremonyHeld = null;
  const npcs = sess.house.npcs.map((n: { id: string }) => n.id) as string[];
  const [partner, asker, bystander] = [npcs[0]!, npcs[1]!, npcs[2]!];
  const put = (id: string, room: Room): void => { sess.presence.set(id, room); sess.presenceBase?.set(id, room); };
  sess.awakeNow = () => new Set([PLAYER, ...npcs]);
  const room: Room = "bathroom";
  put(PLAYER, room); put(partner, room);
  for (const id of npcs.filter((x) => x !== partner)) put(id, "living-room");
  sess.noteConversationPartners([partner], "strategy");
  expect(sess.live.talkHold).toMatchObject({ npc: partner, room, private: true });
  sess.live.talkHold.until = sess.absHour() + 6;
  put(asker, room); // the asker walks in on the private word (the break-in itself is `noteBreakIn`, below)
  sess.agendaCharacterOf = () => ({ archetype: "hothead", strategyStyle: "aggressive" });
  const set = (a: string, b: string, e: Partial<Edge>): void => { Object.assign(sess.rel.edge(a, b), e); };
  set(asker, partner, { affinity: 0.9, trust: 0.9 }); // a close bond to the partner
  set(asker, PLAYER, { affinity: 0.2, trust: 0.3, threat: 0.8 }); // wary of the player
  // the partner's own reads: toPuller 0.70 vs toPlayer 0.52 + the talk under way 0.08: ahead by 0.10 (jitter is at most 0.04); the words asking them to stay (0.20) put the player ahead.
  set(partner, asker, { affinity: 0.7, trust: 0.7 });
  set(partner, PLAYER, { affinity: 0.52, trust: 0.52 });
  return { reg, mcp, sb, sess, partner, asker, bystander, room, npcs };
}

const talkRows = (live: unknown): Record<string, number> => Object.fromEntries(Object.entries(markerRows([], live)).filter(([k]) => k.startsWith("talk-")));
const ask = (sess: any, asker: string): void => { expect(sess.noteBreakIn(asker), "the asker tried to pull and the partner has not answered").toBe("asked"); }; // eslint-disable-line @typescript-eslint/no-explicit-any

describe("a break-in's pull, wired end to end on a prepared close case", () => {
  it("(a) went: no words from the player, the partner answers on the next beats and leaves with the asker; the talk is over, a witnessed event says so, the asker's read does not cool", async () => {
    const { mcp, sb, sess, partner, asker, room } = await prepared("orw1603-went");
    const before = sess.rel.peek(asker, partner).affinity;
    ask(sess, asker);
    expect(sess.getGameState().takeAway, "told while it waits: names only").toEqual({ by: sess.nameOf(asker), partner: sess.nameOf(partner), state: "asked" });
    expect(sess.presence.get(partner), "nobody moves until the engine has decided").toBe(room);
    expect(sess.live.talkHold).toBeDefined();
    let went = false;
    for (let k = 0; k < 3 && !went; k++) { await mcp.callTool("noteMessage", { messageId: `go-${k}` }); went = sess.getGameState().takeAway?.state === "went"; }
    expect(went, "answered once the player let a turn pass without words").toBe(true);
    const there = sess.presence.get(partner);
    expect(there).not.toBe(sess.presence.get(PLAYER));
    expect(there, "they went together: one place at a time").toBe(sess.presence.get(asker));
    expect(sess.live.talkHold, "the private talk is over, no hold left").toBeUndefined();
    expect(sess.rel.peek(asker, partner).affinity, "a partner who goes does not cool the asker's read").toBeGreaterThanOrEqual(before);
    const told = sb.engine.events.queryAll().filter((e: any) => typeof e.content === "string" && e.content.startsWith(`${sess.nameOf(asker)} took ${sess.nameOf(partner)} away from the player's private talk`)); // eslint-disable-line @typescript-eslint/no-explicit-any
    expect(told.length).toBe(1);
    const seers = sess.pairLeaversSeenBy(room, [partner, asker]) as string[]; // anyone standing in (or in eyeshot of) the room the pair walked out of, awake: the same sighting rule as an ordinary departure
    expect([...told[0].witnessSet].sort()).toEqual([PLAYER, partner, asker, ...(told[0].witnessSet as string[]).filter((w) => seers.includes(w))].sort());
    expect([...told[0].witnessSet].filter((w) => ![PLAYER, partner, asker].includes(w as string) && !seers.includes(w as string)), "no one who could not see them go is a witness").toEqual([]);
    expect(told[0].hidden).not.toBe(true);
    expect(talkRows(sess.live), "what-fired counts the break-in and the pull away (the one ask was not refused)").toEqual({ "talk-break-in": 1, "talk-pull-away": 1 });
    expect(JSON.stringify(sess.getGameState())).not.toMatch(/boldness|brokenIn|urgency|talkPull/);
  }, 120_000);

  it("(d) the others who see the pair walk out are witnesses and remember where the pair were heading; one who is out of sight is not", async () => {
    const { mcp, sb, sess, partner, asker, bystander, npcs, room } = await prepared("orw1603-seen");
    const far = npcs.find((x) => x !== partner && x !== asker && x !== bystander)!;
    const put = (id: string, r: Room): void => { sess.presence.set(id, r); sess.presenceBase?.set(id, r); };
    put(bystander, room); // in the room the pair leaves: sees them go
    put(far, "storage-room"); // somewhere no sightline reaches the bathroom from
    ask(sess, asker);
    let went = false;
    for (let k = 0; k < 3 && !went; k++) { put(bystander, room); put(far, "storage-room"); await mcp.callTool("noteMessage", { messageId: `seen-${k}` }); went = sess.getGameState().takeAway?.state === "went"; }
    expect(went).toBe(true);
    const told = sb.engine.events.queryAll().filter((e: any) => typeof e.content === "string" && e.content.includes("away from the player's private talk")); // eslint-disable-line @typescript-eslint/no-explicit-any
    expect(told.length).toBe(1);
    expect(told[0].witnessSet).toContain(bystander);
    expect(told[0].witnessSet).not.toContain(far);
    expect(told[0].content).toContain(sess.nameOf(bystander));
    expect(sess.npcSightings?.get(bystander)?.get(asker)?.room, "the one who saw remembers where the asker was heading").toBe(sess.presence.get(asker));
    expect(sess.npcSightings?.get(far)?.get(asker)?.room, "the one who did not see has no such memory").not.toBe(sess.presence.get(asker));
  }, 120_000);
  it("(b) the flip: the same case goes without the player's words and stays with them, never the reverse", async () => {
    const a = await prepared("orw1603-flip");
    ask(a.sess, a.asker);
    for (let k = 0; k < 3 && a.sess.getGameState().takeAway?.state === "asked"; k++) await a.mcp.callTool("noteMessage", { messageId: `a-${k}` });
    expect(a.sess.getGameState().takeAway?.state, "without the words").toBe("went");

    const b = await prepared("orw1603-flip"); // the identical prepared case (same seed, same sandbox name)
    ask(b.sess, b.asker);
    await b.mcp.callTool("noteMessage", { messageId: "b-0" }); // the beat after the ask
    const before = b.sess.rel.peek(b.asker, b.partner).affinity;
    const r = await b.mcp.callTool("askForPrivacy", { npcIds: [b.partner], stay: true }) as any; // eslint-disable-line @typescript-eslint/no-explicit-any
    expect(r.answers?.[0]?.left, "the answer the player gets back is the engine's").toBe(false);
    expect(b.sess.getGameState().takeAway?.state, "with the words").toBe("stayed");
    expect(b.sess.presence.get(b.partner)).toBe(b.sess.presence.get(PLAYER));
    expect(b.sess.live.talkHold).toBeDefined();
    expect(b.sess.rel.peek(b.asker, b.partner).affinity, "the asker's read of the partner cooled").toBeLessThan(before);
    expect(talkRows(b.sess.live), "what-fired counts a refused pull apart from a pull away").toEqual({ "talk-break-in": 1, "talk-pull-stayed": 1 });

    // never the reverse: a case that already stays without words does not go with them
    const c = await prepared("orw1603-flip-rev");
    Object.assign(c.sess.rel.edge(c.partner, PLAYER), { affinity: 0.9, trust: 0.9 });
    ask(c.sess, c.asker);
    await c.mcp.callTool("noteMessage", { messageId: "c-0" });
    const rc = await c.mcp.callTool("askForPrivacy", { npcIds: [c.partner], stay: true }) as any; // eslint-disable-line @typescript-eslint/no-explicit-any
    expect(rc.answers?.[0]?.left).toBe(false);
    expect(c.sess.getGameState().takeAway?.state).toBe("stayed");
  }, 240_000);

  it("(d) a plea made to someone other than the houseguest being taken away asks the partner nothing, and the partner's own plea still counts afterwards", async () => {
    const { mcp, sess, partner, asker } = await prepared("orw1603-other-plea");
    ask(sess, asker);
    await mcp.callTool("noteMessage", { messageId: "d-0" }); // the beat after the ask
    const before = sess.rel.peek(asker, partner).affinity;
    const wrong = await mcp.callTool("askForPrivacy", { npcIds: [asker], stay: true }) as any; // eslint-disable-line @typescript-eslint/no-explicit-any
    expect(wrong.outcome, "the plea names the asker, not the partner being taken away").toBe("nobody");
    expect(sess.getGameState().takeAway?.state, "the ask still stands unanswered").toBe("asked");
    expect(sess.rel.peek(asker, partner).affinity).toBe(before);
    const right = await mcp.callTool("askForPrivacy", { npcIds: [partner], stay: true }) as any; // eslint-disable-line @typescript-eslint/no-explicit-any
    expect(right.outcome, "the same plea to the partner is still weighed").toBe("asked");
  }, 240_000);

  it("(c) a partner who was never asked is unmoved: words to stay with no ask outstanding change nothing", async () => {
    const { mcp, sess, partner, room, asker } = await prepared("orw1603-unasked");
    const before = sess.rel.peek(asker, partner).affinity;
    const r = await mcp.callTool("askForPrivacy", { npcIds: [partner], stay: true }) as any; // eslint-disable-line @typescript-eslint/no-explicit-any
    expect(r.outcome).toBe("nobody");
    for (let k = 0; k < 3; k++) await mcp.callTool("noteMessage", { messageId: `u-${k}` });
    expect(sess.getGameState().takeAway).toBeUndefined();
    expect(sess.presence.get(partner)).toBe(room);
    expect(sess.live.talkHold).toMatchObject({ npc: partner, private: true });
    expect(sess.rel.peek(asker, partner).affinity, "no refusal fold: nobody was asked").toBeGreaterThanOrEqual(before);
  }, 120_000);
});
