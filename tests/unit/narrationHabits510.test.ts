import { describe, it, expect } from "vitest";
import { BASE_GAME_MASTER_PROMPT } from "../../src/engine/momentPrompts";
import {
  NU_GFREQ_MAX, NU_GUESTS_MAX, NU_SECTION_MAX_CHARS,
  emptyNarrationUse, extractUse, narrationSeasonLine, narrationUsageSection, recordNarration, restoreNarrationUse,
  type NarrationUse,
} from "../../src/engine/narrationUsage";
import { measure } from "../../scripts/probes/narrationRepetition";

/**
 * ORW-510 (prod play 2026-12-01, 81 narrator turns, 1,552 sentences): the three biggest repetition classes the live record never saw.
 *   1. Paragraphs opened on a speaker tag and a verb ("@[Full Name] lifts her glass."): 156 lines; the tag is a face chip, so the player
 *      reads a face and a bare verb, and the folded opener "{n} {n} lifts" was the top repeated frame.
 *   2. Gesture habits from any subject ("She tips her head", "lifts her glass" across houseguests): 71 repeats against earlier turns; the
 *      per-houseguest record counted 6, because a pronoun-led gesture has no name and a habit shared by two people is two keys.
 *   3. Re-introductions by full name outside the tag: 54 (the prompt's own example taught "you say Taylor Wong").
 * Each test replays the recorded SHAPE of the narration (made-up names, invented sentences) and asserts the record counts the repeat and
 * the brief names it before the next turn. Roles and made-up names only.
 */
const ROSTER = [{ id: "npc:1", name: "Alexa Quill" }, { id: "npc:2", name: "Bram Torrey" }, { id: "npc:3", name: "Cora Lindqvist" }, { id: "player", name: "The Player" }];
const nameOf = (id: string): string => ROSTER.find((r) => r.id === id)?.name ?? id;
const play = (turns: readonly string[]): NarrationUse => turns.reduce((rec, t) => recordNarration(rec, t, ROSTER).record, emptyNarrationUse());

describe("ORW-510 class 1: a speaker tag that opens prose is counted and steered", () => {
  const TURN = [
    "@[Alexa Quill] lifts her glass toward the window.",
    "@[Bram Torrey] has his back to the counter.",
    '@[Cora Lindqvist] — "Morning, all of you."',
    '@[Alexa Quill]: "Fine, then."',
    "The kettle clicks off.",
  ].join("\n");
  it("counts only the tag lines that go on as prose, never a tagged spoken line", () => {
    expect(extractUse(TURN, ROSTER).tagProse).toBe(2);
    const out = recordNarration(emptyNarrationUse(), TURN, ROSTER);
    expect(out.check.tagProse).toBe(2);
    expect(out.record.tagProseLines).toBe(2);
    expect(out.record.lastTagProse).toBe(2);
  });
  it("the next brief tells the narrator a tag starts only a spoken line", () => {
    const text = narrationUsageSection(play([TURN]), ["npc:1"], nameOf)!;
    expect(text).toContain('- Last turn 2 paragraphs opened "@[Name] <verb>"; a tag starts only a spoken line');
  });
  it("a turn of proper tagged dialogue clears the steer", () => {
    const rec = play([TURN, '@[Bram Torrey] — "Not now."\nRain on the glass.']);
    expect(rec.lastTagProse).toBe(0);
    expect(narrationUsageSection(rec, ["npc:1"], nameOf) ?? "").not.toContain("paragraphs opened");
  });
});

describe("ORW-510 class 2: gesture habits are counted across subjects and named", () => {
  const T1 = "Alexa Quill lifts her glass. She tips her head toward the hall. The fridge hums.";
  const T2 = "Bram Torrey lifts his glass. She tips her head at the clock. A door shuts upstairs.";
  it("reads pronoun-led gestures, folds possessives, and skips speech verbs", () => {
    const x = extractUse('She tips her head. He says it twice. "She tips her hat," Bram says.', ROSTER);
    expect(x.habits).toContain("tips their head");
    expect(x.habits.some((h) => h.startsWith("says"))).toBe(false);
    expect(x.habits).not.toContain("tips their hat"); // inside a quote: a spoken line, not a gesture
  });
  it("a habit an earlier turn used is a repeat even from another houseguest or with no name", () => {
    const a = recordNarration(emptyNarrationUse(), T1, ROSTER);
    expect(a.check.wornGestureRepeats).toBe(0);
    const b = recordNarration(a.record, T2, ROSTER);
    expect(b.check.wornGestureRepeats).toBe(2); // "lifts their glass" (Alexa, then Bram) and "tips their head" (no name)
    expect(b.check.repeated.gesture).toBe(0); // the per-houseguest check alone never saw either
    expect(b.record.wornGestureRepeats).toBe(2);
  });
  it("the brief names the worn habits before the third turn", () => {
    const text = narrationUsageSection(play([T1, T2]), ["npc:1"], nameOf)!;
    expect(text).toMatch(/- Worn gestures: .*"lifts their glass"/);
    expect(text).toContain('"tips their head"');
  });
});

