import { freshTmpDir, testTmpDir, dropTmpDir } from "../support/freshTmpDir";
import { describe, it, expect } from "vitest";
import { cpSync } from "node:fs";
import { join } from "node:path";
import { FileSaveStore } from "../../src/adapters/engine/FileSaveStore";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER } from "../../src/domain/ids";
import type { LiveSeasonState } from "../../src/engine/liveSeason";
import { resolvePending } from "../../features/support/answerPending";

/**
 * ORW-291 slice (C) - THE FINALE. The Final HOH's three comp parts and the jury's statements / questions / ballots were ALREADY separate advances (one comp per part,
 * one beat per statement / answer / ballot / winner); the one COLLAPSED beat was the Final HOH's own eviction (an NPC Final HOH decided and evicted inside a single advance).
 * It is now a staged ceremony (decision -> result; the player-Final-HOH's choice is the binding first step), played games only. Roles only.
 */
type Any = Record<string, any>;
const dir = (): string => testTmpDir("orwell-fin-");   // per test (the memoised finale save below is file-scoped)
const boot = (d: string, seed: number, played: boolean): Any => {
  const s = new GameSessionRegistry(new FileSaveStore(d)).sandboxFor("u").session as unknown as Any;
  s.createCharacter({ playerName: "P", seed });
  s.setFinalHohThreePartEnabled(true);
  s.setOwnViewEnabled(false); // ORW-574: this file pins the ceremony's STRUCTURE, not who an NPC Final HOH evicts; the own view (played games) steers that choice
  if (played) s.noteMessage({ messageId: "m1" });
  s.scheduleGateBypass = true;
  return s;
};
const reload = (d: string): Any => new GameSessionRegistry(new FileSaveStore(d)).sandboxFor("u").session as unknown as Any;

/** Drive until the Final HOH is crowned (beat final-eviction, nothing pending) with the player still in; returns null if the player left earlier. */
function toFinalEviction(s: Any): LiveSeasonState | null {
  for (let i = 0; i < 9000; i++) {
    const live = s.live as LiveSeasonState;
    if (live.finished) return null;
    if (live.beat === "final-eviction" && !live.pending && !live.ceremony) return live.active.includes(PLAYER) ? live : null;
    const v = s.advanceGame();
    if (v.pending) resolvePending(v.pending, (r: any) => void s.submitDecision(r));
  }
  return null;
}
/** ORW-1088: the NPC-HOH tests need a Final 3 where at least one NPC, as Final HOH, would evict the OTHER NPC (read the same way `seatedAt` reads it, goals zeroed); otherwise the player leaves and there is nothing to watch. */
function someNpcKeepsThePlayer(s: Any, live: LiveSeasonState): boolean {
  (s as { agendaPullOf: unknown }).agendaPullOf = () => ({ value: 0 });
  const others = live.active.filter((h) => h !== PLAYER);
  return others.some((h) => s.finalHohMindChoice(h, live.active.filter((x) => x !== h), live.evictionOrder.slice(7)) !== PLAYER);
}
const memo = new Map<string, { d: string; seed: number }>();
/** A season replay is slow, so each (played) variant is driven to the crowned Final HOH ONCE and copied per test. */
function seatedAt(hoh: "player" | "npc", played = true): { s: Any; live: LiveSeasonState; d: string; seed: number } {
  const key = String(played);
  if (!memo.has(key)) {
    // ORW-1088 / ORW-1100: the first seed whose Final 3 keeps the player for an NPC Final HOH is tried first (10 played, 11 headless (ORW-985: 17 no longer keeps the player, so the scan walked 11 full seasons, ~150 s; 11 is the seed that scan settled on), re-scanned after the gameplay merges moved the old 16/21; the scan walked up to ten full seasons, about 130 s); the range stays as it was and still decides.
    const hint = played ? 10 : 11;
    for (const seed of [hint, ...Array.from({ length: 25 }, (_, i) => i + 1).filter((x) => x !== hint)]) {
      if (memo.has(key)) break;
      const d = freshTmpDir("orwell-fin-");   // shared by every test of the file: removed at the end of the file
      const s0 = boot(d, seed, played);
      const lv = toFinalEviction(s0);
      if (lv && someNpcKeepsThePlayer(s0, lv)) memo.set(key, { d, seed });
      else dropTmpDir(d);                      // a rejected seed's full-season save goes at once
    }
  }
  const m = memo.get(key);
  if (!m) throw new Error("no seed kept the player in the Final 3");
  const d = dir(); cpSync(m.d, d, { recursive: true });
  const s = reload(d);
  s.setFinalHohThreePartEnabled(true); s.scheduleGateBypass = true; s.setOwnViewEnabled(false);
  const live = s.live as LiveSeasonState;
  const others = live.active.filter((h) => h !== PLAYER);
  if (hoh === "npc") (s as { agendaPullOf: unknown }).agendaPullOf = () => ({ value: 0 }); // ORW-314: this file pins the CEREMONY'S STRUCTURE, not who the NPC HOH evicts; goals drive that choice now, so the pull is zeroed here ...
  // ... and the Final HOH is the NPC whose own read evicts the OTHER NPC (an NPC HOH that evicts the player is a different, correct branch: the player leaves, nothing is left to watch).
  const evictsPlayer = (h: string): boolean => s.finalHohMindChoice(h, live.active.filter((x) => x !== h), live.evictionOrder.slice(7)) === PLAYER;
  live.hoh = hoh === "player" ? PLAYER : others.find((h) => !evictsPlayer(h)) ?? others[0]!;
  return { s, live, d, seed: m.seed };
}
const find = seatedAt;
/** ORW-1195: play the finale-night send-off to its close (the player's own goodbye / exit interview are answered through submitDecision); returns the beats it produced, in order. */
function sendOffEvents(s: Any, live: LiveSeasonState): Any[] {
  const out: Any[] = [];
  for (let i = 0; i < 12 && live.ceremony; i++) {
    const v = s.advanceGame();
    if (v.event) out.push(v.event);
    if (v.pending && v.pending.kind !== "ceremony-step") resolvePending(v.pending, (r: any) => { const w = s.submitDecision(r); if (w.event) out.push(w.event); });
  }
  expect(live.ceremony).toBeUndefined();
  return out;
}
const sendOffBeats = (s: Any, live: LiveSeasonState): string[] => sendOffEvents(s, live).map((e) => e.beat);

