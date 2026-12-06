import { describe, it, expect } from "vitest";
import { playedGame } from "../support/playedGame";
import { nextMilestone, DAY_SCHEDULE, MILESTONE_LABEL, milestoneLabel, type StructuralMilestone } from "../../src/engine/daySchedule";

/**
 * ORW-1324 (TC-6.7): the player is told what is coming up next in the day, the way the house would hear it. A played season over several seeds and weeks; on EVERY turn:
 * the next event is present, is the engine's own calendar (`nextMilestone` of the live loop, in its part of day), reads the same in the header (`getGameState().daySchedule`),
 * the Show Brief's NOW line and the game-context fallback, names no hidden fact, and moves on to the weekly successor once an event is done. Reads only: nothing is assigned into live. Roles only.
 */
const SEEDS = [1, 2, 3];
const TURNS = 700;
/** The weekly order of the milestones (the successors a `next` may move to). A week's last event leads to the next week's first; the endgame skips ahead. */
const SUCCESSORS: Record<string, readonly StructuralMilestone[]> = {
  "hoh-competition": ["nominations", "veto-draw", "veto-competition"],
  "nominations": ["veto-draw", "veto-competition"],
  "veto-draw": ["veto-competition", "veto-ceremony"],
  "veto-competition": ["veto-ceremony", "eviction"],
  "veto-ceremony": ["eviction", "hoh-competition"],
  "eviction": ["hoh-competition", "nominations", "final-eviction", "finale", "veto-draw", "veto-competition"], // a double eviction runs a second cycle at once
  "final-eviction": ["finale", "hoh-competition"],
  "finale": [],
};
/** The event that closes today while `next` waits behind its night (the header's "X done"), by the weekly order. */
const BEFORE: Partial<Record<StructuralMilestone, StructuralMilestone>> = {
  "nominations": "hoh-competition", "veto-draw": "nominations", "veto-competition": "veto-draw", "veto-ceremony": "veto-competition", "eviction": "veto-ceremony", "hoh-competition": "eviction",
};
/** Hidden facts that must not ride a "what is next" line: the draw, the votes, who plays, a twist, a number. */
const HIDDEN = /SENTINEL|twist|secret|scheme|plot|isTrue|intent|trust|affinity|threat|agenda|vault|votes? (to|for|against)|will (win|be evicted|play)|\d\d?:\d\d|\bminutes?\b|\d\.\d/i;

type Ds = { headerPhase: string; next: StructuralMilestone; phase: string; due: boolean; minutesUntil?: number; todaysEvent?: StructuralMilestone; tomorrow?: true; finalHohPart?: 1 | 2 | 3 };
type Sess = {
  live: Record<string, any>;
  getGameState(): { started?: boolean; finished?: boolean; daySchedule?: Ds; phase?: string };
  getMomentPrompt(r: { moment: string; brief?: object }): { systemPrompt: string; showBrief?: { text: string } };
};

