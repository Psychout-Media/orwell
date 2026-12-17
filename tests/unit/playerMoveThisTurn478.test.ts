import { describe, it, expect, afterEach } from "vitest";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { composeRuntime } from "../../src/composition/runtime";
import { FileSaveStore } from "../../src/adapters/engine/FileSaveStore";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { advancePremiere } from "../support/premiereAdvance";
import { resolvePending } from "../../features/support/answerPending";
import { freeBedIn } from "../../src/engine/bedClaims";
import type { Room } from "../../src/domain/house";

/**
 * ORW-478 (review of #2825): through the REAL runtime (registry, orchestrator, save store) a valid move is handed to the narrator's state on the message it was made for, and only then. The orchestrator's off-screen tick that
 * follows the move's commit used to bump the player's tenure, so a tenure check could never mark "just arrived"; the move is stamped with its message instead. Roles only.
 */
afterEach(() => GameSessionAdapter.setTimeOfDayEnabled(null));

type Live = { champagneCircle?: unknown; playedGame?: boolean; beds?: { owner: Record<string, string>; claims: unknown[] }; premiereEntrance?: { stage?: string } };
const liveOf = (s: GameSessionAdapter) => (s as unknown as { live: Live }).live;
const step = (s: GameSessionAdapter) => { const v = advancePremiere(s); if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req)); };

// ORW-1300 slice 2: the move is a typed bed claim (a fresh claim is a move to that bedroom); no move is read from the player's words.
function start() {
  const dir = mkdtempSync(join(tmpdir(), "orw478-"));
  const rt = composeRuntime({ saveStore: new FileSaveStore(dir), clock: new FakeClock() });
  const s = rt.registry.sandboxFor("pm478").session;
  s.setPremiereEntrancesEnabled(true);
  s.setBedRushEnabled(false);
  s.createCharacter({ playerName: "P", seed: 7 });
  liveOf(s).playedGame = true;
  for (let i = 0; i < 80 && liveOf(s).premiereEntrance?.stage !== "done"; i++) step(s);
  (s as unknown as { ensureBeds(): unknown }).ensureBeds();
  for (let i = 0; i < 60 && s.whereabouts()?.houseEvent; i++) step(s);
  const here = s.whereabouts()!.room;
  const bedroom = (["bedroom-a", "bedroom-b", "bedroom-c"] as Room[]).find((r) => r !== here && freeBedIn((liveOf(s).beds ?? { owner: {}, claims: [] }) as never, r, new Set(s.livingIds())) !== undefined)!;
  return { rt, s, dir, here, bedroom };
}

describe("the player's move belongs to the message it was made on", () => {
  it("a valid move into a claimed bedroom is in the state the front end reads after the commit and the tick, and after another commit", () => {
    const { s, here, bedroom } = start();
    s.noteMessage({ messageId: "m1" });
    const r = s.resolvePlayerMove({ text: "I take a bed", bed: { kind: "claim", room: bedroom } });
    expect(r.playerMove).toMatchObject({ from: here, to: bedroom });
    expect(s.getGameState().playerMove).toMatchObject({ from: here, to: bedroom });
    expect(s.whereabouts()!.room).toBe(bedroom);
    s.noteMessage({ messageId: "m1" }); // a replay of the same message changes nothing
    expect(s.getGameState().playerMove).toMatchObject({ to: bedroom });
  });

  it("the next message whose resolvePlayerMove call never happened (it is fail-soft) is not handed last turn's move", () => {
    const { s, bedroom } = start();
    s.noteMessage({ messageId: "m1" });
    s.resolvePlayerMove({ text: "I take a bed", bed: { kind: "claim", room: bedroom } });
    s.noteMessage({ messageId: "m2" }); // the front end noted the new message; its resolve call failed
    expect(s.getGameState().playerMove, "last turn's move is over").toBeUndefined();
    expect(s.whereabouts()!.room).toBe(bedroom);
  });

  it("a restart restore keeps the move for the same message, and drops it once a later message arrives", () => {
    const { rt, s, dir, bedroom } = start();
    s.noteMessage({ messageId: "m1" });
    s.resolvePlayerMove({ text: "I take a bed", bed: { kind: "claim", room: bedroom } });
    const rt2 = composeRuntime({ saveStore: new FileSaveStore(dir), clock: new FakeClock() });
    const s2 = rt2.registry.sandboxFor("pm478").session;
    expect(s2.getGameState().playerMove).toMatchObject({ to: bedroom });
    s2.noteMessage({ messageId: "m2" });
    expect(s2.getGameState().playerMove).toBeUndefined();
    void rt;
  });

  it("a harness call with no message noted still carries its move (no message to belong to)", () => {
    const { s, bedroom } = start();
    s.resolvePlayerMove({ text: "I take a bed", bed: { kind: "claim", room: bedroom } });
    expect(s.getGameState().playerMove).toMatchObject({ to: bedroom });
  });
});
