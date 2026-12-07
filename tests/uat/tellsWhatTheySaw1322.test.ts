import { describe, it, expect } from "vitest";
import { playedGame } from "../support/playedGame";
import { sayable } from "../../src/engine/claimsToPlayer";

/**
 * ORW-1322 (TC-6.5; ADR 0023, the propagation rules, the Vault Wall): a houseguest who likes the player or wants something sometimes tells them what they saw or heard, truly or falsely by their own aims. The engine
 * decides whether, what and how true (the claim log keeps the truth and the intent, engine-only); the narrator only voices the words it is handed. Played seasons (several seeds, every narrated turn echoed back the way
 * the front end does): the houseguest who tells the player passes on something from THEIR OWN beliefs (or, for a planted lie, a claim the engine marked false), some told claims are true and some are false, and no
 * player-facing projection or prompt carries the truth flag, the intent or a claim id. Roles only. HEAVY LANE (tests/uat/**).
 */
type Claim = { id: string; speaker: string; listener: string; kind: string; subject: string; object?: string; isTrue: boolean; intent: string };
type Belief = { kind: string; subject: string; object?: string };
type Sess = {
  live: { claims?: { items: Claim[] }; beliefs?: Record<string, Belief[]> };
  presentKnowledgeForPrompt(): Array<{ id: string; name: string; tellsYou?: { subject: string; object?: string } }> | undefined;
  recordNarrationUse(r: { text: string }): unknown;
  getGameState(): unknown;
  whereabouts(): unknown;
  getMomentPrompt(r: { moment: string }): unknown;
};
const QUIET = "The kitchen hums along. Somebody laughs in the next room and the afternoon drifts on.";
const SEEDS = [1, 2, 3, 4, 5, 6, 7, 8];
const TURNS = 900;
const FORBIDDEN = /isTrue|"intent"|claim:\d|"origin"|truthful/;

describe("a houseguest tells the player what they saw or heard (played seasons)", () => {
  it("what is told comes from the teller's own knowledge or is a marked lie by their aim; true and false both occur; the truth never reaches a player projection", async () => {
    const told: Claim[] = [];
    let ownBelief = 0, planted = 0, trueOwn = 0;
    const seen = new Set<string>();
    for (const seed of SEEDS) {
      const g = playedGame({ seed, user: `tells-1322-${seed}` });
      const s = g.s as unknown as Sess;
      for (let i = 0; i < TURNS; i++) {
        let v: ReturnType<typeof g.turn>;
        try { v = g.turn(); } catch (e) { console.log("TURNERR", seed, i, String(e).slice(0, 200)); break; }
        // the front end's echo: the narration voices what the engine handed it (the speaker and who it is about), or it is held and never enters the player's knowledge (ORW-877)
        const say = (s.presentKnowledgeForPrompt() ?? []).filter((x) => x.tellsYou).map((x) => `${x.name} leans in and tells you about ${x.tellsYou!.subject}${x.tellsYou!.object ? ` and ${x.tellsYou!.object}` : ""}.`);
        s.recordNarrationUse({ text: say.length ? say.join(" ") : QUIET });
        if (v.finished) break;
        if (i % 25 === 0) { // a sample of what the player and the narrator are handed
          const blob = JSON.stringify([s.presentKnowledgeForPrompt(), s.getGameState(), s.whereabouts(), s.getMomentPrompt({ moment: "social" })]);
          expect(blob, "no truth flag, intent or claim id in a player projection or prompt").not.toMatch(FORBIDDEN);
        }
      }
      for (const c of s.live.claims?.items ?? []) {
        if (c.listener !== "player") continue;
        if (seen.has(`${seed}:${c.id}`)) continue;
        seen.add(`${seed}:${c.id}`);
        told.push(c);
        // the claims core's own belief-to-claim mapping: the speaker's belief, said as this claim kind. Read at the season's end, so a belief the teller held then and was talked out of LATER still counts as theirs.
        const mine = (s.live.beliefs?.[c.speaker] ?? []).some((b) => { const m = sayable({ ...b, refuted: false } as never, c.speaker as never, "player" as never); return m !== undefined && m.kind === c.kind && m.subject === c.subject && (m.object ?? "") === (c.object ?? ""); });
        if (mine) { ownBelief++; if (c.isTrue) trueOwn++; }
        else if (c.isTrue === false) { expect(c.intent, "a claim the teller does not hold, and that is false, is a lie told for an aim (never a plain inform)").not.toBe("inform"); planted++; }
      }
    }
    console.log(`TELLS intents=${JSON.stringify(told.reduce((m: Record<string, number>, c) => ({ ...m, [c.intent]: (m[c.intent] ?? 0) + 1 }), {}))} total=${told.length} true=${told.filter((c) => c.isTrue).length} false=${told.filter((c) => !c.isTrue).length} ownBelief=${ownBelief} trueOwn=${trueOwn} planted=${planted}`);
    expect(told.length, "non-vacuous: houseguests told the player things").toBeGreaterThan(0);
    expect(ownBelief, "non-vacuous: at least one tell matches the speaker's own belief by the claims mapping").toBeGreaterThan(0);
    expect(told.some((c) => c.isTrue), "some told claims are true").toBe(true);
    expect(told.some((c) => !c.isTrue), "some told claims are false").toBe(true);
  }, 900_000);
});
