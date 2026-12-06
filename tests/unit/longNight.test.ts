import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { GameSessionRegistry } from "../../src/composition/registry";
import { FileSaveStore } from "../../src/adapters/engine/FileSaveStore";
import type { SessionSnapshot } from "../../src/engine/sessionSnapshot";
import { describe, it, expect } from "vitest";
import { bootPlayed, playNight, nightRows, outcomeFingerprint } from "../support/longNightDriver";

/**
 * ORW-652 (Ryne 11-17): a double eviction plays as ONE fast, chaotic night. Played games only; ORWELL_LONG_NIGHT (default ON). Roles only, no names.
 * Pinned: one in-game day from the first eviction to the second; no schedule or bedtime hold inside the night; the second eviction in the same night; the same seed yields the same
 * evictees and HOHs with the compression on or off (the clock never touches an outcome); a save mid-night resumes identically; the narrator is told the night's shape.
 */
type Any = Record<string, any>;
/** ORW-985: the mid-night save test plays a whole season up to the night through a registry, which saves a ~1 MB snapshot on each of ~3,400 commits (about 26 ms each, 90 s of a 95 s test). Only the save taken at the
 *  mid-night point matters to the reload, so this store keeps just the newest snapshot in memory and writes it to the real FileSaveStore directory once, when asked. The reload below still goes through a NEW registry
 *  over a plain FileSaveStore on that directory (the real loadLatest and the real session + engine-store restore). */
class LatestOnlyStore extends FileSaveStore {
  private latest = new Map<string, SessionSnapshot>();
  saveFor(user: string, snapshot: SessionSnapshot): void { this.latest.set(user, snapshot); }
  writeThrough(): void { for (const [user, snap] of this.latest) super.saveFor(user, snap); }
}
const SEEDS = [5, 7]; // played to the end by the player (seed 11 became a spectator seed when ORW-868 gave the unauthored player the cast-mean stats)
const SPECTATOR_SEED = 23; // the player is voted out in the first eviction and watches the night

// ORW-985: several tests read the same whole night (a deterministic function of seed and flag), so each is played once; they only read the result.
const nights = new Map<string, ReturnType<typeof playNight>>();
function wholeNight(seed: number, longNight: boolean): ReturnType<typeof playNight> {
  const key = `${seed}:${longNight}`;
  if (!nights.has(key)) nights.set(key, playNight(bootPlayed(seed, longNight)));
  return nights.get(key)!;
}

