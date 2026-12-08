import { HANGOUT } from "../../src/engine/hangOut";
import { describe, it, expect, afterEach } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { McpServer } from "../../src/adapters/mcp/McpServer";
import { EngineCommandsAdapter } from "../../src/adapters/engine/EngineCommandsAdapter";
import { PLAYER_TOOLS } from "../../src/surfaces/tools/registry";
import { buildSandbox } from "../support/sandbox";
import { hoursUntilDue } from "../../src/engine/daySchedule";
import { resolvePending } from "../../features/support/answerPending";

/** "Hang out until X" through the REAL session: every stop reason, the event clamp, flag-off/clock-off no-ops, determinism, persistence, MCP boundary. Roles only. */
type S = GameSessionAdapter;
type Live = { nightDepth?: number; hangOutLog?: unknown[]; hangOutCount?: number };

/** A started, clock-on game parked on a not-yet-due milestone (so there is a scheduled event to clamp to). */
function parked(seed: number, user = `ho${seed}`, afterFirstCeremony = false): S | null {
  GameSessionAdapter.setTimeOfDayEnabled(true);
  const s = new GameSessionRegistry().sandboxFor(user).session as S;
  s.createCharacter({ playerName: "P", seed });
  s.setDesireClockEnabled(false); s.setWantMovementEnabled(false); s.setMorningApproachEnabled(false); s.setMoodApproachEnabled(false); s.setApproachMemoryEnabled(false); s.setNpcTellsEnabled(false); // explicit OFF: these default ON now and re-time the hang-out stops this fixture counts
  s.setPerConversationClockEnabled(true);
  s.setHangOutEnabled(true);
  for (let i = 0; i < 600; i++) {
    const v = s.advanceGame();
    if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req));
    const st = s.getGameState() as { daySchedule?: { due: boolean } };
    if (st.daySchedule && st.daySchedule.due === false && ((s.snapshot() as unknown as { live: { dayNumber?: number } }).live.dayNumber ?? 1) >= 2 && !(s.getGameState() as { pending?: unknown }).pending && (!afterFirstCeremony || (s.snapshot() as unknown as { live: { hoh?: string } }).live.hoh !== undefined)) return s;
  }
  return null;
}
const live = (s: S): Live => (s.snapshot() as unknown as { live: Live }).live;
afterEach(() => GameSessionAdapter.setTimeOfDayEnabled(false));

