import { describe, it, expect, vi } from "vitest";
import { playMixGame } from "../support/houseMixDriver";
import { GameSessionRegistry } from "../../src/composition/registry";
import { buildEngineCore } from "../../src/composition/engineRoot";
import { VisibleStateService } from "../../src/services/VisibleStateService";
import { PLAYER } from "../../src/domain/ids";
import { choreSubject, routineWords, subjectFromWords } from "../../src/engine/choreFeud";
import { cleanRoutineWords, validRoutine, type Routine } from "../../src/engine/routines";

/**
 * ORW-1611 (ORW-48 leftovers). (1) A chore feud's subject is written from the pair's own routine records (the 11-17 no-short-lists rule: no table of objects).
 * (2) A pair's boiling-over goes through the 0091 trigger check as a spark for both of them. (3) The feud's steps carry the what-fired kinds feud-recur and feud-blowup.
 * Played seasons through the real orchestrator; roles only.
 */
type Any = any; // eslint-disable-line @typescript-eslint/no-explicit-any

/** Each houseguest the 0091 check weighed, with the spark it weighed them against (`strain` reads the soul, then `shouldFire` takes the spark). */
const evaluated: Array<{ soul: unknown; spark: number }> = [];
vi.mock("../../src/engine/triggers", async (importOriginal) => {
  const real = await importOriginal<typeof import("../../src/engine/triggers")>();
  let soul: unknown;
  return {
    ...real,
    strain: (s: unknown, ...rest: unknown[]) => { soul = s; return (real.strain as (...a: unknown[]) => number)(s, ...rest); },
    shouldFire: (...a: unknown[]) => { evaluated.push({ soul, spark: a[2] as number }); return (real.shouldFire as (...x: unknown[]) => boolean)(...a); },
  };
});

/** A routine's own words as the kept subject holds them: its time, act and room (ORW-1611 review: authored words are the player's only once they know the routine, so the kept subject never carries them). */
const ownWords = (r: Routine): string => `${r.slot} ${r.action} in the ${r.place}`.replace(/-/g, " ");

const routine = (over: Partial<Routine>): Routine => ({ slot: "morning", place: "kitchen", action: "cook", company: "alone", strength: 0.7, source: "floor", ...over });