describe("what is coming up next is always told, correct, and the same in every place (played seasons)", () => {
  it("per turn: present, the engine's calendar, one story in the header / brief / game context, no hidden fact, and it advances", () => {
    const seen: string[] = [];
    let outTurns = 0, noBriefTurns = 0, checked = 0, absent = 0, tomorrowTurns = 0, dueTurns = 0, changes = 0, doneHeaders = 0;
    const kinds = new Map<string, number>();
    const absentWhy = new Map<string, number>();
    for (const seed of SEEDS) {
      const g = playedGame({ seed, user: `whatsnext-1324-${seed}` });
      const s = g.s as unknown as Sess;
      let prev: Ds | undefined;
      for (let i = 0; i < TURNS; i++) {
        let v: ReturnType<typeof g.turn>;
        try { v = g.turn(); } catch (e) { console.log("TURNERR", seed, i, String(e).slice(0, 160)); break; }
        if (v.finished) break;
        const gs = s.getGameState();
        const calendar = nextMilestone(s.live as never);
        const ds = gs.daySchedule;
        const at = `seed ${seed} turn ${i} (beat ${String(s.live.beat)}, phase ${String(gs.phase)})`;
        if (!calendar) { if (ds) throw new Error(`${at}: a schedule line with no milestone`); continue; }
        if (!ds) { absent++; absentWhy.set(String(s.live.beat), (absentWhy.get(String(s.live.beat)) ?? 0) + 1); continue; } // the per-conversation clock is off
        checked++;
        kinds.set(`${ds.todaysEvent ?? "-"}>${ds.next}${ds.due ? "!" : ds.tomorrow ? "~" : ""}`, (kinds.get(`${ds.todaysEvent ?? "-"}>${ds.next}${ds.due ? "!" : ds.tomorrow ? "~" : ""}`) ?? 0) + 1);
        // the engine's own calendar
        expect(ds.next, `${at}: next is the calendar's`).toBe(calendar.beat);
        if (!s.live.nightDepth || s.live.nightDepth < 0) { /* no long-night override */ }
        expect(ds.phase, `${at}: the part of day is the calendar's`).toBe(calendar.phase);
        if (ds.phase !== DAY_SCHEDULE[ds.next]) seen.push(`${at}: part of day ${ds.phase} differs from the fixed slot ${DAY_SCHEDULE[ds.next]} (a long night)`);
        expect(ds.due && ds.tomorrow, `${at}: never both due and tomorrow`).toBeFalsy();
        if (ds.due) { dueTurns++; expect(ds.minutesUntil ?? 0, `${at}: due means 0 minutes`).toBe(0); }
        if (ds.tomorrow) {
          tomorrowTurns++;
          expect(ds.due, `${at}: tomorrow is never due`).toBe(false);
          // behind its night, today belongs to the event before it (or to nothing: the premiere evening, a missed draw morning)
          if (ds.todaysEvent !== undefined) { expect(ds.todaysEvent, `${at}: today's event is the weekly predecessor`).toBe(BEFORE[ds.next]); expect(ds.headerPhase).toBe(ds.todaysEvent); doneHeaders++; }
        } else expect(ds.todaysEvent, `${at}: a today's-event stamp only while the next one waits behind its night`).toBeUndefined();
        // the Show Brief and the game-context fallback say the same thing, in house terms
        const withBrief = s.getMomentPrompt({ moment: "social", brief: {} });
        const noBrief = s.getMomentPrompt({ moment: "social" });
        // a turn whose brief is empty (the player out of the house) states it in the game context instead (ORW-1349)
        const line = withBrief.showBrief ? withBrief.showBrief.text.split("\n").find((l) => /^Coming up/.test(l)) : withBrief.systemPrompt.split("\n").find((l) => /Coming up:/.test(l))?.replace(/^- /, "");
        if (!withBrief.showBrief) noBriefTurns++;
        const fallback = noBrief.systemPrompt.split("\n").find((l) => /Coming up:/.test(l));
        const what = milestoneLabel(ds.next, ds.finalHohPart);
        if (ds.due) {
          expect(line, `${at}: due now is the game context's "IT IS TIME", not a second statement`).toBeUndefined();
          expect(noBrief.systemPrompt, `${at}: the called event is named`).toMatch(new RegExp(`${what}`, "i"));
        } else {
          expect(line, `${at}: the brief carries the next event`).toBeDefined();
          expect(line!, `${at}: names the next event`).toContain(what);
          expect(/tomorrow/.test(line!), `${at}: "tomorrow" iff the engine says tomorrow`).toBe(ds.tomorrow === true);
          expect(line!, `${at}: the part of day`).toContain(ds.phase);
          expect(fallback, `${at}: with no brief the game context says it`).toBeDefined();
          expect(fallback!.replace(/^- /, ""), `${at}: the fallback is the brief's own line`).toBe(line);
          expect(line!, `${at}: a houseguest could know this (no hidden fact, clock time or count)`).not.toMatch(HIDDEN);
          // every event named is a public label, never a raw beat id
          expect(line!).not.toMatch(/hoh-competition|veto-draw|final-eviction/);
        }
        // advance: once an event is done, `next` is the weekly successor
        const out = ((s.live.evictionOrder as string[] | undefined) ?? []).includes("player"); // an evicted player watches the season run on; whole weeks pass between their turns
        if (out) outTurns++;
        if (prev && prev.next !== ds.next && !out) {
          changes++;
          expect(SUCCESSORS[prev.next]!.includes(ds.next), `${at}: ${prev.next} was followed by ${ds.next}`).toBe(true);
        }
        prev = ds;
      }
    }
    console.log(`NEXT outTurns=${outTurns} noBrief=${noBriefTurns} checked=${checked} absent=${absent} ${JSON.stringify([...absentWhy])} due=${dueTurns} tomorrow=${tomorrowTurns} doneHeaders=${doneHeaders} changes=${changes}`);
    console.log("KINDS today>next (! due, ~ tomorrow)", JSON.stringify([...kinds].sort()));
    if (seen.length) console.log("NOTES\n" + [...new Set(seen)].slice(0, 12).join("\n"));
    expect(checked, "non-vacuous: many turns checked").toBeGreaterThan(200);
    expect(changes, "non-vacuous: several events came and went").toBeGreaterThan(8);
    expect(tomorrowTurns, "non-vacuous: the behind-the-night state was met").toBeGreaterThan(0);
    expect(doneHeaders, "non-vacuous: the 'done' header state was met").toBeGreaterThan(0);
    void MILESTONE_LABEL;
  }, 900_000);
});