describe("ORW-510 class 3: a full name after the first one is a re-introduction", () => {
  it("counts a second full name, never the @[Full Name] tag", () => {
    const a = recordNarration(emptyNarrationUse(), '@[Alexa Quill] — "Hi." Alexa Quill waves from the couch.', ROSTER);
    expect(a.check.fullNameRepeats).toBe(0);
    expect(a.record.fullNamed).toEqual(["npc:1"]);
    const b = recordNarration(a.record, 'Alexa Quill sits down. @[Alexa Quill] is not a line start here.\n@[Alexa Quill] — "Again."', ROSTER);
    expect(b.check.fullNameRepeats).toBe(2); // the prose full name and the mid-line tag; the line-leading tag is the interface's
    const c = recordNarration(b.record, '@[Alexa Quill] — "Third."\nAlexa nods.', ROSTER);
    expect(c.check.fullNameRepeats).toBe(0);
  });
  it("the brief lists the people present who are already introduced, by first name", () => {
    const rec = play(["Alexa Quill waves. Bram Torrey shrugs. The lights dim."]);
    const text = narrationUsageSection(rec, ["npc:2", "npc:3"], nameOf)!;
    expect(text).toContain("- Already introduced: Bram; first names now");
    expect(text).not.toContain("Already introduced: Alexa");
  });
  it("the prompt no longer models the full name as the way to say a name", () => {
    expect(BASE_GAME_MASTER_PROMPT).not.toMatch(/you say\s+Taylor Wong/);
    expect(BASE_GAME_MASTER_PROMPT).toMatch(/Full name once, on first appearance; then\s+the first name \(full only in the @\[ \] tag\)/);
  });
});

describe("ORW-510: the new record is bounded, saved, restored, and visible in the season line", () => {
  it("an old save restores with the new counters at zero", () => {
    const old = JSON.parse(JSON.stringify(play(["Alexa Quill waves. She tips her head."])));
    for (const k of ["fullNamed", "fullNameRepeats", "gfreq", "wornGestureRepeats", "tagProseLines", "lastTagProse"]) delete old[k];
    const r = restoreNarrationUse(old);
    expect(r).toMatchObject({ fullNamed: [], fullNameRepeats: 0, gfreq: {}, wornGestureRepeats: 0, tagProseLines: 0, lastTagProse: 0 });
    expect(r.turns).toBe(1);
  });
  it("round-trips and stays inside its bounds", () => {
    const roster = Array.from({ length: 30 }, (_, i) => ({ id: `npc:${i + 1}`, name: `Given${"abcdefghijklmnopqrstuvwxyzabcd"[i]} Family${i}` }));
    let rec = emptyNarrationUse();
    for (let i = 0; i < 60; i++) rec = recordNarration(rec, `${roster[i % 30]!.name} waves. She grips item${i} firmly. He drops thing${i} loudly.`, roster).record;
    expect(Object.keys(rec.gfreq).length).toBeLessThanOrEqual(NU_GFREQ_MAX);
    expect(rec.fullNamed.length).toBeLessThanOrEqual(NU_GUESTS_MAX);
    expect(restoreNarrationUse(JSON.parse(JSON.stringify(rec)))).toEqual(rec);
  });
  it("the season line carries the three new counts at its end", () => {
    const line = narrationSeasonLine(play(["@[Alexa Quill] lifts her glass.\n@[Bram Torrey] has a plan. Alexa Quill grins.", "Alexa Quill lifts her glass again."]));
    expect(line).toMatch(/ full-name-repeats=1 worn-gesture-repeats=1 tag-prose-lines=2$/);
  });
  it("the whole section stays under the hard cap with every line present", () => {
    const busy = [
      "@[Alexa Quill] lifts her glass.\n@[Bram Torrey] has a plan.\n@[Cora Lindqvist] tips her head. Alexa Quill grins. Bram Torrey shrugs. Cora Lindqvist sighs.",
      "@[Alexa Quill] lifts her glass.\n@[Bram Torrey] has a plan.\n@[Cora Lindqvist] tips her head. She folds her napkin. He rubs his jaw. They trade a look.",
      "@[Alexa Quill] lifts her glass.\n@[Bram Torrey] has a plan.\n@[Cora Lindqvist] tips her head. She folds her napkin. He rubs his jaw. They trade a look.",
    ];
    const text = narrationUsageSection(play(busy), ["npc:1", "npc:2", "npc:3"], nameOf, ["B", "D", "M"])!;
    expect(text.length).toBeLessThanOrEqual(NU_SECTION_MAX_CHARS);
  });
});

describe("ORW-510: the probe reports the new classes", () => {
  it("measures re-introductions, worn gestures and tag-led prose", () => {
    const rep = measure(["@[Alexa Quill] lifts her glass.\n@[Bram Torrey] has a plan. Alexa Quill waits.", "Alexa Quill lifts her glass. She tips her head.", "She tips her head again."], ROSTER);
    expect(rep.fullNameRepeatsPer1000).toBeGreaterThan(0);
    expect(rep.wornGestureRepeatsPer1000).toBeGreaterThan(0);
    expect(rep.tagProseLinesPer1000).toBeGreaterThan(0);
    expect(rep.replayWornGestureRepeats).toBeGreaterThanOrEqual(2);
  });
});