describe("the Final HOH's eviction as a staged ceremony - NPC Final HOH", () => {
  // ORW-955: vitest 2 never enforced the 30 s limit on synchronous tests; this keeps that behaviour explicit
  it("decision (names nothing) -> result (publishes, once) -> closes; beatSeq bumps per step; the house event holds throughout", { timeout: 120_000 }, () => {
    const { s, live } = find("npc");
    const before = [...live.active];
    const a = s.advanceGame();
    expect(a.event).toBeNull();
    expect(a.pending).toMatchObject({ kind: "ceremony-step", binding: false, ceremony: { kind: "final-eviction", step: 1, of: 5, stepId: "decision" } }); // ORW-1195: result + two goodbyes + the exit interview
    expect(live.active).toEqual(before); // nothing decided in public yet
    expect(JSON.stringify(a.pending)).not.toMatch(/evict(s|ed) /);
    expect(s.houseEventInSession()).toMatchObject({ kind: "eviction" });
    const b = s.advanceGame();
    expect(b.beatSeq).toBeGreaterThan(a.beatSeq);
    expect(b.event).toMatchObject({ beat: "final-eviction" });
    expect(b.pending).toMatchObject({ kind: "ceremony-step", ceremony: { stepId: "result", step: 2, of: 5 } });
    expect(live.active.length).toBe(2);
    expect(live.beat).toBe("finale");
    const c = s.advanceGame();
    expect(c.beatSeq).toBeGreaterThan(b.beatSeq);
    expect(c.event?.beat).not.toBe("final-eviction");
    // ORW-1195 (Ryne 2026-12-01): the evictee's goodbyes and exit interview follow the result, then the ceremony closes
    expect([c.event?.beat, ...sendOffBeats(s, live)]).toContain("exit-interview");
    expect(live.ceremony).toBeUndefined();
  });

  it("a ceremony step is refused by submitDecision; a stale beatSeq is refused before any write", () => {
    const { s, live } = find("npc");
    const a = s.advanceGame();
    expect(() => s.submitDecision({ kind: "ceremony-step" })).toThrow();
    expect(() => s.advanceGame({ expectedBeatSeq: a.beatSeq - 1 })).toThrow();
    expect(live.active.length).toBe(3);
  });

  it("restart mid-ceremony resumes the same step and lands the same evictee as an uninterrupted run", () => {
    const { s, live, d } = find("npc");
    const a = s.advanceGame();
    expect(a.pending.ceremony.stepId).toBe("decision");
    const r = reload(d);
    expect((r.live as LiveSeasonState).ceremony).toMatchObject({ kind: "final-eviction", at: 0 });
    const rb = r.advanceGame();
    const other = seatedAt("npc");
    other.s.advanceGame();
    const ob = other.s.advanceGame();
    expect(rb.event.content).toBe(ob.event.content);
    expect(s.advanceGame().event.content).toBe(ob.event.content);
    expect(live.finished).toBe(false);
  });

  // ORW-955: vitest 2 never enforced the 30 s limit on synchronous tests; this keeps that behaviour explicit
  it("headless (not a played game) keeps the one-beat resolution", { timeout: 120_000 }, () => {
    const { s, live } = find("npc", false);
    const a = s.advanceGame();
    expect(a.event).toMatchObject({ beat: "final-eviction" });
    expect(live.ceremony).toBeUndefined();
    expect(live.active.length).toBe(2);
  });

  it("the evictee is decided once at the ceremony's opening and published unchanged", () => {
    const { s, live } = find("npc");
    s.advanceGame();
    const decided = live.ceremony!.finalEvictee;
    expect(decided).toBeDefined();
    const b = s.advanceGame();
    expect(b.event.participants.map((p: Any) => p.id)[1]).toBe(decided);
    expect(live.active).not.toContain(decided);
  });
});

