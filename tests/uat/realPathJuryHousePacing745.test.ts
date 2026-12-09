import { describe, it, expect } from "vitest";
import { resolvePending } from "../../features/support/answerPending";
import { endHeldNightSync } from "../support/heldNight";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER } from "../../src/domain/ids";
import { JURY_HOUSE_PACING } from "../../src/engine/juryHouseConstants";

/**
 * ORW-745 (0129 leftovers): the jury house for a PLAYER who is a juror, reached by PLAYING (createCharacter, advanceGame, submitDecision; no state set by hand), at the deploy defaults.
 * The first season (in a fixed seed order) that seats the player on the jury with another juror is played on: (1) a few talks a day, then a plain typed refusal, restored from a save, and a
 * fresh allowance on the next day; (2) the next evictee's arrival is handed to the narrator once, as public facts; (3) the catch-up carries only public season lines. HEAVY LANE (real-path leg). Roles only.
 */
const SEEDS = Array.from({ length: 40 }, (_, i) => i + 1);

function juror(): { s: ReturnType<GameSessionRegistry["sandboxFor"]>["session"]; engine: ReturnType<GameSessionRegistry["sandboxFor"]>["engine"] } {
  for (const seed of SEEDS) {
    const sb = new GameSessionRegistry().sandboxFor(`jury745-${seed}`);
    const s = sb.session;
    s.createCharacter({ playerName: "P", seed });
    for (let i = 0; i < 9000; i++) {
      const v = s.advanceGame();
      if (v.held) endHeldNightSync(s);
      const st = s.getGameState();
      if (st.player?.status === "jury" && (st.juryHouse?.jurors.length ?? 0) >= 1 && !v.pending) return { s, engine: sb.engine };
      if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req));
      if (v.finished) break;
    }
  }
  throw new Error(`no seed in 1..${SEEDS.length} seated the player on the jury with another juror`);
}
const dayOf = (s: ReturnType<typeof juror>["s"]): number => { const l = s.snapshot().live!; return l.dayNumber ?? l.week; };

describe("ORW-745 - the juror-player's jury house, played", () => {
  it("allows a few talks a day, refuses the rest plainly (kept across a save), then a new day gives a fresh allowance", () => {
    const { s } = juror();
    const j = s.getGameState().juryHouse!.jurors[0]!.id;
    for (let i = 0; i < JURY_HOUSE_PACING.talksPerDay; i++) expect(s.askJuror(j)!.refused).toBeUndefined();
    s.restore(JSON.parse(JSON.stringify(s.snapshot())));
    expect(s.askJuror(j)).toMatchObject({ told: false, refused: "wrapped-up-for-the-day", reason: JURY_HOUSE_PACING.wrappedUpReason });
    const d0 = dayOf(s);
    let next = false;
    for (let i = 0; i < 4000 && !next; i++) {
      const v = s.advanceGame();
      if (v.pending) { if (v.pending.kind === "juror-vote") break; resolvePending(v.pending, (req) => void s.submitDecision(req)); }
      if (v.held) endHeldNightSync(s);
      next = dayOf(s) !== d0 && s.getGameState().player?.status === "jury";
      if (v.finished) break;
    }
    expect(next, "another day dawns with the player still on the jury").toBe(true);
    expect(s.askJuror(s.getGameState().juryHouse!.jurors[0]!.id)!.refused).toBeUndefined();
  }, 600_000);

  it("hands a new juror's arrival to the narrator once, as public facts, and the catch-up never carries a hidden scene", () => {
    const { s, engine } = juror();
    const start = new Set(s.getGameState().juryHouse!.jurors.map((x) => x.id));
    let arrived: { id: string; name: string } | undefined;
    const blocks: string[] = [];
    for (let i = 0; i < 4000 && !arrived; i++) {
      const v = s.advanceGame();
      if (v.pending) { if (v.pending.kind === "juror-vote") break; resolvePending(v.pending, (req) => void s.submitDecision(req)); }
      if (v.held) endHeldNightSync(s);
      arrived = s.getGameState().juryHouse?.jurors.find((x) => !start.has(x.id));
      const p = s.getMomentPrompt({}).systemPrompt;
      blocks.push(...[...p.matchAll(/- (?:JURY HOUSE NEWS|THE HOUSE SINCE YOU LEFT)[^\n]*/g)].map((m) => m[0]));
      if (v.finished) break;
    }
    expect(arrived, "an evictee joins the jury while the player is a juror").toBeDefined();
    const p1 = s.getMomentPrompt({}).systemPrompt;
    expect(p1).toContain(`${arrived!.name} has just joined the jury house`);
    // the week is this eviction's, and the ceremonies since the player left are carried (0129): nominations, the veto
    const week = s.snapshot().live!.voteRecord?.filter((r) => r.evictee === arrived!.id).at(-1)?.week;
    if (week !== undefined) expect(p1).toContain(`${arrived!.name} has just joined the jury house, voted out in week ${week}`);
    const digests = blocks.filter((b) => b.startsWith("- THE HOUSE SINCE YOU LEFT")).join("\n");
    expect(digests).toMatch(/ nominates /);
    expect(digests).toMatch(/ veto/);
    expect(digests, "knock-out rounds are not the news").not.toMatch(/ out; \d+ remain/);
    expect(blocks.join("\n"), "no raw id").not.toMatch(/(leaves|picks|evicts|nominates) player\b/);
    s.advanceGame();
    expect(s.getMomentPrompt({}).systemPrompt, "once, not on every later beat").not.toContain(`${arrived!.name} has just joined the jury house`);
    const hidden = engine.events.queryAll().filter((e) => e.hidden && !e.witnessSet.includes(PLAYER)).map((e) => String(e.content)).filter((c) => c.trim().length >= 12);
    for (const h of hidden) for (const b of blocks) expect(b, "no hidden scene in a jury-house line").not.toContain(h);
  }, 600_000);
});
