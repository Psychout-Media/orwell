import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { resolvePending } from "../../features/support/answerPending";

/**
 * World first S1: (1) the snapshot is the board on every turn of the premiere, the toast, a ceremony and ordinary play; (2) the isolation test: with the opt-in on every message the off-screen society's base map, the shared
 * stream's draw count and the whole engine export (but the player-facing maps) are byte-identical to the same run without it, as long as nothing is held back from the player's room.
 */
const open = (m: string) => ({ messageId: m, worldFirst: true });

async function start(seed: number, user: string) {
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  (reg.sandboxFor(user).session as any).setMinuteMapEnabled(false); // slice S4 moves the player-facing map on game minutes; this test is about the slice under it, so it pins the old re-seat
  return { mcp, sess: reg.sandboxFor(user).session as any };
}
function openCeremony(sess: any): void {
  sess.live.pending = undefined; sess.live.competition = undefined; sess.live.ceremony = undefined; sess.live.champagneCircle = undefined; sess.live.finished = false;
  sess.ceremonyBeat = "nominations"; sess.ceremonyHeld = null;
}
/** The snapshot is the board: here (plus the sleepers, in a whole-house event) equals whereabouts().present. */
function expectSnapshotIsBoard(sess: any, snapshotId: string): void {
  const f = sess.turnFacts({ snapshotId });
  const present = new Set<string>(sess.whereabouts().present.map((p: any) => p.id));
  if (sess.houseEventInSession() !== null) expect(new Set([...f.here, ...f.asleep])).toEqual(present);
  else expect(new Set(f.here)).toEqual(present);
}

describe("the snapshot is the board through the premiere", () => {
  for (const tour of [true, false]) {
    it(`entrances to toast (tour ${tour}), the opt-in on every message`, () => {
      const s = new GameSessionRegistry().sandboxFor(`prem-${tour}`).session as GameSessionAdapter;
      const a = s as any; s.setMinuteMapEnabled(false);
      s.setPremiereEntrancesEnabled(true); s.setBedRushEnabled(true); s.setHouseTourEnabled(tour);
      s.createCharacter({ playerName: "P", seed: 7 });
      let sawEntrance = false;
      for (let i = 1; i <= 30; i++) {
        s.noteMessage({ messageId: `m${i}`, worldFirst: true });
        const v = s.settleWorld({ messageId: `m${i}`, worldFirst: true });
        if (a.live.premiereEntrance?.stage === "entrances") sawEntrance = true;
        if (a.presence.get(a.house.player.id)) expectSnapshotIsBoard(a, v.snapshotId);
        const adv = s.advanceGame(); if (adv.pending) resolvePending(adv.pending, (req) => void s.submitDecision(req));
      }
      expect(sawEntrance).toBe(true);
    });
  }
});

describe("with no move held back, the opt-in leaves the off-screen society byte-identical", () => {
  for (const seed of [41, 58]) {
    it(`seed ${seed}: 60 opted-in messages (ticks, advances, a ceremony that seats the player): base map, stream draws and engine export equal the run without the opt-in`, async () => {
      const run = async (wf: boolean) => {
        const { mcp, sess } = await start(seed, `iso-${seed}`);
        sess.live.playedGame = true;
        let draws = 0;
        const orig = sess.presenceTick.bind(sess);
        sess.presenceTick = (rng?: any) => orig(rng ? new Proxy(rng, { get: (t, k) => typeof t[k] === "function" ? (...x: any[]) => { draws++; return t[k](...x); } : t[k] }) : rng);
        const trace: any[] = []; let held = false;
        for (let i = 1; i <= 60; i++) {
          await mcp.callTool("noteMessage", wf ? open(`m${i}`) : { messageId: `m${i}` });
          if (wf) { expect(sess.deferredRoomMoves.filter((d: any) => d.cause.source !== "plan-walk"), `a move was held back before message ${i}'s settle: the premise of this test`).toEqual([]); const planned = sess.deferredRoomMoves.length; if (planned > 0) held = true; const v = sess.settleWorld(open(`m${i}`)); expect(v.deferredApplied, `message ${i}`).toBeLessThanOrEqual(planned); /* ORW-1444: planned walks are held like any engine move; they move only the player-facing map, never the base the checks below compare */ if (sess.presence.get(sess.house.player.id)) expectSnapshotIsBoard(sess, v.snapshotId); } else sess.whereabouts(); // the board is read in both runs (reading it is not free of side effects)
          if (i === 20) { sess.presence.set(sess.house.player.id, "kitchen"); sess.presenceBase?.set(sess.house.player.id, "kitchen"); openCeremony(sess); sess.gatherForCeremony(true); } // the ceremony seats the player too: a scene change, applied at once
          if (i === 30) { sess.ceremonyBeat = null; sess.ceremonyHeld = null; }
          if (i % 3 === 0) await mcp.callTool("advanceGame", {}).catch(() => undefined);
          if (i % 5 === 0) sess.presenceTick();
          const snap = sess.snapshot();
          const { presence, presenceTenure, presenceZone, npcSightings, lastSeenAt, lastSeenMood, trackedSightings, worldFirst, ...society } = snap as any; // `worldFirst`: the opted-in save's own memory key (S4), absent without the opt-in
          void worldFirst; void presence; void presenceTenure; void presenceZone; void npcSightings; void lastSeenAt; void lastSeenMood; void trackedSightings;
          trace.push({ held, base: JSON.stringify([...(sess.presenceBase ?? [])]), draws, ticks: sess.presenceTickCount, society: JSON.stringify(society) });
        }
        return trace;
      };
      const off = await run(false), on = await run(true);
      for (let t = 0; t < 60; t++) {
        if (on[t].held) break; // ORW-1444: from the first settle that applies a held planned walk the player-facing map (and what it earns) differs by design; the base map and the stream draws are compared up to there
        expect(on[t].base, `base map after message ${t + 1}`).toBe(off[t].base);
        expect(on[t].draws, `shared stream draws after message ${t + 1}`).toBe(off[t].draws);
        expect(on[t].ticks).toBe(off[t].ticks);
        expect(on[t].society, `engine export after message ${t + 1}`).toBe(off[t].society);
      }
    });
  }

  it("an approach writes the base map when it always did, with the opt-in (the first approach, same state)", async () => {
    const make = async (wf: boolean) => {
      const { mcp, sess } = await start(41, `iso-ap`);
      sess.live.playedGame = true;
      await mcp.callTool("noteMessage", wf ? open("m1") : { messageId: "m1" });
      if (wf) sess.settleWorld(open("m1"));
      const w = sess.house.npcs[3].id;
      sess.noteApproach(w, "bond", false, "a word?");
      return { base: JSON.stringify([...sess.presenceBase]), live: JSON.stringify(sess.snapshot().live) };
    };
    expect(await make(true)).toEqual(await make(false));
  });
});
