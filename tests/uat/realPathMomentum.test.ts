import { describe, it, expect } from "vitest";
import { PLAYER } from "../../src/domain/ids";
import { playerArcSigned } from "../../src/engine/trajectory";
import { playedGame, type PlayedGame } from "../support/playedGame";

/**
 * ORW-336: momentum toward the player, in a PLAYED season, against the owner's three properties: it must not polarize (never pinned at a maximum), it can turn around with
 * an apology or an intimate moment (and never swings from love to hate), and it fades. The season is played through the ordinary turn levers; the player's scenes go through
 * the player's own MCP channel. The limits below are written out here on purpose, NOT read from the engine's constants, so loosening a constant turns this red.
 * HEAVY LANE (tests/uat/**, the `real-path` leg). Roles only.
 */
const CEILING = 0.5; // no arc is ever stronger than this
const NEAR_TOP = 0.45; // "pinned": sitting up here
const NEAR_TOP_SHARE = 0.1; // of the player's own scenes with that houseguest, at most this share may leave the arc up there
const SWING = 0.3; // one scene moves an arc by at most this
const REBOUND = 0.2; // three kind scenes after a cold stretch cannot make a warm arc stronger than this
const FADE_HOURS = 24; // unfed, every arc is gone within this many game hours

type Occ = ReadonlyMap<string, string>;
interface Talk { npc: string; before: number; after: number }