describe("hangOut lever", () => {
  it("flag off: ok:false and ZERO state change (byte-identical)", () => {
    const s = parked(3)!; s.setHangOutEnabled(false);
    const before = JSON.stringify(s.snapshot());
    expect(s.hangOut()).toMatchObject({ ok: false, reason: "disabled", beats: 0 });
    expect(JSON.stringify(s.snapshot())).toBe(before);
  });
  it("clock off: ok:false and ZERO state change", () => {
    const s = parked(3)!; s.setPerConversationClockEnabled(false);
    const before = JSON.stringify(s.snapshot());
    expect(s.hangOut()).toMatchObject({ ok: false, reason: "clock-off" });
    expect(JSON.stringify(s.snapshot())).toBe(before);
  });
  it("no game: ok:false", () => {
    const s = new GameSessionRegistry().sandboxFor("ho-none").session as S; s.setHangOutEnabled(true);
    expect(s.hangOut()).toMatchObject({ ok: false, reason: "no-game" });
  });
  it("runs beats of 15-30 min stretched or cut by the company (ORW-889), never past the scheduled event, and records the stop", () => {
    let checked = 0;
    for (const seed of [3, 5, 8, 11]) {
      const s = parked(seed); if (!s) continue;
      const h0 = live(s).nightDepth!;
      const r = s.hangOut();
      expect(r.ok).toBe(true);
      expect(r.beats).toBeGreaterThan(0);
      expect(r.beats).toBeLessThanOrEqual(8);
      expect(r.minutes).toBeGreaterThanOrEqual(15 * HANGOUT.paceMin * r.beats - 1);
      expect(r.minutes).toBeLessThanOrEqual(30 * HANGOUT.paceMax * r.beats + 1);
      const st = s.getGameState() as { daySchedule?: { due: boolean } };
      if (r.stopReason === "event-due") expect(st.daySchedule?.due).toBe(true);
      else expect(st.daySchedule?.due).toBe(false); // never fires/skips an event
      expect(live(s).nightDepth!).toBeGreaterThan(h0);
      expect(live(s).hangOutLog).toHaveLength(1);
      expect(live(s).hangOutCount).toBe(1);
      checked++;
    }
    expect(checked).toBeGreaterThan(0);
  });
  it("repeated hang-outs reach the event and STOP there (event-due), without overshooting it", () => {
    const s = parked(5)!;
    let last = s.hangOut();
    for (let i = 0; i < 40 && last.stopReason !== "event-due" && last.stopReason !== "bedtime"; i++) last = s.hangOut();
    expect(["event-due", "bedtime"]).toContain(last.stopReason);
    if (last.stopReason === "event-due") expect((s.getGameState() as { daySchedule?: { due: boolean } }).daySchedule?.due).toBe(true);
    // once due: a further call fires nothing and spends nothing
    const again = s.hangOut();
    if (last.stopReason === "event-due") expect(again).toMatchObject({ ok: true, stopReason: "event-due", beats: 0, minutes: 0 });
  });
  it("every stop reason is reachable and each carries only public detail", () => {
    const seen = new Set<string>();
    for (let seed = 1; seed <= 200 && seen.size < 4; seed++) {
      const s = parked(seed, `ho${seed}x`, true); if (!s) continue;
      for (let i = 0; i < 12; i++) {
        const r = s.hangOut(); seen.add(r.stopReason!);
        if (r.stopReason === "npc-approach") expect(typeof r.detail?.npc).toBe("string");
        if (r.stopReason === "pulled") expect(["diary-room", "production"]).toContain(r.detail?.by);
        if (r.stopReason === "observed") { expect(r.detail?.who?.length).toBeGreaterThan(0); expect(JSON.stringify(r.detail)).not.toMatch(/npc-\d|[0-9]\.[0-9]/); }
        if (r.stopReason === "event-due" || r.stopReason === "bedtime") break;
      }
    }
    for (const reason of ["event-due", "npc-approach", "pulled", "observed"]) expect(seen, `stop reason ${reason} reached`).toContain(reason);
  });
  it("stop: bedtime - already late => no beats; nearing midnight => stops at it; 8pm is NOT bedtime (max-beats is pinned in the pure runner)", () => {
    const s = parked(3)!;
    // Park the clock just before the night threshold with the event comfortably not due (the next day's milestone).
    const snap = s.snapshot() as unknown as { live: Live & { timeOfDay?: string } };
    snap.live.nightDepth = 23.9;
    const c = new GameSessionRegistry().sandboxFor("ho-bed").session as S; c.setHangOutEnabled(true); c.setPerConversationClockEnabled(true);
    GameSessionAdapter.setTimeOfDayEnabled(true);
    c.restore(snap as unknown as Parameters<S["restore"]>[0]);
    const r = c.hangOut();
    // ORW-68: pinned to the ONE reason this parked state yields (it was a five-way any-of). The next milestone is already due at 23.9h, so event-due wins on priority (event-due > pulled > approach > observed > bedtime) before any beat; bedtime itself is pinned in the pure runner (hangOut.test.ts).
    expect({ stopReason: r.stopReason, beats: r.beats }).toEqual({ stopReason: "event-due", beats: 0 });
    const late = JSON.parse(JSON.stringify(snap)); late.live.nightDepth = 24.5;
    const d = new GameSessionRegistry().sandboxFor("ho-bed2").session as S; d.setHangOutEnabled(true); d.setPerConversationClockEnabled(true);
    d.restore(late);
    const r2 = d.hangOut();
    expect(r2.beats).toBe(0);
    expect(["bedtime", "event-due"]).toContain(r2.stopReason);
    // 8pm-midnight is prime social time: a mid-evening hang-out is NOT stopped as bedtime up front.
    const eve = JSON.parse(JSON.stringify(snap)); eve.live.nightDepth = 20.5;
    const e = new GameSessionRegistry().sandboxFor("ho-bed3").session as S; e.setHangOutEnabled(true); e.setPerConversationClockEnabled(true);
    e.restore(eve);
    const r3 = e.hangOut();
    expect(r3.beats > 0 || r3.stopReason === "event-due").toBe(true); // never an up-front "bedtime" at 8:30pm
  });
  it("ORW-392: week-1 premiere night at 22h never yields event-due (the HOH event is tomorrow); a state just before a genuinely due event still does", () => {
    GameSessionAdapter.setTimeOfDayEnabled(true);
    const night = new GameSessionRegistry().sandboxFor("ho-premiere-night").session as unknown as S & { setPremiereEntrancesEnabled(b: boolean): void; gameStatus(): { timeOfDay?: string }; noteMessage(a: { messageId: string }): unknown };
    night.setPremiereEntrancesEnabled(true);
    night.createCharacter({ playerName: "P", seed: 5 });
    night.setPerConversationClockEnabled(true); night.setHangOutEnabled(true);
    for (let i = 0; i < 40 && (night.getGameState() as { phase: string }).phase === "premiere"; i++) { const v = night.advanceGame(); if (v.pending) resolvePending(v.pending, (req) => void night.submitDecision(req)); } // resolve decisions: a pending one makes hangOut() refuse and the loop below would assert nothing
    for (let i = 0; i < 400 && !["night", "late-night"].includes(night.gameStatus().timeOfDay ?? ""); i++) night.noteMessage({ messageId: `m${i}` });
    (night.snapshot() as unknown as { live: Live }).live.nightDepth = 22;
    expect((night.getGameState() as { daySchedule?: { due: boolean } }).daySchedule?.due).toBe(false);
    for (let i = 0; i < 6; i++) {
      const r = night.hangOut();
      expect(r.ok, "the hang-out runner ran (a refusal has no stopReason)").not.toBe(false);
      expect(r.stopReason, "the runner reported a stop reason").toBeDefined();
      expect(r.stopReason, "the premiere-night event is tomorrow, never due tonight").not.toBe("event-due");
      if (r.stopReason === "bedtime") break;
    }
    // A genuinely due event still stops the hang-out: park a day game a few seconds short of the milestone's hour.
    const s = parked(5, "ho-due")!;
    const snap = JSON.parse(JSON.stringify(s.snapshot())) as { live: Live & { beat?: string } };
    const target = (s.getGameState() as { daySchedule?: { minutesUntil: number } }).daySchedule!.minutesUntil;
    // `minutesUntil` rounds UP to whole minutes, so the exact gap is in (target-1, target] minutes. Step (target-3) whole minutes plus 12 s: the gap is then a NON-whole number of minutes
    // between 1.8 and 2.8, past the runner's sub-minute "that IS the event" guard, so a beat really runs and the exact clamp is what stops it (a minute-rounded probe overshoots here).
    snap.live.nightDepth = snap.live.nightDepth! + Math.max(0, target - 3) / 60 + 0.2 / 60;
    const exactTarget = snap.live.nightDepth + hoursUntilDue(snap.live as unknown as Parameters<typeof hoursUntilDue>[0])!; // the hour the event is due, exact
    const d = new GameSessionRegistry().sandboxFor("ho-due2").session as S; d.setHangOutEnabled(true); d.setPerConversationClockEnabled(true);
    d.setDesireClockEnabled(false); d.setWantMovementEnabled(false); d.setMorningApproachEnabled(false); d.setMoodApproachEnabled(false); d.setApproachMemoryEnabled(false); d.setNpcTellsEnabled(false);
    GameSessionAdapter.setTimeOfDayEnabled(true);
    d.restore(snap as unknown as Parameters<S["restore"]>[0]);
    expect(d.hangOut().stopReason).toBe("event-due");
    expect((d.getGameState() as { daySchedule?: { due: boolean } }).daySchedule?.due).toBe(true);
    expect(live(d).nightDepth!, "the clamp stops AT the event, not up to a minute past it").toBeLessThanOrEqual(exactTarget + 1e-6);
  });
  it("pulled fires at most once per in-game day", () => {
    for (let seed = 1; seed <= 30; seed++) {
      const s = parked(seed, `ho${seed}y`, true); if (!s) continue;
      let pulls = 0;
      for (let i = 0; i < 30; i++) { const r = s.hangOut(); if (r.stopReason === "pulled") pulls++; if (r.stopReason === "event-due" || r.stopReason === "bedtime") break; }
      expect(pulls).toBeLessThanOrEqual(1);
    }
  });
  it("is deterministic for a seed and survives a snapshot/restore", () => {
    const a = parked(5)!, b = parked(5, "ho5b")!;
    expect(a.hangOut()).toEqual(b.hangOut());
    const snap = a.snapshot();
    const c = new GameSessionRegistry().sandboxFor("ho5c").session as S; c.setHangOutEnabled(true); c.setPerConversationClockEnabled(true);
    c.setDesireClockEnabled(false); c.setWantMovementEnabled(false); c.setMorningApproachEnabled(false); c.setMoodApproachEnabled(false); c.setApproachMemoryEnabled(false); c.setNpcTellsEnabled(false); // the SAME flags `parked` pins (the restored session must run the same layers as the original)
    GameSessionAdapter.setTimeOfDayEnabled(true);
    c.restore(snap);
    expect(live(c).hangOutCount).toBe(1);
    expect(c.hangOut()).toEqual(a.hangOut()); // the persisted counter keeps the side stream aligned
  });
  it("refuses while a decision is pending (no state change)", () => {
    const s = parked(3)!;
    for (let i = 0; i < 600 && !(s.getGameState() as { pending?: unknown }).pending; i++) { const v = s.advanceGame(); if (v.finished) break; }
    if (!(s.getGameState() as { pending?: unknown }).pending) return;
    const before = JSON.stringify(s.snapshot());
    expect(s.hangOut()).toMatchObject({ ok: false, reason: "pending-decision" });
    expect(JSON.stringify(s.snapshot())).toBe(before);
  });
  it("the orchestrator's follow-up per-conversation step is skipped ONCE after a hang-out", () => {
    const s = parked(3)!;
    s.hangOut();
    const h = live(s).nightDepth!;
    s.advanceClockPerConversation(); expect(live(s).nightDepth).toBe(h); // skipped once
    s.advanceClockPerConversation(); expect(live(s).nightDepth!).toBeGreaterThan(h); // then normal again
  });
});