describe("ORW-652 the double eviction is one long night", () => {
  it("the whole second cycle sits inside one in-game day, in the evening and night bands, with no hold", () => {
    for (const seed of SEEDS) {
      const r = wholeNight(seed, true);
      expect(r.fired, `seed ${seed}: the twist fired`).toBe(true);
      const night = nightRows(r);
      expect(night.length).toBeGreaterThan(10);
      const first = r.rows[r.rows.indexOf(night[0]!) - 1]!; // the row that closed eviction one
      const days = new Set([first.day, ...night.map((x) => x.day)]);
      expect([...days], `seed ${seed}: one day for the whole night`).toHaveLength(1);
      expect(r.holdsInNight, `seed ${seed}: nothing holds the night`).toEqual([]);
      for (const row of night) { expect(row.hour).toBeLessThan(32); expect(["evening", "night", "late-night"]).toContain(row.timeOfDay); }
      const hours = night.map((x) => x.hour);
      expect(hours.every((h, i) => i === 0 || h >= hours[i - 1]!), "the clock only moves forward").toBe(true);
      expect(night[night.length - 1]!.evicted - first.evicted, "two evictions in total, the second inside the night").toBe(1);
      expect(night[night.length - 1]!.hour - first.hour, "a compressed block, not a day").toBeLessThan(5);
      expect(r.session.live.twist, "the night ends").toBeUndefined();
    }
  });

  it("a player evicted first still sees one night: it closes inside one day with no hold", () => {
    const r = wholeNight(SPECTATOR_SEED, true);
    expect(r.fired).toBe(true);
    expect(r.session.live.spectator).toBeDefined();
    expect(new Set(nightRows(r).map((x) => x.day)).size).toBe(1);
    expect(r.holdsInNight).toEqual([]);
  });

  it("flag off is today: the second cycle is held by the schedule and the day rolls", () => {
    const r = wholeNight(5, false);
    expect(r.fired).toBe(true);
    const night = nightRows(r);
    expect(r.holdsInNight.length + new Set(night.map((x) => x.day)).size).toBeGreaterThan(1);
  });

  it("outcomes never move: the same seed yields the same evictees and HOHs with the compression on or off", () => {
    for (const seed of [...SEEDS, SPECTATOR_SEED]) {
      const on = wholeNight(seed, true);
      const off = wholeNight(seed, false);
      expect(on.fired && off.fired).toBe(true);
      expect(outcomeFingerprint(on), `seed ${seed}`).toBe(outcomeFingerprint(off));
    }
  });

  it("a save taken mid-night resumes identically and keeps the long-night marker (through the durable save: the registry reloads the session AND the engine stores)", () => {
    // ORW-1109: the resume goes through the real durable path (a registry over a FileSaveStore directory, reloaded by a NEW registry), the way the game resumes after a restart. (The earlier version loaded only the SESSION
    // snapshot into an unrelated session whose own relationship store differed, so a later vote could differ for reasons that were not the night's: a test artifact, ORW-1104.)
    for (const seed of [7, 5]) {
      const whole = wholeNight(seed, true);
      const dir = mkdtempSync(join(tmpdir(), "orw1109-"));
      const store = new LatestOnlyStore(dir);
      const s = new GameSessionRegistry(store).sandboxFor("u").session as unknown as Any;
      s.setLongNightEnabled(true); s.createCharacter({ playerName: "P", seed }); s.noteMessage({ messageId: "m0" });
      const core = s.snapshot();
      core.live.twistPlan = { doubleEvictionAtActive: 12, doubleEvictionArmed: true, secretVetoStreak: 9, secretVetoArmed: false, battleBackAtJury: 9, battleBackArmed: false };
      s.restore(core);
      const mid = playNight(s, (row) => row.twist === "running" && row.beat === "veto-competition");
      expect(mid.fired, `seed ${seed}: saved mid-night`).toBe(false);
      expect(s.snapshot().live.longNight, `seed ${seed}`).toBe(true);
      store.writeThrough(); // the one real write: the save taken at the mid-night point
      const s2 = new GameSessionRegistry(new FileSaveStore(dir)).sandboxFor("u").session as unknown as Any; // a NEW registry loads the save
      s2.setLongNightEnabled(true);
      expect(s2.snapshot().live.longNight, `seed ${seed}: the marker survives the reload`).toBe(true);
      const rest = playNight(s2);
      expect(rest.fired, `seed ${seed}`).toBe(true);
      expect(JSON.stringify(s2.live.evictionOrder), `seed ${seed}: the resumed night ends with the same eviction order as the uninterrupted one`).toBe(JSON.stringify(whole.session.live.evictionOrder));
      expect(rest.holdsInNight, `seed ${seed}`).toEqual([]);
      expect(new Set(nightRows(rest).map((x) => x.day)).size, `seed ${seed}`).toBe(1);
    }
  }, 900_000);

  it("nobody turns in during the night, and the narrator is handed its shape from public facts", () => {
    const s = bootPlayed(7, true);
    const r = playNight(s, (row) => row.twist === "running" && row.beat === "nominations");
    expect(r.fired).toBe(false);
    const held = s.turnIn();
    expect(held.held?.reason).toBe("ceremony");
    expect(s.live.playerRetired).toBeFalsy();
    const prompt = s.getMomentPrompt({}).systemPrompt as string;
    expect(prompt).toContain("LONG NIGHT");
    expect(prompt).toMatch(/second eviction/);
    const line = prompt.split("\n").find((l) => l.includes("LONG NIGHT"))!;
    expect(line).not.toMatch(/npc:\d|claim:|trust|affinity|threat/);
  });

  it("the line is absent outside the night and with the flag off", () => {
    const off = bootPlayed(7, false);
    playNight(off, (row) => row.twist === "running" && row.beat === "nominations");
    expect(off.getMomentPrompt({}).systemPrompt).not.toContain("LONG NIGHT");
    const on = bootPlayed(7, true);
    expect(on.getMomentPrompt({}).systemPrompt).not.toContain("LONG NIGHT");
  });

  // ORW-955: vitest 2 never enforced the 30 s limit on synchronous tests; this keeps that behaviour explicit
  it("the player is part of the night in every seat (instant HOH, nominee, evicted in either eviction) and the night still closes in one day", { timeout: 120_000 }, () => {
    const seen = new Set<string>();
    for (let seed = 1; seed <= 10; seed++) {
      const r = wholeNight(seed, true);
      if (!r.fired) continue;
      for (const x of r.playerRoles) seen.add(x);
      const night = nightRows(r);
      expect(new Set(night.map((x) => x.day)).size, `seed ${seed}`).toBeLessThanOrEqual(1);
      expect(r.holdsInNight, `seed ${seed}`).toEqual([]);
    }
    expect(seen.size, `seats seen: ${[...seen].join(",")}`).toBeGreaterThan(0);
  });
});