function season(seed: number) {
  const g: PlayedGame = playedGame({ seed, user: `momentum-${seed}` });
  const arc = (npc: string): number => playerArcSigned(g.s.trajectoryOf(npc, PLAYER));
  const occ = (): Occ => g.s.sendTimeOccupancy() as Occ;
  const living = (): string[] => g.s.livingIds().filter((id) => id !== PLAYER);
  const talks: Talk[] = [];
  let n = 0;
  const call = (name: string, args: Record<string, unknown>) => g.sb.mcp.player.callTool(name, args);
  /** One scene with `npc` if the player can get to them (awake, and in or let into their room): true when it was had. */
  const talk = async (npc: string, extra: Record<string, unknown>): Promise<boolean> => {
    const up = g.s.awakeIds() as ReadonlySet<string> | null;
    if (up && !up.has(npc)) return false;
    const there = occ().get(npc);
    if (there && occ().get(PLAYER) !== there) { try { await call("moveTo", { room: there }); } catch { return false; } }
    if (occ().get(npc) !== occ().get(PLAYER)) return false;
    const before = arc(npc);
    await call("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, npc], toward: [npc], content: `a word ${n++}`, ...extra });
    talks.push({ npc, before, after: arc(npc) });
    return true;
  };
  return { g, arc, living, talks, talk };
}
const cold = (npc: string) => ({ consequence: { edges: [{ toward: npc, direction: "cooler", emphasis: "strong" }] } });
const kind = (npc: string) => ({ consequence: { edges: [{ toward: npc, direction: "warmer", emphasis: "strong" }] } });
type S = ReturnType<typeof season>;
/** Play on until the premiere is over, so a scene is an ordinary house scene. */
const settleIn = (s: S) => s.g.playUntil(() => s.g.s.getGameState().phase !== "premiere", 400, "the end of the premiere");
/** One played turn, then a scene with `npc`. */
async function turnWith(s: S, npc: () => string | undefined, extra: (npc: string) => Record<string, unknown>): Promise<void> {
  s.g.turn();
  const who = npc();
  if (who) await s.talk(who, extra(who));
}
/** The player stays and keeps talking coldly to `npc` (their own messages move the clock) until the arc is at least this cold. */
async function coldRun(s: S, npc: () => string | undefined, to: number, soft = false): Promise<boolean> {
  let n = 0;
  for (let i = 0; i < 400 && !(s.arc(npc()!) <= -to); i++) {
    const who = npc()!;
    s.g.s.noteMessage({ messageId: `linger-${who}-${i}-${s.talks.length}` });
    if (await s.talk(who, cold(who))) { if (++n % 4 === 0) await s.talk(who, cold(who)); } else s.g.turn();
  }
  if (soft) return s.arc(npc()!) <= -to;
  expect(s.arc(npc()!)).toBeLessThanOrEqual(-to);
  return true;
}
/** The houseguest the player keeps going back to: the same one while they are in the house. */
const chosen = (s: S, k: number) => { let who: string | undefined; return () => { const l = s.living(); if (!who || !l.includes(who)) who = l[k % l.length]; return who; }; };

describe.each([11, 23])("momentum toward the player, a played season (seed %i)", (seed) => {
  it("does not polarize: a player who keeps at one friend and one foe all season never pins either arc", async () => {
    const s = season(seed);
    settleIn(s);
    const friend = chosen(s, 0), foe = chosen(s, 5);
    let strongest = 0;
    for (let i = 0; i < 400 && !s.g.s.gameStatus().winner; i++) {
      await turnWith(s, friend, kind);
      const f = foe();
      if (f && f !== friend()) await s.talk(f, cold(f));
      for (const id of s.living()) strongest = Math.max(strongest, Math.abs(s.arc(id)));
    }
    const share = s.talks.filter((t) => Math.abs(t.after) >= NEAR_TOP).length / s.talks.length;
    console.log(`MOMENTUM seed ${seed}: ${s.talks.length} scenes, strongest ${strongest.toFixed(3)}, near the top ${(100 * share).toFixed(1)}%`);
    expect(s.talks.length, "enough scenes to judge").toBeGreaterThan(60);
    expect(s.talks.some((t) => t.after > 0.2) && s.talks.some((t) => t.after < -0.2), "momentum does build, both ways").toBe(true);
    expect(strongest).toBeLessThanOrEqual(CEILING);
    expect(share).toBeLessThanOrEqual(NEAR_TOP_SHARE);
  });

  it("can turn, without swinging: kind words ease a cold arc a step at a time, and an apology or a confidence ends it at once", async () => {
    const s = season(seed);
    settleIn(s);
    const foe = chosen(s, 2);
    await coldRun(s, foe, 0.3);
    const from = s.talks.length;
    let had = 0;
    for (let i = 0; i < 40 && had < 3; i++) { const who = foe()!; if (await s.talk(who, kind(who))) had++; else s.g.turn(); }
    const rebound = s.arc(foe()!);
    expect(had, "three kind scenes were had").toBe(3);
    expect(s.talks[from]!.after, "the first kind word already eases it").toBeGreaterThan(s.talks[from]!.before * 0.6);
    expect(rebound, "no love-from-hate swing").toBeLessThanOrEqual(REBOUND);
    expect(rebound, "but it has turned off cold").toBeGreaterThanOrEqual(-0.1);
    await coldRun(s, foe, 0.3);
    let intimate = false;
    for (let i = 0; i < 40 && !intimate; i++) { const who = foe()!; intimate = await s.talk(who, { kind: "bonding", ownSecret: true }); if (!intimate) s.g.turn(); }
    expect(intimate, "the confidence was had").toBe(true);
    const turned = s.talks[s.talks.length - 1]!;
    expect(turned.after, "an intimate moment ends the cold arc at once").toBe(0);
    for (const t of s.talks) {
      expect(Math.abs(t.after - t.before), "no big swing from one scene").toBeLessThanOrEqual(SWING + (t === turned ? CEILING - SWING : 0));
      expect(t.before * t.after, "one scene never turns warm into cold or back").toBeGreaterThanOrEqual(0);
    }
  });

  it("fades: left alone, every arc is gone within the limit", async () => {
    const s = season(seed);
    settleIn(s);
    // ORW-702: the guest is the first one (from the fourth) the player can keep at until the arc is cold; which guest that is moves whenever the played house does, so it is found by that property, not by index
    let foe = chosen(s, 3);
    for (let k = 3; k < 9 && !(await coldRun(s, foe, 0.3, true)); k++) foe = chosen(s, k + 1);
    expect(s.arc(foe()!), "a guest the player could keep at until the arc was cold").toBeLessThanOrEqual(-0.3);
    const who = foe()!;
    const start = s.arc(who);
    const hour = () => s.g.s.inGameAbsHour()!;
    const from = hour();
    s.g.playUntil(() => s.arc(who) === 0 || hour() - from > FADE_HOURS, 600, "the fade");
    console.log(`MOMENTUM seed ${seed}: from ${start.toFixed(3)}, flat after ${(hour() - from).toFixed(1)} game hours`);
    expect(s.arc(who)).toBe(0);
    expect(hour() - from).toBeLessThanOrEqual(FADE_HOURS);
  });
});