describe("hangOut isolation (AMEND time-stack v2 #6)", () => {
  it("does not perturb the comp/vote random stream: after a hang-out the season plays out EXACTLY as a twin that merely has the same clock hour", () => {
    let checked = 0;
    for (const seed of [3, 5, 8]) {
      const a = parked(seed, `iso${seed}a`);
      if (!a) continue;
      a.hangOut();
      const snapA = JSON.parse(JSON.stringify(a.snapshot())) as { live: Live & Record<string, unknown> };
      // The twin: the SAME snapshot minus every hang-out artefact - same clock hour, no counter/log/pull-day, so any divergence can only come from a perturbed rng.
      const snapB = JSON.parse(JSON.stringify(snapA)) as typeof snapA;
      delete snapB.live.hangOutCount; delete snapB.live.hangOutLog; delete snapB.live.hangOutPulledDay;
      const play = (snap: typeof snapA, user: string) => {
        const g = new GameSessionRegistry().sandboxFor(user).session as S;
        GameSessionAdapter.setTimeOfDayEnabled(true);
        g.setPerConversationClockEnabled(true); g.setHangOutEnabled(true);
        g.restore(snap as unknown as Parameters<S["restore"]>[0]);
        for (let i = 0; i < 6000; i++) { const v = g.advanceGame(); if (v.pending) resolvePending(v.pending, (req) => void g.submitDecision(req)); if (v.finished) break; }
        const l = (g.snapshot() as unknown as { live: { evictionOrder: unknown; winner: unknown } }).live;
        return { order: l.evictionOrder, winner: l.winner };
      };
      expect(play(snapA, `iso${seed}c`)).toEqual(play(snapB, `iso${seed}d`));
      checked++;
    }
    expect(checked).toBeGreaterThan(0);
  });
  it("a hang-out never fires an event early: the board's due flag only flips at/after the scheduled hour", () => {
    for (const seed of [3, 5, 8, 11]) {
      const s = parked(seed); if (!s) continue;
      for (let i = 0; i < 30; i++) {
        const before = (s.getGameState() as { daySchedule?: { due: boolean }; phase: string });
        const r = s.hangOut();
        const after = (s.getGameState() as { daySchedule?: { due: boolean }; phase: string });
        expect(after.phase, "a hang-out never advances the loop").toBe(before.phase);
        if (r.stopReason !== "event-due") expect(after.daySchedule?.due).toBe(false);
        if (r.stopReason === "event-due" || r.stopReason === "bedtime") break;
      }
    }
  });
});