describe("the feud subject comes from the pair's own routines (ORW-1611)", () => {
  it("two casts with different routine sheets get different subjects, each traced to their own records", () => {
    const clash = { place: "kitchen", timeOfDay: "morning" };
    const castA = [[routine({ gist: "makes the first pot of coffee before anyone is up" })], [routine({ slot: "night", action: "tell-stories", place: "living-room" })]];
    const castB = [[routine({ slot: "evening", action: "work-out", place: "backyard" })], [routine({ slot: "afternoon", action: "nap", place: "bedroom-a" })]];
    const a = choreSubject(castA, clash, () => 0.5), b = choreSubject(castB, clash, () => 0.5);
    expect(a).not.toBe(b);
    for (const [cast, subject] of [[castA, a], [castB, b]] as const) for (const sheet of cast) expect(subject).toContain(routineWords(sheet[0]!));
    expect(choreSubject([[], []], clash, () => 0.5), "no routine behind it: the plain chores in the room").toContain("kitchen");
  });

  it("on played seasons every recorded subject is in the pair's own routine words, feud steps are marked, and a boiling-over sparks the 0091 check", async () => {
    let traced = 0, recur = 0, blowups = 0, sparkedOnlyByFeud = 0;
    const missed: string[] = [];
    const subjects = new Set<string>();
    for (const seed of [8, 11, 3]) {
      let sess: Any, armed = false, seenEvents = 0;
      await playMixGame(seed, 2500, {
        advanceEvery: 6, stopAtWeek: 8,
        onStep: (s) => {
          sess = s;
          if (armed || !sess.house) return;
          armed = true;
          // every houseguest carries a trigger that never fires (volatility 0), so the 0091 check is seen weighing them without changing the season (re-armed each tick: a character can be re-authored)
          const arm = (): void => {
            for (const n of sess.house.npcs) {
              const el = n.character.hiddenElements.find((e: Any) => e.kind === "trigger") ?? n.character.hiddenElements[0];
              if (el) Object.assign(el, { kind: "trigger", eruptionKind: "blow-up", volatility: 0, fired: undefined });
            }
          };
          const real = sess.runTriggerEruptions.bind(sess);
          sess.runTriggerEruptions = (events: Any, given: ReadonlyMap<string, number>) => {
            arm();
            const all = events.queryAll() as Any[];
            const fresh = all.slice(seenEvents).filter((e) => e.feud === "blowup");
            seenEvents = all.length;
            const awake = sess.awakeNow?.();
            const want = fresh.flatMap((e) => String(e.id).slice("chore-blowup:".length).split("|"))
              .filter((id: string) => (given.get(id) ?? 0) < 1 && (!awake || awake.has(id)) && !sess.live.evictionOrder.includes(id));
            evaluated.length = 0;
            real(events, given);
            if (sess.eruptionCount >= 3) return; // the season's eruption cap stops the check before it weighs anyone
            const soulOf = new Map(sess.house.npcs.map((n: Any) => [n.soul, n.id] as const));
            const got = new Map(evaluated.map((x) => [soulOf.get(x.soul), x.spark] as const));
            for (const id of want) { sparkedOnlyByFeud++; if (got.get(id) !== 1) missed.push(`seed ${seed}: weighed at ${got.get(id) ?? "nothing"} (spark given by the tick: ${given.get(id) ?? "none"})`); } // collected, not thrown: the tick is fail-closed and would swallow a throw
          };
        },
      });
      const events = sess.record.events() as Any[];
      for (const [key, r] of Object.entries((sess.live.choreFeuds ?? {}) as Record<string, { n: number; subject?: string; blown?: true }>)) {
        if ((r as { fromHistory?: true }).fromHistory) continue; // 12-14 ruling: a pair with an earlier clash on record quarrels about that (feudSubjectFromHistory1611.test.ts)
        const words = key.split("|").flatMap((id) => (sess.live.routines?.[id] ?? []).map(ownWords));
        expect(words.length, `seed ${seed}: the pair's routines are on record`).toBeGreaterThan(0);
        expect(words.some((w) => r.subject!.includes(w)), `seed ${seed}: the subject is written from the pair's own routines`).toBe(true);
        // review of #4334: from the routine picked at the clash for each of the two (kept by key), not just any routine of theirs
        const rr = r as { picks?: string[]; place?: string; subject?: string };
        expect(rr.picks, `seed ${seed}: the picks are kept`).toBeDefined();
        const ids = key.split("|");
        const picked = rr.picks!.flatMap((k, i) => (k ? [(sess.live.routines?.[ids[i]!] ?? []).find((x: Routine) => `${x.slot}:${x.place}:${x.action}` === k) as Routine] : []));
        expect(picked.every(Boolean), `seed ${seed}: each pick is one of that houseguest's routines`).toBe(true);
        expect(r.subject, `seed ${seed}: the subject is exactly the picked routines' words`).toBe(subjectFromWords(picked.map((x) => routineWords(x)), rr.place!));
        traced++;
        subjects.add(r.subject!);
        const loud = events.filter((e) => e.id === `chore-blowup:${key}`);
        for (const e of loud) expect(e.feud).toBe("blowup");
        blowups += loud.length;
      }
      recur += events.filter((e) => e.feud === "recur").length;
    }
    expect(traced).toBeGreaterThan(0);
    expect(subjects.size, "subjects vary with the houseguests, not a dozen fixed phrases").toBeGreaterThan(13);
    expect(recur, "feud-recur fires").toBeGreaterThan(0);
    expect(blowups, "feud-blowup fires").toBeGreaterThan(0);
    expect(missed, "a boiling-over is a full spark in the 0091 check for each of the pair").toEqual([]);
    expect(sparkedOnlyByFeud, "some boiling-over was weighed by the 0091 check at a spark it would not have had without the feud").toBeGreaterThan(0);
  }, 1_800_000);
});

// ── ORW-1611 review (#4328) ──

