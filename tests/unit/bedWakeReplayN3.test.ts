import { describe, it, expect, afterEach } from "vitest";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { composeRuntime } from "../../src/composition/runtime";
import { FileSaveStore } from "../../src/adapters/engine/FileSaveStore";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import type { AdvanceView, GameSession } from "../../src/ports/GameSession";
import { BED_REPLAY_ACCOUNTING_FIELDS, bedReplayView, sameBedView } from "../../scripts/probes/bedReplayView";

/**
 * ORW-1607 - the nightly bed / wake probe's N3 ("a repeated bed (same key) replays and never rolls a second day"), as a fast test.
 * It went red on every shard after ORW-1017 (#4249) added `beatsCommitted` to a committing call's result: the first bed carries
 * it, the keyed replay commits nothing and carries none, so the probe's whole-object compare said "same view false". The clock
 * never moved and the wake-up itself was identical. The replay is compared without that ONE accounting field, and this test pins
 * that it is the only field that differs, so a real change in the replayed wake-up still fails. Roles only.
 */

afterEach(() => GameSessionAdapter.setTimeOfDayEnabled(null));

function resolveLegally(s: Pick<GameSession, "submitDecision">, p: NonNullable<AdvanceView["pending"]>): void {
  if (p.kind === "nominations") s.submitDecision({ kind: "nominations", choice: [p.options[0]!.id, p.options[1]!.id] });
  else if (p.kind === "veto-decision") s.submitDecision({ kind: "veto-decision", use: false });
  else if (p.kind === "replacement") s.submitDecision({ kind: "replacement", replacement: p.options[0]!.id });
  else if (p.kind === "comp-intent" || p.kind === "comp-round") s.submitDecision({ kind: p.kind, intent: "compete" });
  else if (p.kind === "houseguests-choice") s.submitDecision({ kind: "houseguests-choice", vote: p.options[0]!.id });
  else if (p.kind === "goodbye-message") s.submitDecision({ kind: "goodbye-message", vote: p.options[0]!.id });
  else s.submitDecision({ kind: p.kind, vote: p.options[0]!.id });
}

describe("ORW-1607: a repeated bed replays the same wake-up (bed / wake probe N3)", () => {
  it("the keyed replay differs from the first bed only by beatsCommitted, and N3's compare calls it the same view", async () => {
    GameSessionAdapter.setTimeOfDayEnabled(true);
    const runtime = composeRuntime({ saveStore: new FileSaveStore(mkdtempSync(join(tmpdir(), "orwell-n3-"))), clock: new FakeClock() });
    const sb = runtime.registry.sandboxFor("u");
    sb.session.createCharacter({ playerName: "The Player", seed: 9 });
    let adv: AdvanceView = sb.session.advanceGame();
    for (let i = 0; i < 6 && !adv.finished; i++) {
      if (adv.pending) resolveLegally(sb.session, adv.pending);
      adv = sb.session.advanceGame();
    }
    const mcp = sb.mcp.player;
    const first = (await mcp.callTool("turnIn", { idempotencyKey: "bed-0" })) as Record<string, unknown>;
    const clockA = (sb.session.getGameState() as { clockLabel?: string }).clockLabel;
    const replay = (await mcp.callTool("turnIn", { idempotencyKey: "bed-0" })) as Record<string, unknown>;
    const clockB = (sb.session.getGameState() as { clockLabel?: string }).clockLabel;

    // The fields that differ between the two replies: exactly the named accounting field, and only because the first bed committed.
    const keys = [...new Set([...Object.keys(first), ...Object.keys(replay)])];
    const differing = keys.filter((k) => JSON.stringify(first[k]) !== JSON.stringify(replay[k]));
    expect(differing).toEqual([...BED_REPLAY_ACCOUNTING_FIELDS]);
    expect(first["beatsCommitted"]).toBeGreaterThan(0);
    expect(replay["beatsCommitted"]).toBeUndefined();

    // N3 itself: the same view, and no second day rolled.
    expect(sameBedView(first, replay)).toBe(true);
    expect(clockB).toBe(clockA);
    // The view N3 compares still carries the wake-up (the stripping removed only the accounting field).
    expect(Object.keys(bedReplayView(first) as object).length).toBe(Object.keys(first).length - 1);
  });

  it("a replay that carries an accounting field is caught: the replay commits nothing, so it must report no beats (ORW-1607 review)", () => {
    const view = { clockLabel: "8:00am, Day 2" };
    expect(sameBedView({ ...view, beatsCommitted: 2 }, { ...view, beatsCommitted: 2 })).toBe(false);   // a double-reported count
    expect(sameBedView({ ...view, beatsCommitted: 2 }, { ...view, beatsCommitted: 0 })).toBe(false);
    expect(sameBedView({ ...view, beatsCommitted: 2 }, { ...view })).toBe(true);
  });

  it("a replay that showed a different wake-up is still caught", () => {
    expect(sameBedView({ clockLabel: "8:00am, Day 2", beatsCommitted: 2 }, { clockLabel: "9:00am, Day 2" })).toBe(false);
  });

  it("the nightly probe's N3 uses this comparison, not a whole-object compare", () => {
    const src = readFileSync(join(__dirname, "../../scripts/probes/bedWakeWeek.ts"), "utf8");
    const n3 = src.split("\n").filter((l) => l.includes('"N3 a repeated bed'));
    expect(n3).toHaveLength(1);
    expect(n3[0]).not.toMatch(/JSON\.stringify\(ti2\) === JSON\.stringify\(ti\)/);
    expect(src).toMatch(/const same = sameBedView\(ti, ti2\);/);
  });
});
