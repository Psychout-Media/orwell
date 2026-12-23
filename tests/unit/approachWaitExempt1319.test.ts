import { describe, it, expect, afterEach } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { resolvePending } from "../../features/support/answerPending";

/** ORW-1319 (Coordinator ruling 2026-12-23): a stated wait is exempt from the S4 room-rate bound; normal chat keeps it. Roles only. */
type S = GameSessionAdapter;
type Live = { playedGame?: boolean; interruption?: { npc: string; desire: string }; approachHeld?: true; desireApproachedAt?: Record<string, number> };
const liveRef = (s: S): Live => (s as unknown as { live: Live }).live;
const raw = (s: S) => s as unknown as { worldFirstTurn: unknown; worldFirstMsgNo: number; playerRoomTouches: number[]; minuteMap: boolean; desireApproach(ids: string[]): { capped?: true } | null; roomRateExempt: boolean; house: { npcs: Array<{ id: string }> } };

function parked(seed: number, user: string): S | null {
  GameSessionAdapter.setTimeOfDayEnabled(true);
  const s = new GameSessionRegistry().sandboxFor(user).session as S;
  s.createCharacter({ playerName: "P", seed });
  s.setPerConversationClockEnabled(true); s.setHangOutEnabled(true); s.setDesireClockEnabled(true);
  for (let i = 0; i < 600; i++) {
    const v = s.advanceGame();
    if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req));
    const st = s.getGameState() as { daySchedule?: { due: boolean }; pending?: unknown };
    if (st.daySchedule && st.daySchedule.due === false && !st.pending && liveRef(s).interruption === undefined && (s.snapshot() as unknown as { live: { hoh?: string } }).live.hoh !== undefined) return s;
  }
  return null;
}
afterEach(() => GameSessionAdapter.setTimeOfDayEnabled(false));

describe("ORW-1319 a stated wait is exempt from the S4 room-rate bound", () => {
  it("with the player's room full, a conversation tick shows nothing but a wait's approach roll is not held; the flag never outlives the wait", () => {
    let waitHits = 0, chatHits = 0, checked = 0;
    for (const seed of [3, 5, 8, 11, 13]) {
      const s = parked(seed, `wx${seed}`); if (!s) continue;
      liveRef(s).playedGame = true;
      const r = raw(s); r.minuteMap = true; r.worldFirstTurn = 1; r.worldFirstMsgNo = 100; r.playerRoomTouches = [100, 100]; // the room has had its two
      const ids = r.house.npcs.map((n) => n.id);
      // chat: every pick is held (capped) or none
      for (let i = 0; i < 40; i++) { s.advanceClockPerConversation(); if (liveRef(s).interruption) chatHits++; }
      // a wait: the hang-out roll may bring one in the same full room
      for (let i = 0; i < 12; i++) { const h = s.hangOut({ maxMinutes: 30 } as never) as unknown as { stopReason?: string }; if (h?.stopReason === "npc-approach") waitHits++; }
      expect(!!r.roomRateExempt, `seed ${seed}: the exemption is cleared after the wait`).toBe(false);
      checked++;
    }
    expect(checked).toBeGreaterThan(0);
    expect(chatHits, "chat keeps the bound").toBe(0);
    expect(waitHits, "a wait is not held by the bound").toBeGreaterThan(0);
  }, 300_000);
});