describe("the feud's authored words and markers (review)", () => {
  it("a routine's authored words reach the feud line with no control characters (model output is flattened)", () => {
    const said = routineWords(routine({ gist: "makes coffee\nat dawn\u0007 and\u001b[31m sings\u007f loudly" }), true);
    expect(said).not.toMatch(/[\u0000-\u001f\u007f]/);
    expect(said).toBe('"makes coffee at dawn and sings loudly"');
  });

  it("the feud marker is engine-only: a witnessed quarrel the player sees carries no `feud` field in the player's projection", () => {
    const core = buildEngineCore();
    core.events.record({ id: "roomlife:review", ts: 1, type: "conflict", initiator: "npc:1", witnessSet: ["npc:1", "npc:2", PLAYER], hidden: false, content: "two houseguests are back at it over the dishes", feud: "recur" } as Any);
    const svc = new VisibleStateService(core.events, core.knowledge);
    const seen = svc.getVisibleStateFor(PLAYER).visibleEvents.find((e) => e.type === "conflict")!; // ORW-1624: the outward id is an opaque digest, so it is found by what it is
    expect(seen, "the player saw the quarrel").toBeDefined();
    expect("feud" in seen, "the marker would tell the player of earlier, unseen quarrels").toBe(false);
    expect(svc.visibleEventsSince(PLAYER, 0).some((e) => "feud" in e)).toBe(false);
    expect(core.events.queryAll().find((e) => e.id === "roomlife:review")!.feud, "the stored event keeps it").toBe("recur");
  });

  it("a boiling-over's spark is kept until the next 0091 check, across a stretch that never reached it, then spent", () => {
    const sb = new GameSessionRegistry().sandboxFor("feud-spark-kept");
    const s = sb.session as Any;
    s.createCharacter({ playerName: "The Player", seed: 8 });
    s.setTriggersEnabled(true);
    const [a, b] = [s.house.npcs[0].id, s.house.npcs[1].id];
    for (const n of s.house.npcs) {
      const el = n.character.hiddenElements.find((e: Any) => e.kind === "trigger") ?? n.character.hiddenElements[0];
      if (el) Object.assign(el, { kind: "trigger", eruptionKind: "blow-up", volatility: 0, fired: undefined });
    }
    // the boiling-over happened in a stretch that returned before its trigger check (nothing ran the check); the game moves on before the next check
    s.feudSparks.push(a, b);
    s.noteMessage({ messageId: "between" });
    s.awakeNow = () => undefined; // both of the pair are up for the check
    evaluated.length = 0;
    s.runTriggerEruptions(sb.engine.events, new Map()); // the next check, with no fresh spark of its own
    const soulOf = new Map(s.house.npcs.map((n: Any) => [n.soul, n.id] as const));
    const got = new Map(evaluated.map((x) => [soulOf.get(x.soul), x.spark] as const));
    expect(got.get(a), "weighed at the boiling-over's spark").toBe(1);
    expect(got.get(b)).toBe(1);
    evaluated.length = 0;
    s.runTriggerEruptions(sb.engine.events, new Map());
    expect(evaluated, "spent by that check").toEqual([]);
  });
});

// ── ORW-1611 review 2 (independent review): the gist is the player's only once they know the routine; authored words are cleaned once, at validation ──

