import { describe, it, expect } from "vitest";
import { milestonesOf } from "../support/whatFired/player";
import { readFileSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { FEATURE_FLAGS } from "../../src/featureFlags";
import { discoverFlags, discoverFeatures, commentsByFlag, tagsOf } from "../support/whatFired/discover";
import { firstDifference, restartPoints, restartVerdict } from "../support/whatFired/compare";
import { buildSummary, diffSummaries, renderMarkdown, assertClean, GUARD_REFERENCE, LOOP_REPEATS, type Inputs } from "../support/whatFired/report";
import { phaseTable, UNREACHABLE_IN_SCRIPT, SCRIPT_STEPS, reachOf } from "../support/whatFired/report";
import { scrub, ALL_DEAL_KINDS, ACTIVE_SEEDS, MEASURE_STEPS, type SeasonRecord, type TraceRow } from "../support/whatFired/player";

/** ORW-729: the what-fired tool's own machinery under CI (the nightly itself never runs here). */
const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..", "..");

const season = (seed: number, over: Partial<SeasonRecord> = {}): SeasonRecord => ({
  seed, finished: true, messages: 100, advances: 10, week: 5, stopped: "finished", eventTypes: { bonding: 4, gossip: 6 }, houseLifeActions: { cook: 3 }, eventFields: {}, stateKeysPopulated: ["live.a"], stateKeysSeen: ["live.a", "live.b"],
  pendingKinds: {}, pendingRepeats: {}, faults: [], crashes: [], refused: {}, noEffect: {}, tried: { makeDeal: 4 }, milestones: {}, scenes: [
    { type: "bonding", action: "cook", msg: 1, week: 1, playerOut: false }, { type: "gossip", action: "x", msg: 2, week: 1, playerOut: false }, { type: "strategy", action: "y", msg: 3, week: 2, playerOut: false }, { type: "conflict", action: "z", msg: 4, week: 2, playerOut: true },
  ], trace: [], ...over,
});
const inputs = (over: Partial<Inputs> = {}): Inputs => {
  const flags = discoverFlags();
  return { date: "2026-01-01", seasons: [season(1)], ablations: flags.map((f) => ({ envKey: f.envKey, seed: 1, fired: true, divergedAt: 10, stopped: "diverged", messages: 11 })), restarts: [], determinism: [], flags, features: discoverFeatures(), ...over };
};

describe("flag and feature discovery (no hand list)", () => {
  it("returns EVERY flag in the registry", () => {
    const found = new Set(discoverFlags().map((f) => f.envKey));
    for (const f of FEATURE_FLAGS) expect(found.has(f.envKey), f.envKey).toBe(true);
    expect(found.size).toBeGreaterThanOrEqual(FEATURE_FLAGS.length);
  });
  it("gives each flag the opposite of its default as the ablation", () => {
    for (const f of discoverFlags()) expect(f.ablateTo).toBe(f.defaultOn ? "0" : "1");
  });
  it("reads a spec number, a ticket and a Theme tag out of the comment above an entry", () => {
    const src = ["  // 0181 / ORW-568 (theme 3 slice 4): a thing. Theme 3 core.", "  { envKey: 'ORWELL_X_ONE', key: 'xOne', parser: 'defaultOn' },", "  { envKey: 'ORWELL_X_TWO', key: 'xTwo', parser: 'defaultOn' },"].join("\n");
    const c = commentsByFlag(src);
    expect(tagsOf(c.get("ORWELL_X_ONE")!)).toEqual({ specs: ["0181"], themes: ["3"], tickets: ["ORW-568"] });
    expect(tagsOf(c.get("ORWELL_X_TWO") ?? "").specs).toEqual([]);
  });
  it("finds every feature folder spec (docs/features/NNNN-*.md) and links real flags to specs", () => {
    const feats = discoverFeatures();
    expect(feats.length).toBeGreaterThan(100);
    expect(feats.every((f) => /^\d{4}$/.test(f.id))).toBe(true);
    expect(discoverFlags().some((f) => f.specs.length > 0)).toBe(true);
  });
});

describe("a season's event total (ORW-1611 review)", () => {
  it("counts the events played, not the event-kind table: a feud marker adds a kind row but never a second event", () => {
    const one = season(1);
    const marked = { ...one, eventTypes: { conflict: 3, "feud-recur": 2, "feud-blowup": 1 }, eventCount: 3 };
    const s = buildSummary(inputs({ seasons: [marked] }));
    expect(s.seasons[0]!.events).toBe(3);
    expect(s.eventTypes.map((e) => e.type)).toEqual(expect.arrayContaining(["feud-recur", "feud-blowup"]));
  });
});

describe("the diff against the last report", () => {
  const flagKey = discoverFlags()[0]!.envKey;
  const zeroed = (k: string): Inputs => { const i = inputs(); return { ...i, ablations: i.ablations.map((a) => (a.envKey === k ? { ...a, fired: false, divergedAt: null, stopped: "finished" } : a)) }; };
  it("flags a NEW zero, and a zero that cleared", () => {
    const prev = buildSummary(inputs()), cur = buildSummary(zeroed(flagKey));
    expect(diffSummaries(prev, cur).newZeros).toEqual([flagKey]);
    expect(diffSummaries(cur, prev).clearedZeros).toEqual([flagKey]);
    expect(diffSummaries(cur, cur).newZeros).toEqual([]);
  });
  it("flags a new fault, a new crash and a new loop, once", () => {
    const prev = buildSummary(inputs());
    const bad = season(1, { faults: [{ kind: "tick-failure", detail: "", firstAt: 5, count: 1 }], crashes: [{ tool: "advanceGame", at: 9, what: "Error: boom", count: 2 }], pendingRepeats: { nominations: LOOP_REPEATS + 1 }, stopped: "cap", finished: false });
    const cur = buildSummary(inputs({ seasons: [bad] }));
    const d = diffSummaries(prev, cur);
    expect(d.newFaults).toEqual(["tick-failure"]);
    expect(d.newCrashes).toEqual(["advanceGame: Error: boom"]);
    expect(d.newLoops.length).toBe(2);
    expect(diffSummaries(cur, cur)).toMatchObject({ newFaults: [], newCrashes: [], newLoops: [] });
  });
  it("does not call a decision re-raised up to the limit a loop", () => {
    expect(buildSummary(inputs({ seasons: [season(1, { pendingRepeats: { nominations: LOOP_REPEATS } })] })).loops).toEqual([]);
  });
});

describe("ORW-1196: flags the script cannot reach", () => {
  it("are listed with a reason, and every one is a real registry flag", () => {
    const known = new Set(discoverFlags().map((f) => f.envKey));
    for (const [k, why] of Object.entries(UNREACHABLE_IN_SCRIPT)) { expect(known.has(k)).toBe(true); expect(why.length).toBeGreaterThan(20); }
  });
});

describe("ORW-1563: the report says whether the player lasted to the late moves", () => {
  it("prints each season's eviction week and how many seasons had the player in at week 9", () => {
    const md = renderMarkdown(buildSummary(inputs({ seasons: [season(1, { week: 13, playerOutWeek: 4 }), season(2, { week: 13, playerOutWeek: 11 })] })), diffSummaries(null, buildSummary(inputs())));
    expect(md).toContain("still in at week 9 (when the script starts its late-game moves) in 1 of 2 seasons");
    expect(md).toContain("player out in week");
  });
});

describe("the save/restart comparer", () => {
  const row = (i: number, over: Partial<TraceRow> = {}): TraceRow => ({ i, ev: i * 2, last: `h${i}`, ...over });
  const base = [row(0), row(1, { st: "s1" }), row(2), row(3, { st: "s3" })];
  it("is silent on identical traces", () => expect(firstDifference(base, base.map((r) => ({ ...r })))).toBeNull());
  it("reports a seeded difference with where and what", () => {
    expect(firstDifference(base, [row(0), row(1, { st: "DIFFERENT" }), row(2), row(3, { st: "s3" })])).toEqual({ at: 1, field: "state" });
    expect(firstDifference(base, [row(0), row(1, { st: "s1" }), row(2, { last: "x" }), row(3)])).toEqual({ at: 2, field: "last-event" });
    expect(firstDifference(base, [row(0), row(1, { st: "s1", ev: 99 }), row(2), row(3)])).toEqual({ at: 1, field: "events" });
    expect(firstDifference(base, base.slice(0, 3))).toEqual({ at: 3, field: "length" });
  });
  it("ORW-1196: names a narrator-view difference, which a restart comparison can skip", () => {
    const nvBase = base.map((r) => ({ ...r, nv: `v${r.i}` }));
    const changed = nvBase.map((r) => (r.i === 2 ? { ...r, nv: "other" } : r));
    expect(firstDifference(nvBase, changed)).toEqual({ at: 2, field: "narrator-view" });
    expect(firstDifference(nvBase, changed, { narratorView: false })).toBeNull();
    expect(firstDifference(base, changed)).toBeNull(); // an older trace without the hash is never compared on it
  });
  it("picks the same restart points for the same seed, inside the season", () => {
    expect(restartPoints(7, 3, 500)).toEqual(restartPoints(7, 3, 500));
    for (const p of restartPoints(7, 5, 500)) { expect(p).toBeGreaterThanOrEqual(1); expect(p).toBeLessThan(500); }
  });
  it("reports a restart difference in the summary and the diff", () => {
    const cur = buildSummary(inputs({ restarts: [{ seed: 1, point: 40, difference: { at: 40, field: "state" }, verdict: "state-lost", finished: true }, { seed: 2, point: 40, difference: { at: 41, field: "events" }, verdict: "continues-differently", finished: true }] }));
    expect(diffSummaries(null, cur).newRestartDifferences).toEqual(["seed 1 at 40: state lost (state)"]); // the re-rolled stream is shown, not alarmed
    const md = renderMarkdown(cur, diffSummaries(null, cur));
    expect(md).toContain("STATE LOST: first difference at message 40 (state)");
    expect(md).toContain("continues differently: first difference at message 41 (events)");
  });
  it("tells a lost save from a re-rolled off-screen stream", () => {
    const run = (evs: number[]): TraceRow[] => evs.map((ev, i) => ({ i, ev, last: "x" }));
    expect(restartVerdict(2, null, run([1, 2, 3, 4]))).toBe("identical");
    expect(restartVerdict(2, { at: 3, field: "events" }, run([1, 2, 3, 5]))).toBe("continues-differently");
    expect(restartVerdict(2, { at: 2, field: "state" }, run([1, 2, 3, 5]))).toBe("state-lost");
    expect(restartVerdict(2, { at: 3, field: "events" }, run([1, 2, 3, 2]))).toBe("state-lost"); // the event count fell
  });
});

describe("the mix by week", () => {
  it("classifies each week's scenes (bonding / strategy / gossip / conflict), leaving out scenes after the player is out", () => {
    const s = buildSummary(inputs());
    expect(s.mixByWeek).toEqual([
      { week: 1, n: 2, bonding: 50, strategy: 0, gossip: 50, conflict: 0 },
      { week: 2, n: 1, bonding: 0, strategy: 100, gossip: 0, conflict: 0 },
    ]);
  });
  it("prints the guard's own week-1 reference (pinned equal to tests/uat/houseMixGuard.test.ts)", () => {
    const g = readFileSync(join(ROOT, "tests/uat/houseMixGuard.test.ts"), "utf8");
    const m = /REFERENCE = \{ bonding: ([\d.]+), strategy: ([\d.]+), gossip: ([\d.]+), conflict: ([\d.]+) \}/.exec(g)!;
    expect(GUARD_REFERENCE).toEqual({ bonding: +m[1]!, strategy: +m[2]!, gossip: +m[3]!, conflict: +m[4]! });
  });
});

describe("the mix by phase", () => {
  it("pools the played scenes per phase and marks each cell in or out of band", () => {
    const s = buildSummary(inputs());
    expect(s.mixByPhase.early.n).toBe(4); expect(s.mixPhaseBasis.early).toBe("house-after-player-left"); // too few player-in scenes in this tiny fixture expect(s.mixByPhase.mid.n).toBe(0);
    const t = phaseTable({ early: { n: 100, bonding: 37, strategy: 28, gossip: 40, conflict: 6 }, mid: { n: 0, bonding: 0, strategy: 0, gossip: 0, conflict: 0 }, late: { n: 50, bonding: 10, strategy: 33, gossip: 29, conflict: 13 } });
    expect(t).toContain("37.0 ok (32-42)"); expect(t).toContain("40.0 OUT (22-32)"); expect(t).toContain("10.0 OUT (20-30)"); expect(t).toContain("0.0 - (24-34)");
  });
  it("the rendered report carries the phase table and stays clean", () => {
    const md = renderMarkdown(buildSummary(inputs()), diffSummaries(null, buildSummary(inputs())));
    expect(md).toContain("| phase | scenes |"); expect(() => assertClean(md)).not.toThrow();
  });
});

describe("ORW-1575: how long the player lasted", () => {
  it("prints the weeks with the player per seed and their range, marking a player never evicted and the social player", () => {
    const s = buildSummary(inputs({ seasons: [season(1, { playerOutWeek: 3 }), season(12, { week: 14, active: true })] }));
    const md = renderMarkdown(s, diffSummaries(null, s));
    expect(md).toContain("Weeks with the player per seed: 1: 3, 12: 14 (never evicted) [social]. Range 3-14.");
    expect(() => assertClean(md)).not.toThrow();
  });
});

describe("what the report may print", () => {
  it("renders from counts and kinds, and passes its own clean check", () => {
    const md = renderMarkdown(buildSummary(inputs()), diffSummaries(null, buildSummary(inputs())));
    expect(() => assertClean(md)).not.toThrow();
    expect(md).toContain("## 1. What fired");
  });
  it("refuses a raw entity id, an address, a path, an email or a credential", () => {
    for (const bad of ["x npc:12 y", "see http://example.test", "at 10.1.2.3 now", ["", "home", "someone", "x"].join("/"), "a@b.com", "api_key: abc"]) expect(() => assertClean(bad), bad).toThrow();
  });
  it("scrubs ids and names out of an error head", () => {
    expect(scrub("Error: npc:7 and Lily Michael said 12345")).toBe("Error: npc:N and <name> said N");
  });
  it("buckets an odd kind instead of printing it", () => {
    const s = buildSummary(inputs({ seasons: [season(1, { eventTypes: { "a very long hostile string with a name Lily Michael: and punctuation!!": 3 } })] }));
    expect(s.eventTypes.map((e) => e.type)).toEqual(["(other)"]);
  });
});

describe("the nightly wiring", () => {
  const wf = readFileSync(join(ROOT, ".github/workflows/what-fired-nightly.yml"), "utf8");
  const ci = readFileSync(join(ROOT, ".github/workflows/ci.yml"), "utf8");
  it("the diff baseline is the last SCHEDULED run: a hand dispatch on main (e.g. an ablate_max run) can never become the next night's previous report (ORW-1602 review)", () => {
    const step = /- name: fetch the previous report\n([\s\S]*?)\n      - name:/.exec(wf)![1]!;
    const lookup = step.split("\n").find((l) => /gh run list/.test(l))!;
    expect(lookup).toMatch(/--event schedule\b/);
    expect(lookup).toMatch(/--status completed\b/);
  });

  it("runs only on a schedule or by hand: never on a pull request or a push (it must not double PR CI)", () => {
    const on = /\non:\n([\s\S]*?)\npermissions:/.exec(wf)![1]!;
    expect(on).toMatch(/schedule:/);
    expect(on).toMatch(/workflow_dispatch:/);
    expect(on).not.toMatch(/pull_request|push:/);
  });
  it("is non-blocking (every job continue-on-error) and is not part of the required gate", () => {
    const jobs = wf.split(/\n(?=  [a-z]+:\n    (?:name|needs|runs-on))/).filter((j) => /runs-on:/.test(j));
    expect(jobs.length).toBe(3);
    for (const j of jobs) expect(j).toMatch(/continue-on-error: true/);
    expect(ci).not.toMatch(/what-fired/);
  });
  it("ORW-1575: plays every social-player seed", () => {
    const seeds = /\n {8}seed: \[([\d, ]+)\]/.exec(wf)![1]!.split(",").map(Number);
    for (const s of ACTIVE_SEEDS) expect(seeds).toContain(s);
  });
  it("ORW-1602: a branch dispatch never cancels main's run (the concurrency group is keyed on the ref, and a main run is never cancelled)", () => {
    const c = /\nconcurrency:\n {2}group: (.+)\n {2}cancel-in-progress: (.+)\n/.exec(wf);
    expect(c, "a top-level concurrency block").not.toBeNull();
    expect(c![1]).toContain("${{ github.ref }}");
    expect(c![2]).toBe("${{ github.ref != 'refs/heads/main' }}");
  });
  it("calls no model and reads no secret", () => {
    expect(wf).not.toMatch(/secrets\.(?!GITHUB_TOKEN)/);
    expect(wf).not.toMatch(/OPENROUTER|ANTHROPIC|API_KEY/);
  });
});

describe("ORW-741: the milestone footprints are derived, not listed", () => {
  it("counts the size of a saved list or map, the kinds in the post-season views, and the knowledge pathways; copies no name, content or id", () => {
    const m = milestonesOf(
      { secretBreaks: ["f1", "f2"], leveragePlays: [], houseMeetings: [{ a: 1 }], grudges: { "a|b": 1 }, week: 4, finished: true },
      { yourEdit: { episodes: [{ moments: [{ kind: "scheme", actor: "Some Name" }, { kind: "house-meeting" }, { kind: "scheme" }] }] }, yourStories: { stories: [{ name: "Some Name", shape: "turned" }] }, odd: { kind: "NOT a token!" } },
      [{ pathway: "overheard:evt-1" }, { pathway: "told-by:npc:3" }, { pathway: "told-by:npc:4" }, {}],
    );
    expect(m).toEqual({ "state.secretBreaks": 2, "state.houseMeetings": 1, "state.grudges": 1, "view.yourEdit.kind:scheme": 2, "view.yourEdit.kind:house-meeting": 1, "view.yourStories.shape:turned": 1, "pathway.overheard": 1, "pathway.told": 2 });
    expect(JSON.stringify(m)).not.toMatch(/Some Name|npc:|evt-1/);
  });
  it("reaches the summary and the rendered report, and survives a record from before the field existed", () => {
    const s = buildSummary({ ...inputs(), seasons: [season(1, { milestones: { "state.secretBreaks": 3 } }), season(2, { milestones: undefined as never })] });
    expect(s.milestones).toEqual([{ name: "state.secretBreaks", perSeason: 1.5, seasons: 1 }]);
    const md = renderMarkdown(s, diffSummaries(null, s));
    expect(md).toContain("### Milestones reached in the played seasons (1)");
    expect(md).toContain("| state.secretBreaks | 1.5 | 1/2 |");
    expect(() => assertClean(md)).not.toThrow();
  });
});

describe("ORW-1099: the report flags a deal kind the scripted player never got agreed", () => {
  it("lists every kind with no agreed deal as ZERO, and drops a kind once one was made", () => {
    const render = (over: Partial<SeasonRecord>): string => { const cur = buildSummary(inputs({ seasons: [season(1, over)] })); return renderMarkdown(cur, diffSummaries(null, cur)); };
    const md0 = render({ tried: { makeDeal: 4, "deal:safety": 2 }, refused: { "deal:safety": 2 } });
    expect(md0).toMatch(/ZERO: .*safety/);
    const md1 = render({ tried: { makeDeal: 4, "deal:safety": 2 }, refused: { "deal:safety": 1 } });
    expect(md1).toMatch(/ZERO: /);
    expect(md1.match(/ZERO: ([^\n]*)/)![1]).not.toContain("safety");
    expect(ALL_DEAL_KINDS).toHaveLength(10);
  });
});

describe("ORW-1633 slice 3: for each ZERO flag the report says whether the script could reach it", () => {
  const ablate = (zero: readonly string[]): Inputs["ablations"] => discoverFlags().map((f) => ({ envKey: f.envKey, seed: 1, fired: !zero.includes(f.envKey), divergedAt: 10, stopped: "diverged", messages: 11 }));
  it("every scripted flag is a real flag and every step is one the measuring player counts; no flag is both scripted and unreachable", () => {
    const known = new Set(discoverFlags().map((f) => f.envKey));
    for (const [k, s] of Object.entries(SCRIPT_STEPS)) { expect(known.has(k), k).toBe(true); expect(UNREACHABLE_IN_SCRIPT[k], k).toBeUndefined(); for (const x of s.steps) expect(MEASURE_STEPS).toContain(x); }
  });
  it("the four front-end-only flags say so", () => {
    for (const k of ["ORWELL_MEMORY_CALLBACKS", "ORWELL_GEN_COMPETITIONS", "ORWELL_NARRATION_USAGE", "ORWELL_ROOM_CANON"]) expect(reachOf(k, [])).toMatch(/^no: front-end only: /);
  });
  it("tells a step that ran and changed nothing from a moment that never came up, and prints it beside the ZERO", () => {
    const seasons = [season(1, { steps: { doze: 2 } }), season(2, { steps: { doze: 1 } }), season(3)];
    expect(reachOf("ORWELL_DOZE_BACK_TO_BED", seasons)).toBe("yes: going back to bed before the wake-up call; taken 3 times in 2 of 3 seasons and it changed nothing");
    expect(reachOf("ORWELL_WALKIN_GROUPS", seasons)).toBe("yes, by walking in on a late talk of three or more (a pair is walked in on with the flag on or off); the moment never came up in these seasons");
    expect(reachOf("ORWELL_SHOWRUNNER", seasons)).toBe("-");
    const s = buildSummary(inputs({ seasons, ablations: ablate(["ORWELL_DOZE_BACK_TO_BED", "ORWELL_ROOM_CANON"]) }));
    const md = renderMarkdown(s, diffSummaries(null, s));
    expect(md).toContain("| can the script reach it |");
    expect(md).toMatch(/`ORWELL_DOZE_BACK_TO_BED` .*\| yes: going back to bed before the wake-up call; taken 3 times/);
    expect(md).toMatch(/`ORWELL_ROOM_CANON` .*\| no: front-end only: /);
    expect(() => assertClean(md)).not.toThrow();
  });
});

describe("ORW-1243: the room-change rate separates the house wandering from production and summons", () => {
  it("the report gives the wandering rate beside the all-movers rate, and still says it is information only", () => {
    const cur = buildSummary({ ...inputs(), seasons: [season(1, { milestones: { "player-room changes": 100, "player-room changes wandering": 80, "game hours played": 400 } })] });
    const md = renderMarkdown(cur, diffSummaries(null, cur));
    expect(md).toContain("0.25 per game hour with every mover counted");
    expect(md).toContain("80 per season, 0.20 per game hour once the moves the engine made for production");
    expect(md).toContain("Information only");
    const old = buildSummary({ ...inputs(), seasons: [season(1, { milestones: { "player-room changes": 100, "game hours played": 400 } })] });
    expect(renderMarkdown(old, diffSummaries(null, old))).not.toContain("wandering");
    expect(() => assertClean(md)).not.toThrow();
  });
});


describe("the player's survival is a mean with a band, not one night's total (ORW-1683)", () => {
  const night = (weeks: number[]) => buildSummary(inputs({ seasons: weeks.map((w, i) => season(i + 1, { week: 14, playerOutWeek: w >= 14 ? undefined : w })) }));
  const sixteen = (m: number): number[] => Array.from({ length: 16 }, (_, i) => (i % 2 === 0 ? m + 2 : m - 2));
  it("reports the mean weeks, the count out by week 2 and the share reaching the late weeks", () => {
    const s = night([1, 2, 3, 9, 12, 14]);
    expect(s.survival).toMatchObject({ seeds: 6, outByWeek2: 2 });
    expect(s.survival!.meanWeeks).toBeCloseTo(6.83, 1);
    expect(s.survival!.reachLate).toBe(s.seasons.filter((x) => (x.playerOutWeek ?? x.week) >= 9).length);
    expect(renderMarkdown(s, diffSummaries(null, s))).toContain("Player survival over 6 seeds");
  });
  it("one night moving a lot inside the recent spread is not a finding; a mean outside it is", () => {
    const hist = [8, 9, 7, 8.5, 8].map((m) => night(sixteen(m)));
    expect(diffSummaries(hist[0]!, night(sixteen(8.4)), hist).survivalMoved).toEqual([]);   // inside the band
    expect(diffSummaries(hist[0]!, night(sixteen(5)), hist).survivalMoved).toHaveLength(1); // well below
    expect(diffSummaries(hist[0]!, night(sixteen(11.5)), hist).survivalMoved).toHaveLength(1); // well above
  });
  it("the band stays quiet with fewer than three comparable nights, and ignores nights of fewer than sixteen seeds", () => {
    const two = [8, 9].map((m) => night(sixteen(m)));
    expect(diffSummaries(null, night(sixteen(3)), two).survivalMoved).toEqual([]);
    const eightSeed = [8, 9, 7, 8, 8].map((m) => night(sixteen(m).slice(0, 8)));
    expect(diffSummaries(null, night(sixteen(3)), eightSeed).survivalMoved).toEqual([]);
    expect(diffSummaries(null, night(sixteen(3).slice(0, 8)), [8, 9, 7].map((m) => night(sixteen(m)))).survivalMoved).toEqual([]); // tonight is an 8-seed night: no verdict
  });
});

describe("the nightly plays two seed sets and reports survival per set and pooled (ORW-1790)", () => {
  const withSets = (a: number[], b: number[]) => buildSummary(inputs({ seasons: [...a.map((w, i) => season(i + 1, { week: 14, playerOutWeek: w >= 14 ? undefined : w })), ...b.map((w, i) => season(31 + i, { week: 14, playerOutWeek: w >= 14 ? undefined : w }))] }));
  it("`survival` stays set A (what the band was built from); set B and the pool are beside it", () => {
    const s = withSets([2, 4, 6], [8, 10, 12]);
    expect(s.survival).toMatchObject({ seeds: 3, meanWeeks: 4 });
    expect(s.survivalB).toMatchObject({ seeds: 3, meanWeeks: 10, reachLate: 2 });
    expect(s.survivalAll).toMatchObject({ seeds: 6, meanWeeks: 7, reachLate: 2 });
    expect(renderMarkdown(s, diffSummaries(null, s))).toContain("Seed set B (31-46), 3 seeds: mean 10.0 weeks");
  });
  it("a night with no set-B seed has no set-B figures, so older nights still compare", () => {
    const s = withSets([2, 4, 6], []);
    expect(s.survivalB).toBeUndefined(); expect(s.survivalAll).toBeUndefined();
  });
  it("set B has its own band, read against set-B nights only", () => {
    const six = (m: number): number[] => Array.from({ length: 16 }, (_, i) => (i % 2 === 0 ? m + 2 : m - 2));
    const night = (a: number, b: number) => withSets(six(a), six(b));
    const hist = [8, 9, 7, 8.5, 8].map((m) => night(4, m));
    expect(diffSummaries(hist[0]!, night(4, 8.4), hist).survivalMoved).toEqual([]);
    const moved = diffSummaries(hist[0]!, night(4, 3), hist).survivalMoved;
    expect(moved).toHaveLength(1); expect(moved[0]).toContain("seed set B");
    const oldNights = [8, 9, 7].map((m) => buildSummary(inputs({ seasons: six(m).map((w, i) => season(i + 1, { week: 14, playerOutWeek: w >= 14 ? undefined : w })) })));
    expect(diffSummaries(null, night(4, 3), oldNights).survivalMoved).toHaveLength(1); // set A (4 against 8) speaks; set B has no history yet
    expect(diffSummaries(null, night(4, 3), oldNights).survivalMoved[0]).not.toContain("seed set B");
  });
});
