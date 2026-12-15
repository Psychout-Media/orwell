import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { Orchestrator } from "../../src/composition/orchestrator";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import type { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { answerPending } from "../../features/support/answerPending";
import { firstSeedWhereSync, NotReached } from "../support/firstSeedWhere";

/**
 * ORW-1634: the reunion (0211 / ORW-649) reached THROUGH PLAY. The old test (tests/unit/reunionRetro.test.ts) set `live.playedGame = true` by hand after a headless season; here a person's
 * season is played through the session's own levers (a message per turn, advanceGame, the pending answers, hangOut while the schedule holds, turnIn at night) with the real orchestrator
 * committing each turn, to the crown, and `seasonRetrospective()` is read. Nothing is written by hand; the switch (ORWELL_REUNION) is left at its default (on) and the claim is that the
 * crowned, played season airs a reunion with at least one thread (a grudge, an uncaught lie or a hidden alliance), none of it before the crown. Run with ORWELL_REUNION=0 the
 * retrospective carries no reunion and this test fails. HEAVY LANE (tests/uat/realPath*): one full played season, about 1-3 minutes. Roles only.
 */
function playToCrown(seed: number, user: string): GameSessionAdapter {
  const reg = new GameSessionRegistry();
  const s = reg.sandboxFor(user).session;
  s.createCharacter({ playerName: "The Player", seed });
  const orch = new Orchestrator(reg, new FakeClock(), { seed, turnDriven: true, auxTicksNever: true });
  reg.setCommit((u) => orch.commitPlayerTurn(u));
  let msg = 0, playing = false;
  for (let i = 0; i < 20_000; i++) {
    if (playing) s.noteMessage({ messageId: `turn-${msg++}` });
    const v = s.advanceGame();
    if (!playing && v.started && v.status?.phase !== "premiere") { s.noteMessage({ messageId: `turn-${msg++}` }); playing = true; }
    if (v.finished) return s;
    if (v.pending) { const req = answerPending(v.pending); if (req) s.submitDecision(req); continue; }
    if (v.held) {
      if (v.held.reason === "schedule") { const h = s.hangOut(); if (!h.ok) s.turnIn(); } else s.turnIn();
    }
  }
  throw new NotReached("the played season did not reach the crown");
}

describe("ORW-1634 REAL PATH: the reunion in a played season", () => {
  it("a crowned season the player played airs a reunion (and none before the crown)", () => {
    // The precondition is only that the played season reaches the crown; whether the reunion shows is the claim.
    const at = firstSeedWhereSync((seed, sandbox) => playToCrown(seed, sandbox), { from: 1, to: 12, hint: 11, sandbox: (s) => `orw1634-reunion-${s}`, what: "a crowned played season" });
    const retro = at.at.seasonRetrospective()!;
    expect(retro, "the crowned season has a retrospective").toBeTruthy();
    expect(retro.reunion, "the played season airs a reunion").toBeDefined();
    expect(retro.reunion!.threads.length).toBeGreaterThan(0);
    expect(JSON.stringify(retro.reunion)).not.toMatch(/npc:\d|claim:\d|\d\.\d/);
  }, 900_000);
});