describe("the routine's authored words are the player's only once they know the routine", () => {
  const GIST = "slips out at dawn to keep a private promise";

  it("pure: without knowing the routine the subject is its time, act and room; knowing it, the authored words", () => {
    const sheets = [[routine({ gist: GIST })], [routine({ slot: "night", action: "tell-stories", place: "living-room" })]];
    const clash = { place: "kitchen", timeOfDay: "morning" };
    expect(choreSubject(sheets, clash, () => 0.5)).not.toContain("private promise");
    expect(choreSubject(sheets, clash, () => 0.5)).toContain("morning cook in the kitchen");
    expect(choreSubject(sheets, clash, () => 0.5, (side) => side === 0)).toContain(GIST);
  });

  it("played seam: a day-1 quarrel does not carry the gist, and the same pair's quarrel does once the player has learned that routine", () => {
    const sb = new GameSessionRegistry().sandboxFor("feud-gist-known");
    sb.session.createCharacter({ playerName: "The Player", archetype: "floater", seed: 41 });
    const sess = sb.session as Any;
    const [a, b] = sess.house.npcs.map((n: Any) => n.id) as string[];
    sess.live.routines = { ...(sess.live.routines ?? {}), [a!]: [routine({ gist: GIST, source: "authored" })], [b!]: [routine({ slot: "night", action: "tell-stories", place: "living-room" })] };
    const key = [a, b].sort().join("|");
    const first = sess.choreFeudSubject(key, "kitchen", "morning", 41) as string;
    expect(first, "day 1: the player has never seen the routine").not.toContain("private promise");
    expect(sess.live.choreFeuds[key].subject, "the kept subject never carries authored words").not.toContain("private promise");
    const keptBefore = sess.live.choreFeuds[key].subject as string;
    sess.live.routineSightings = { [a!]: { "morning:kitchen:cook": [1, 2, 3] } };
    expect(sess.choreFeudSubject(key, "kitchen", "morning", 41), "the player knows the routine now").toContain(GIST);
    expect(sess.live.choreFeuds[key].subject, "the kept subject is unchanged").toBe(keptBefore);
  });

  it("played seam: the words the player learns are the cleaned ones", () => {
    const sb = new GameSessionRegistry().sandboxFor("feud-gist-cleaned");
    sb.session.createCharacter({ playerName: "The Player", archetype: "floater", seed: 43 });
    const sess = sb.session as Any;
    const [a, b] = sess.house.npcs.map((n: Any) => n.id) as string[];
    const authored = validRoutine({ slot: "morning", place: "kitchen", action: "cook", gist: "waters\u202e the\u200b plants" }, new Set(["kitchen"]), new Set(["morning"]), new Set(["cook"]));
    expect(authored?.gist, "cleaned when validated").toBe("waters the plants");
    sess.live.routines = { ...(sess.live.routines ?? {}), [a!]: [routine({ gist: authored!.gist, source: "authored" })], [b!]: [routine({ slot: "night", action: "tell-stories", place: "living-room" })] };
    sess.live.routineSightings = { [a!]: { "morning:kitchen:cook": [1, 2, 3] } };
    const line = sess.choreFeudSubject([a, b].sort().join("|"), "kitchen", "morning", 43) as string;
    expect(line).toContain("waters the plants");
    expect(line).not.toMatch(/[\u200b-\u200d\u202a-\u202e]/);
  });
});

describe("authored routine words are cleaned once, when the routine is validated", () => {
  const rooms = new Set(["kitchen"]), slots = new Set(["morning"]), acts = new Set(["cook"]);
  const clean = (gist: string): string | undefined => validRoutine({ slot: "morning", place: "kitchen", action: "cook", gist }, rooms, slots, acts)?.gist;

  it("C0, DEL and C1 controls (incl. U+0085 and the 8-bit CSI U+009B), bidi overrides, zero-width characters and ANSI fragments are gone", () => {
    const got = clean("makes\u0085coffee \u009b31mat\u202e dawn\u2066 and\u200b sings\u2060 \u001b[1;31mloudly [31m then\u0007 naps\u007f")!;
    expect(got).toBe("makes coffee at dawn and sings loudly then naps");
    expect(got).not.toMatch(/[\u0000-\u001f\u007f-\u009f\u200b-\u200d\u2060\u202a-\u202e\u2066-\u2069]/);
  });

  it("every Unicode format control goes, left-to-right and right-to-left marks and the Arabic letter mark included", () => {
    expect(clean("hums\u200e the\u200f tune\u061c softly\ufeff")).toBe("hums the tune softly");
  });

  it("ORW-1629: an operating-system-command string goes whole, payload included, whichever way it ends", () => {
    expect(cleanRoutineWords("\u001b]0;window title\u0007stargazing")).toBe("stargazing");
    expect(cleanRoutineWords("\u001b]8;;https://example.invalid\u001b\\reads\u001b]8;;\u001b\\ a book")).toBe("reads a book");
    expect(cleanRoutineWords("\u009d0;title\u009cstargazing")).toBe("stargazing");
  });

  it("ordinary brackets survive", () => {
    expect(clean("hums [sic] the theme")).toBe("hums [sic] the theme");
  });

  it("the 160-character cap never cuts an emoji in half", () => {
    const got = clean("a".repeat(159) + "\u{1F600}\u{1F600}")!;
    expect(Array.from(got).length).toBe(160);
    expect(got.endsWith("\u{1F600}")).toBe(true);
    expect(/[\ud800-\udbff]$/.test(got)).toBe(false);
  });

  it("the routine the player learns is told in the cleaned words", () => {
    expect(cleanRoutineWords("waters\u202e the\u200b plants")).toBe("waters the plants");
  });
});