describe("hangOut over the MCP boundary", () => {
  it("is a player tool and dispatches (not 'not available'); bad maxBeats is refused", async () => {
    expect(PLAYER_TOOLS.map((t) => t.name)).toContain("hangOut");
    const sb = buildSandbox(1);
    const session = new GameSessionAdapter();
    const commands = new EngineCommandsAdapter(sb.engine.events, sb.engine.knowledge);
    const server = new McpServer("player", { player: sb.player, admin: sb.admin, summary: sb.summary, commands, session });
    const res = (await server.callTool("hangOut", {})) as { ok: boolean; reason?: string };
    expect(res.ok).toBe(false); // flag off / no game - but it dispatched
    await expect(server.callTool("hangOut", { maxBeats: 0 })).rejects.toThrow();
  });
});

describe("hangOut lever stated target (ORW-445)", () => {
  it("maxMinutes: 120 runs about two hours; untilBandEnd stops at the next part-of-day edge; the MCP boundary rejects junk", () => {
    const s = parked(5)!;
    const h0 = live(s).nightDepth!;
    const r = s.hangOut({ maxMinutes: 120 });
    expect(r.ok).toBe(true);
    if (r.stopReason === "max-beats") expect(r.minutes).toBe(120);
    else { expect(r.minutes).toBeLessThanOrEqual(120); expect(["event-due", "pulled", "npc-approach", "observed", "bedtime"]).toContain(r.stopReason); }
    expect(live(s).nightDepth! - h0).toBeLessThanOrEqual(2 + 1e-6);
    const t = parked(5, "ho-band")!;
    const h1 = live(t).nightDepth!;
    const edge = [12, 16, 20, 24].find((e) => e > h1 + 1e-6)!;
    const rb = t.hangOut({ untilBandEnd: true });
    expect(rb.ok).toBe(true);
    expect(live(t).nightDepth!).toBeLessThanOrEqual(edge + 1e-6);
    // review of #2772: the stop itself, not only an upper bound: it ends because the target was met (or for a named interrupt), and a met target lands ON the edge or the 180-minute cap
    if (rb.stopReason === "max-beats") expect(Math.abs(live(t).nightDepth! - edge) < 1e-3 || rb.minutes === 180).toBe(true);
    else expect(["event-due", "pulled", "npc-approach", "observed", "bedtime"]).toContain(rb.stopReason);
  });
  it("review of #2772: less than five minutes to the band edge stops AT the edge, never past it", () => {
    const t = parked(5, "ho-band-edge")!;
    const edge = [12, 16, 20, 24].find((e) => e > live(t).nightDepth! + 1e-6)!;
    (t as unknown as { live: { nightDepth: number } }).live.nightDepth = edge - 3 / 60; // three minutes before the edge
    const rb = t.hangOut({ untilBandEnd: true });
    expect(rb.ok).toBe(true);
    expect(live(t).nightDepth!).toBeLessThanOrEqual(edge + 1e-6);
  });
  it("MCP: a non-numeric maxMinutes / non-boolean untilBandEnd is refused", async () => {
    const sb = buildSandbox(1);
    const session = new GameSessionAdapter();
    const commands = new EngineCommandsAdapter(sb.engine.events, sb.engine.knowledge);
    const server = new McpServer("player", { player: sb.player, admin: sb.admin, summary: sb.summary, commands, session });
    await expect(server.callTool("hangOut", { maxMinutes: "soon" })).rejects.toThrow();
    await expect(server.callTool("hangOut", { maxMinutes: 0 })).rejects.toThrow();
    await expect(server.callTool("hangOut", { untilBandEnd: "yes" })).rejects.toThrow();
  });
});
