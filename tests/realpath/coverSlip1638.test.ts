import { describe, it, expect } from "vitest";
import { firstStop, wfScan, type Stop } from "./playedSeason";
import { PLAYER } from "../../src/domain/ids";

/**
 * ORW-1638 REAL PATH (ORW-685, ORWELL_COVER_SLIPS): in a played season, a houseguest who told the player a lie is in the room, and the player asks them "who told you that?" in
 * the player's own words (resolvePlayerMove, the front end's seam). Sometimes the liar plays it off; here the season goes on until a liar's cover slips. The slip is on record once,
 * for a lie that houseguest told the player, and asking again about the same lie records nothing more. With the switch off the liar always says they saw it themself, so no season
 * gets here (the test fails). Nothing set by hand. Roles only.
 *
 * Built the moment (README, ORW-1198): the ask is the player's move, so the test makes it itself every time a liar is in the room, in any week. The houseguests tell the player
 * only zero to three lies a season, so (ORW-1645) from week 2 a season that has not slipped yet also gets a lie the way the narrator tells one: the front end's open-ledger
 * write-back (recordOpenLedger) has a houseguest in the room tell the player that someone is targeting them. The engine judges it (truth from its records; a false claim the
 * speaker holds no belief behind is a lie, "mislead"), and the player asks that houseguest. Each houseguest is used once a season. So any season reaches the moment, and the
 * test no longer depends on which seed it plays (it passes with the seed order reversed). The same moment with a planted lie, every time, is tests/unit/orw685.test.ts.
 */
const askedIn = new WeakMap<object, Set<string>>(); // per played season
const askLiars = async (s: Stop): Promise<boolean> => {
  const asked = askedIn.get(s.sess) ?? askedIn.set(s.sess, new Set<string>()).get(s.sess)!;
  const live = s.sess.live, me = s.sess.presence?.get(PLAYER);
  for (const c of (live?.claims?.items ?? []) as Array<{ id: string; speaker: string; listener: string; intent?: string; isTrue?: boolean }>) {
    if (c.listener !== PLAYER || c.intent !== "mislead" || c.isTrue !== false || asked.has(c.id) || me === undefined || s.sess.presence.get(c.speaker) !== me) continue;
    asked.add(c.id);
    const name = (s.sess.house.npcs as Array<{ id: string; name: string }>).find((n) => n.id === c.speaker)?.name;
    if (!name) continue;
    await s.call("resolvePlayerMove", { text: `${name}, who told you that?`, source: { kind: "ask", who: [c.speaker] } });
    if (((live.coverSlips ?? []) as string[]).length > 0) return true;
  }
  return narrateALie(s);
};

/** ORW-1645: once per call, from week 2 with no pending and no ceremony, by day: one houseguest in the room who has not been used tells the player, through the narrator's write-back, that another houseguest is targeting them; if the engine records it as a lie, the player asks who told them. */
const usedIn = new WeakMap<object, Set<string>>(); // per played season: the houseguests who already told a narrated line
const narrateALie = async (s: Stop): Promise<boolean> => {
  const live = s.sess.live, presence = s.sess.presence, me = presence?.get(PLAYER);
  if (!live || me === undefined || (live.week ?? 0) < 2 || s.sess.getGameState().pending || live.ceremony) return false;
  if (["night", "late-night"].includes(s.sess.gameStatus().timeOfDay ?? "")) return false;
  const used = usedIn.get(s.sess) ?? usedIn.set(s.sess, new Set<string>()).get(s.sess)!;
  const npcs = s.sess.house.npcs as Array<{ id: string; name: string }>;
  const inHouse = npcs.filter((n) => presence.get(n.id) !== undefined);
  const speaker = inHouse.find((n) => presence.get(n.id) === me && !used.has(n.id));
  if (!speaker) return false;
  used.add(speaker.id);
  const subject = inHouse.find((n) => n.id !== speaker.id && n.id !== live.hoh);
  if (!subject) return false;
  const before = new Set(((live.claims?.items ?? []) as Array<{ id: string }>).map((c) => c.id));
  await s.call("recordOpenLedger", { text: `${speaker.name} says ${subject.name} is coming after the player.`, speaker: speaker.id, addressedTo: [PLAYER], kind: "statement", claim: { kind: "targets-you", subject: subject.id } });
  const lie = ((live.claims?.items ?? []) as Array<{ id: string; speaker: string; listener: string; intent?: string; isTrue?: boolean }>)
    .find((c) => !before.has(c.id) && c.speaker === speaker.id && c.listener === PLAYER && c.intent === "mislead" && c.isTrue === false);
  if (!lie) return false; // true, or the speaker believes it: not a lie
  await s.call("resolvePlayerMove", { text: `${speaker.name}, who told you that?`, source: { kind: "ask", who: [speaker.id] } });
  return ((live.coverSlips ?? []) as string[]).length > 0;
};

describe("a liar's cover slips when the player asks who told them (played)", () => {
  it("the slip is recorded once, for a lie told to the player", async () => {
    const slips = (s: any): string[] => (s.sess.live?.coverSlips ?? []) as string[];
    const at = await firstStop(askLiars, wfScan([], "a liar's cover slips"), { maxMessages: 1500, survive: true, probeLevers: true, roams: true, measureMore: true });
    const id = slips(at)[0]!;
    const claim = (at.sess.live.claims.items as any[]).find((c) => c.id === id);
    expect(claim, "the slipped cover belongs to a recorded claim").toBeDefined();
    expect(claim).toMatchObject({ listener: PLAYER, intent: "mislead", isTrue: false });
    expect(claim.speaker).not.toBe(PLAYER);
    const name = (at.sess.house.npcs as Array<{ id: string; name: string }>).find((n) => n.id === claim.speaker)!.name;
    const room = at.sess.presence.get(claim.speaker);
    if (room && room !== at.sess.presence.get(PLAYER)) await at.call("moveTo", { room });
    const before = slips(at).length;
    await at.call("resolvePlayerMove", { text: `${name}, who told you that?`, source: { kind: "ask", who: [claim.speaker] } });
    expect(slips(at).filter((x) => x === id), "a repeat question about the same lie records nothing more").toHaveLength(1);
    expect(slips(at).length).toBeGreaterThanOrEqual(before);
  }, 1_800_000);
});