describe("the Final HOH's eviction as a staged ceremony - player is the Final HOH", () => {
  it("the choice is the binding first step; the result step publishes it; Continue closes", () => {
    const { s, live } = find("player");
    const a = s.advanceGame();
    expect(a.pending).toMatchObject({ kind: "final-eviction", ceremony: { kind: "final-eviction", step: 1, of: 5, stepId: "choose" } });
    expect(() => s.submitDecision({ kind: "final-eviction", vote: PLAYER })).toThrow();
    expect(live.active.length).toBe(3);
    const pick = a.pending.options[0].id;
    const b = s.submitDecision({ kind: "final-eviction", vote: pick, expectedBeatSeq: a.beatSeq });
    expect(b.event).toMatchObject({ beat: "final-eviction" });
    expect(b.event.participants.map((p: Any) => p.id)).toEqual([PLAYER, pick]);
    expect(b.pending).toMatchObject({ kind: "ceremony-step", ceremony: { stepId: "result" } });
    expect(() => s.submitDecision({ kind: "final-eviction", vote: pick, expectedBeatSeq: a.beatSeq })).toThrow(); // stale
    sendOffBeats(s, live); // ORW-1195: the send-off (goodbyes; the player's own goodbye is theirs) then the exit interview, then it closes
    expect(live.ceremony).toBeUndefined();
    expect(live.beat).toBe("finale");
  });
});

describe("the Final HOH's eviction - the player is the one evicted", () => {
  it("publishes at the result step with nothing left to watch (no stranded ceremony-step)", () => {
    const base = seatedAt("npc");
    let checked = false;
    for (const hoh of base.live.active.filter((h) => h !== PLAYER)) {
      const t = seatedAt("npc"); t.live.hoh = hoh;
      t.s.advanceGame(); const v = t.s.advanceGame();
      if (v.event?.participants?.[1]?.id === PLAYER) {
        playerSendOff(t.s, t.live); // ORW-1195: no stranded step - the send-off is the player's own decisions, then it closes
        checked = true;
      }
    }
    if (!checked) { // the rival read never picked the player from this seat: force it (the commit path is the same)
      const t = seatedAt("npc"); t.s.advanceGame(); t.live.ceremony!.finalEvictee = PLAYER;
      const v = t.s.advanceGame();
      expect(v.event.participants.map((p: Any) => p.id)).toContain(PLAYER);
      playerSendOff(t.s, t.live);
    }
  });

  // ORW-1195 (Ryne 2026-12-01): the player evictee gets the same goodbye / exit-interview decision as on any eviction
  it("the player's exit interview is their own pending decision after the goodbyes; recorded in exitInterviews", () => {
    const t = seatedAt("npc"); t.s.advanceGame(); t.live.ceremony!.finalEvictee = PLAYER;
    t.s.advanceGame(); // result: the player is out
    expect(t.live.active).not.toContain(PLAYER);
    const beats: string[] = [];
    let v: Any = {};
    for (let i = 0; i < 4 && t.live.pending?.kind !== "exit-interview"; i++) { v = t.s.advanceGame(); beats.push(v.event?.beat); }
    expect(beats.slice(0, 2)).toEqual(["eviction-goodbye", "eviction-goodbye"]);
    expect(t.live.pending).toMatchObject({ kind: "exit-interview", evictee: PLAYER });
    expect(t.live.exitInterviews?.some((x) => x.evictee === PLAYER)).toBeFalsy();
    const r = t.s.submitDecision({ kind: "exit-interview", vote: "gracious", expectedBeatSeq: v.beatSeq });
    expect(r.event).toMatchObject({ beat: "exit-interview" });
    expect(t.live.exitInterviews?.find((x) => x.evictee === PLAYER)).toMatchObject({ stance: "gracious" });
    expect(t.live.ceremony).toBeUndefined(); // the exit interview was the last step
    for (let i = 0; i < 400 && !t.live.finished; i++) { const w = t.s.advanceGame(); if (w.pending) resolvePending(w.pending, (q: any) => void t.s.submitDecision(q)); }
    expect(t.s.seasonRetrospective().exitInterviews.map((x: Any) => x.evictee.id)).toContain(PLAYER);
  });
});

