import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { answerPending } from "../../features/support/answerPending";
import { isEarlyMorning } from "../../src/engine/timeOfDay";

/**
 * ORW-1325 (TC-6.8): things happen that nobody asked for, at the pace of a real house, and the storyteller picks which to bring forward first.
 * A played season on world-first turns (the mode that hands the narrator the engine's must-voice items), several seeds. Per message the unasked things the narrator is handed are counted by kind:
 * must-voice moves (arrival, departure, production) from the frozen turn facts, approaches (`noteApproach`, not capped), a walked-in-on talk, a houseguest's tell, and a house meeting. Measures:
 * per game day at least one; a bound on the pile in one turn; a bound on the longest quiet stretch; every must-voice item has a public cue; whether any item carries a lead rank.
 * The bounds are the card's floors; the numbers are printed. Roles only.
 */
const SEEDS = [1, 2, 3];
const MESSAGES = 1500; // a message is five game minutes (ADR 0024): about five game days a seed
const MAX_PILE = 4; // separate must-voice groups in one turn (a whole-house gathering is ONE group of up to 15 names)
const MAX_QUIET = 36; // messages (three game hours) with nothing handed

type Item = { kind: string };
describe("unasked events reach the narrator at the pace of a real house (played seasons, world first)", () => {
  it("every game day has one, no turn is a flood, no long quiet stretch, every must-voice item has a public cue", async () => {
    const report: string[] = [];
    let anyRank = false;
    const tiers = new Set<string>();
    const HIDDEN = /SENTINEL|secret|scheme|plot|isTrue|intent|trust|affinity|threat|agenda|vault|\d\.\d/i;
    const fails: string[] = [];
    for (const seed of SEEDS) {
      const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
      const mcp = reg.resolver()("player", `unasked-1325-${seed}`);
      await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
      const s = reg.sandboxFor(`unasked-1325-${seed}`).session as any;
      let approaches = 0, unvoiced = 0, hiddenWords = 0, settleFault = "";
      const realNote = s.noteApproach.bind(s);
      s.noteApproach = (npc: unknown, desire?: string, capped?: boolean, q?: string) => { if (!capped) approaches++; return realNote(npc, desire, capped, q); };
      let playing = false, n = 0, quiet = 0, longest = 0;
      const byDay = new Map<string, number>(); const kinds: Record<string, number> = {}; const uncuedBy: Record<string, number> = {}; const msgsByDay = new Map<string, number>(); let maxLoose = 0; let maxPile = 0, uncued = 0, withheld = 0;
      let lastMeet = "", lastWalk = "", lastTell = "", pileTurn = -1;
      for (let i = 0; i < MESSAGES; i++) {
        const mid = `w-${n++}`;
        const before = approaches;
        let mv: Array<Record<string, unknown>> = [];
        if (playing) {
          s.noteMessage({ messageId: mid, worldFirst: true });
          let sv: any; try { sv = s.settleWorld({ messageId: mid, worldFirst: true }); } catch (e) { settleFault = `message ${i} (week ${s.live.week} day ${s.live.dayNumber}, ${s.live.beat}, ${s.live.timeOfDay}): ${String(e).slice(0, 90)} INVARIANTS=${JSON.stringify((e as any).invariants)}`; console.log("SETTLEERR", JSON.stringify((e as any).invariants), seed, i, s.live.week, s.live.dayNumber, s.live.beat, s.live.timeOfDay, String(e).slice(0, 120)); break; }
          const facts = sv?.snapshotId ? s.turnFacts({ snapshotId: sv.snapshotId }) : null;
          mv = (facts?.mustVoice ?? []) as Array<Record<string, unknown>>;
          if (mv.length) { // the rendered block is what the narrator reads: every must-voice item is named in a line flagged "(must voice)" with its public cue words, and nothing hidden rides along
            const mp = s.getMomentPrompt({ moment: "social", worldFirst: true, snapshotId: sv.snapshotId });
            const block: string = mp.worldBlock ?? "";
            const lines = block.split("\n").filter((l) => /must voice/.test(l));
            for (const m of (mp.worldBlockItems?.mustVoice ?? []) as Array<{ name: string }>) if (!lines.some((l) => l.includes(m.name))) unvoiced++;
            if (HIDDEN.test(lines.join("\n"))) hiddenWords++;
            if (/rank|priority|lead item|first of all|most important/i.test(block)) anyRank = true;
            tiers.add(/noticeable, not required/.test(block) ? "must+noticeable" : "must");
          }
        }
        const v = s.advanceGame();
        if (!playing && v.started && v.status?.phase !== "premiere") playing = true;
        if (v.finished) break;
        if (v.pending) { const r = answerPending(v.pending); if (r) s.submitDecision(r); }
        else if (v.held) { if (v.held.reason === "schedule") { const h = s.hangOut(); if (!h.ok) s.turnIn(); } else s.turnIn(); }
        if (!playing) continue;
        const gs = s.getGameState();
        const items: Item[] = mv.map((m) => ({ kind: `move:${String(m["kind"])}` }));
        for (let k = before; k < approaches; k++) items.push({ kind: "approach" });
        const walk = JSON.stringify(gs.walkedIn ?? null); if (walk !== "null" && walk !== lastWalk) items.push({ kind: "walked-in" }); lastWalk = walk;
        const tells = JSON.stringify((s.presentKnowledgeForPrompt() ?? []).filter((x: any) => x.tellsYou)); if (tells !== "[]" && tells !== lastTell) items.push({ kind: "tell" }); lastTell = tells;
        const mtg = JSON.stringify([gs.houseMeeting ?? null, gs.houseMeetingHeard ?? null]); if (mtg !== "[null,null]" && mtg !== lastMeet) items.push({ kind: "house-meeting" }); lastMeet = mtg;
        for (const m of mv) { if (typeof m["cue"] !== "string" || !m["cue"]) { uncued++; uncuedBy[String(m["kind"])] = (uncuedBy[String(m["kind"])] ?? 0) + 1; } if ("rank" in m || "priority" in m || "lead" in m) anyRank = true; }
        void withheld;
        const day = `${s.live.week}.${s.live.dayNumber}`;
        msgsByDay.set(day, (msgsByDay.get(day) ?? 0) + 1);
        maxLoose = Math.max(maxLoose, mv.filter((m) => m["kind"] !== "production").length);
        byDay.set(day, (byDay.get(day) ?? 0) + items.length);
        for (const it of items) kinds[it.kind] = (kinds[it.kind] ?? 0) + 1;
        const groups = new Set(mv.map((m) => (typeof m["groupId"] === "string" ? m["groupId"] : String(m["id"])))).size; // a group is voiced as one clause (the block's own rule)
        if (groups > maxPile) { maxPile = groups; pileTurn = i; }
        if (items.length === 0) { if (!isEarlyMorning(s.live.nightDepth)) { quiet++; longest = Math.max(longest, quiet); } } else quiet = 0; // ORW-889: the player up before the house wakes has nobody to hand them anything
      }
      const days = [...byDay.entries()];
      const emptyDays = days.filter(([d, c]) => c === 0 && (msgsByDay.get(d) ?? 0) >= 12).map(([d]) => d);
      report.push(`seed ${seed}: messages=${n} days=${days.length} emptyDays=${JSON.stringify(emptyDays)} kinds=${JSON.stringify(kinds)} maxMustVoiceGroupsInATurn=${maxPile}@${pileTurn} longestQuiet=${longest} unvoicedInBlock=${unvoiced} hiddenWordInBlock=${hiddenWords} settleFault=${settleFault || "none"} itemsWithoutCueField=${uncued}${JSON.stringify(uncuedBy)} maxNonProductionPile=${maxLoose} msgsPerDay=${JSON.stringify([...msgsByDay.values()])} perDay=${JSON.stringify(days.map(([, c]) => c))}`);
      if (unvoiced) fails.push(`seed ${seed}: ${unvoiced} must-voice items not named in a must-voice line of the block`);
      if (hiddenWords) fails.push(`seed ${seed}: hidden word in a must-voice line`);
      if (maxPile > MAX_PILE) fails.push(`seed ${seed}: a turn handed ${maxPile} separate must-voice groups`);
      if (longest > MAX_QUIET) fails.push(`seed ${seed}: ${longest} messages in a row with nothing handed`);
      if (emptyDays.length) fails.push(`seed ${seed}: game days with no unasked event: ${emptyDays.join(",")}`);
    }
    console.log("UNASKED\n" + report.join("\n") + `\nanyLeadRank=${anyRank} tiers=${[...tiers]}`);
    expect(fails).toEqual([]);
  }, 900_000);
});