/** ORW-1195: after the player is evicted by the Final HOH, drive the send-off to its end through the player's own decisions; the ceremony closes with nothing stranded. */
function playerSendOff(s: Any, live: LiveSeasonState): void {
  for (let i = 0; i < 8 && (live.ceremony || live.pending); i++) {
    if (live.pending && live.pending.kind !== "ceremony-step") resolvePending(live.pending as never, (r: any) => void s.submitDecision(r));
    else s.advanceGame();
  }
  expect(live.ceremony).toBeUndefined();
  expect(live.pending).toBeUndefined();
}

describe("ORW-1195 (Ryne 2026-12-01) - the third-place houseguest's send-off on finale night", () => {
  it("an NPC evictee gets goodbye messages and an exit interview after the result and is listed in the season review", () => {
    const { s, live } = find("npc");
    s.advanceGame(); // decision
    const b = s.advanceGame(); // result
    const evictee = b.event.participants.map((p: Any) => p.id)[1] as string;
    expect(evictee).not.toBe(PLAYER);
    expect((live.exitInterviews ?? []).some((x) => x.evictee === evictee)).toBe(true);
    const beats = sendOffEvents(s, live);
    expect(beats.map((e) => e.beat)).toEqual(["eviction-goodbye", "eviction-goodbye", "exit-interview"]); // two goodbyes (the player's is their own decision) then the interview
    expect(beats.every((e) => e.participants.some((p: Any) => p.id === evictee))).toBe(true);
    expect(live.mannerByEvictee?.[evictee] && Object.keys(live.mannerByEvictee[evictee]!).length).toBe(2); // both finalists' goodbyes folded into the manner
    for (let i = 0; i < 400 && !live.finished; i++) { const v = s.advanceGame(); if (v.pending) resolvePending(v.pending, (q: any) => void s.submitDecision(q)); }
    expect(live.finished).toBe(true);
    expect(s.seasonRetrospective().exitInterviews.map((x: Any) => x.evictee.id)).toContain(evictee);
    expect(live.exitInterviews!.filter((x) => x.evictee === evictee).length).toBe(1); // once
  });

  it("a surviving player's goodbye to the third-place evictee is their own decision, last", () => {
    const { s, live } = find("player");
    const a = s.advanceGame();
    const pick = a.pending.options[0].id;
    s.submitDecision({ kind: "final-eviction", vote: pick, expectedBeatSeq: a.beatSeq });
    let sawPlayerGoodbye = false;
    for (let i = 0; i < 8 && live.ceremony; i++) {
      const v = s.advanceGame();
      if (v.pending?.kind === "goodbye-message") {
        sawPlayerGoodbye = true;
        expect(v.pending.evictee.id).toBe(pick);
        const r = s.submitDecision({ kind: "goodbye-message", vote: "warm", expectedBeatSeq: v.beatSeq });
        expect(r.event).toMatchObject({ beat: "eviction-goodbye" });
      }
    }
    expect(sawPlayerGoodbye).toBe(true);
    expect(live.ceremony).toBeUndefined();
    expect(live.exitInterviews!.some((x) => x.evictee === pick)).toBe(true);
  });
});

describe("the jury reveal - one ballot per advance, then the winner (unchanged, pinned)", () => {
  it("'the jury casts their votes' -> one public ballot per advance (beatSeq bumps) -> the winner only after the last", () => {
    const r = find("npc");
    const { s, live } = r;
    const views: Any[] = [];
    for (let i = 0; i < 400 && !live.finished; i++) {
      const v = s.advanceGame();
      views.push(v);
      if (v.pending && v.pending.kind !== "ceremony-step") resolvePending(v.pending, (q: any) => void s.submitDecision(q));
    }
    const ballots = views.filter((v) => v.event?.beat === "finale-reveal");
    const win = views.findIndex((v) => v.event?.beat === "finale-result");
    expect(ballots.length).toBeGreaterThan(0);
    expect(new Set(ballots.map((v) => v.beatSeq)).size).toBe(ballots.length);
    expect(views.slice(0, win).filter((v) => v.event?.beat === "finale-reveal").length).toBe(ballots.length); // no ballot after the winner
    expect(views.slice(0, views.findIndex((v) => v.event?.beat === "finale-reveal")).some((v) => v.event?.beat === "finale-result")).toBe(false);
    expect(live.winner).toBeDefined();
    // each ballot names a juror and one of the two finalists only
    for (const b of ballots) expect(live.finale!.finalists).toContain(b.event.participants[1].id);
  });
});
