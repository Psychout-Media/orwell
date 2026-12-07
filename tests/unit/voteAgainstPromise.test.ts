import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER } from "../../src/domain/ids";
import { judgePromise, type PromiseBoardFact, type PromiseTerm } from "../../src/engine/promiseTerms";
import { claimsOf, type BeliefStore } from "../../src/engine/beliefStore";
import type { OpenLedger } from "../../src/engine/openLedger";
import type { DisposePromiseResult } from "../../src/ports/GameSession";

/**
 * ORW-1532: the player's pledge to vote a named houseguest OUT is a typed promise the engine records and judges at the ballot. Real engine, no model. Roles only:
 * the ally (who it was said to), the target (to be voted out), the other nominee.
 */
type Mem = { kind: string; severity: number };
type G = {
  movePlayer(room: string): { present: Array<{ id: string }> } | undefined;
  noteMessage(m: unknown): void; setAdvanceGateEnabled(on: boolean): void; setPromiseTermsEnabled(on: boolean): void;
  setNpcBeliefsEnabled(on: boolean): void; setMemoryPromisesEnabled(on: boolean): void; setLiesCaughtEnabled(on: boolean): void;
  recordPromiseTerm(r: unknown): { accepted: boolean; reason?: string; entryId?: string };
  assuranceVotedOut(v: string, n: string, among?: readonly string[]): void;
  assuranceKeptAtVote(v: string, spared: string, among?: readonly string[]): void;
  house: { npcs: Array<{ id: string }> };
  snapshot(): { live: { assurances?: { items: unknown[] }; beliefs?: BeliefStore; npcMemory?: Record<string, Record<string, Mem[]>> }; openLedger?: OpenLedger };
};
function started() {
  const sb = new GameSessionRegistry().sandboxFor(`va-${Math.random()}`);
  sb.session.createCharacter({ playerName: "The Player", archetype: "floater", seed: 7 });
  sb.session.advanceGame(); sb.session.advanceGame();
  const g = sb.session as unknown as G;
  (sb.session as unknown as { live: { playedGame?: boolean } }).live.playedGame = true;
  g.setAdvanceGateEnabled(false);
  sb.session.setAssurancesEnabled(true);
  g.setNpcBeliefsEnabled(true); g.setMemoryPromisesEnabled(true); g.setLiesCaughtEnabled(true);
  g.setPromiseTermsEnabled(true);
  g.noteMessage({ messageId: "m1" });
  const present = g.movePlayer("living-room")!.present.map((p) => p.id).filter((i) => i !== PLAYER);
  if (present.length < 4) throw new Error("need four houseguests present");
  const [ally, target, other, away] = present as [string, string, string, string]; // `away`: a fourth houseguest, a plain voter unless a test says otherwise
  return { sb, g, session: sb.session, present, ally, target, other, away };
}
const entries = (g: G) => (g.snapshot().openLedger?.entries ?? []).filter((e) => e.term);
const sev = (g: G, holder: string, about: string, kind: string): number => (g.snapshot().live.npcMemory?.[holder]?.[about] ?? []).filter((m) => m.kind === kind).reduce((n, m) => n + m.severity, 0);
const lied = (g: G, holder: string) => claimsOf(g.snapshot().live.beliefs ?? {}, holder).filter((c) => c.kind === "lied-to-me");
const pledge = (s: ReturnType<typeof started>["session"], to: string[], subject?: string, text?: string) =>
  s.disposePromise({ what: "evict-vote", to, ...(subject ? { subject } : {}), ...(text ? { text } : {}) } as never) as DisposePromiseResult;

describe("judgePromise: evict-vote", () => {
  const term: PromiseTerm = { by: "p", to: "a", what: "evict-vote", subject: "t", week: 2 };
  const vote = (f: { votedOut?: string; spared?: string }): PromiseBoardFact => ({ kind: "eviction-vote", week: 2, by: "p", sealed: false, ...f });
  it("kept when the pledger votes the target out, broken when they spare them, nothing when the target was not on the ballot", () => {
    expect(judgePromise(term, vote({ votedOut: "t" }))).toBe("kept");
    expect(judgePromise(term, vote({ spared: "t" }))).toBe("broken");
    expect(judgePromise(term, vote({ votedOut: "x" }))).toBeUndefined();
    expect(judgePromise(term, vote({ spared: "x" }))).toBeUndefined();
    expect(judgePromise(term, { ...vote({ votedOut: "t" }), by: "q" } as PromiseBoardFact)).toBeUndefined();
    expect(judgePromise(term, { ...vote({ votedOut: "t" }), week: 3 } as PromiseBoardFact)).toBeUndefined();
  });
});

describe("disposePromise: a pledge to vote a houseguest out", () => {
  it("is recorded as a typed term to the one it was said to, with no casual keep-assurance written", () => {
    const { session, g, ally, target } = started();
    expect(pledge(session, [ally], target).outcome).toBe("recorded");
    expect(entries(g).map((e) => e.term)).toMatchObject([{ what: "evict-vote", by: PLAYER, to: ally, subject: target }]);
    expect(g.snapshot().live.assurances?.items ?? []).toHaveLength(0);
  });
  it("needs a named houseguest to vote out: it never guesses one from who was spoken to", () => {
    const { session, g, ally } = started();
    expect(pledge(session, [ally])).toMatchObject({ outcome: "refused", reason: "malformed" });
    expect(pledge(session, [ally], PLAYER)).toMatchObject({ outcome: "refused", reason: "malformed" });
    expect(entries(g)).toHaveLength(0);
  });
  it("the target named beside an ally gets no promise of their own", () => {
    const { session, g, ally, target } = started();
    expect(pledge(session, [ally, target], target).to).toEqual([ally]);
    expect(entries(g)).toHaveLength(1);
  });
  it("said about someone who is not here, to nobody by name: the ones in earshot heard it", () => {
    const { session, g, away } = started();
    const s = session as unknown as { whereabouts(): { present: Array<{ id: string }> } };
    const real = s.whereabouts.bind(session);
    s.whereabouts = () => { const w = real(); return { ...w, present: w.present.filter((p) => p.id !== away) }; };
    const heard = s.whereabouts().present.map((p) => p.id).filter((i) => i !== PLAYER);
    const r = pledge(session, [away], away);
    expect(r.outcome).toBe("recorded");
    expect([...r.to].sort()).toEqual([...heard].sort());
    expect(entries(g)).toHaveLength(heard.length);
    expect(entries(g).every((e) => e.term!.subject === away)).toBe(true);
  });
  it("said again the same week, in the same or other words, it stays ONE promise", () => {
    const { session, g, ally, target } = started();
    pledge(session, [ally], target);
    expect(pledge(session, [ally], target)).toMatchObject({ outcome: "refused", reason: "duplicate" });
    expect(pledge(session, [ally], target, "other words")).toMatchObject({ outcome: "refused", reason: "duplicate" });
    expect(entries(g)).toHaveLength(1);
  });
  it("a vow always names who is to go, never the speaker", () => {
    const { g, ally } = started();
    expect(g.recordPromiseTerm({ by: ally, to: PLAYER, what: "evict-vote" })).toMatchObject({ accepted: false });
    expect(g.recordPromiseTerm({ by: ally, to: PLAYER, what: "evict-vote", subject: ally })).toMatchObject({ accepted: false });
    expect(entries(g)).toHaveLength(0);
  });
});

describe("ORW-1534: a houseguest's own vow to vote someone out", () => {
  type B = G & { assuranceBindFor(v: string, fn: [string, string]): string | undefined; gameSeed: number };
  const vowed = (seed: number) => {
    const x = started();
    const g = x.g as unknown as B;
    g.gameSeed = seed;
    expect(g.recordPromiseTerm({ by: x.ally, to: PLAYER, what: "evict-vote", subject: x.target })).toMatchObject({ accepted: true });
    return { ...x, g };
  };
  it("is on the record, and across many games their ballot sometimes honours it and sometimes breaks it", () => {
    const seen = new Set<string>();
    for (let seed = 1; seed <= 60 && seen.size < 2; seed++) {
      const x = vowed(seed);
      const first = x.g.assuranceBindFor(x.ally, [x.target, x.other]);
      expect(x.g.assuranceBindFor(x.ally, [x.target, x.other])).toBe(first); // one verdict, however often it is read
      expect([x.other, undefined]).toContain(first); // kept spares the other nominee; broken binds nothing
      seen.add(first === undefined ? "broken" : "kept");
    }
    expect([...seen].sort()).toEqual(["broken", "kept"]);
  });
  it("binds nothing when the one vowed against is not on the ballot, nor on anyone else's ballot", () => {
    for (let seed = 1; seed <= 20; seed++) {
      const x = vowed(seed);
      expect(x.g.assuranceBindFor(x.ally, [x.other, x.away])).toBeUndefined();
      expect(x.g.assuranceBindFor(x.away, [x.target, x.other])).toBeUndefined();
    }
  });
  it("is folded at the sealed ballot with every voter's share, naming nobody", () => {
    const x = vowed(7);
    const voters = [x.ally, x.away];
    x.g.assuranceVotedOut(x.ally, x.other, voters);
    x.g.assuranceKeptAtVote(x.ally, x.target, voters);
    expect(entries(x.g)[0]!.status).toBe("open");
    expect(lied(x.g, PLAYER)).toEqual([]);
  });
});

describe("the ballot judges it, and the secret ballot still names nobody", () => {
  for (const [name, voted, spared, kind] of [["kept", "target", "other", "deal-kept"], ["broken", "other", "target", "deal-broken"]] as const) {
    it(`sealed, ${name}: pool-split over every voter, no claim, the visible entry stays open`, () => {
      const x = started();
      pledge(x.session, [x.ally], x.target);
      const voters = [PLAYER, x.ally, x.away];
      x.g.assuranceVotedOut(PLAYER, x[voted], voters);
      x.g.assuranceKeptAtVote(PLAYER, x[spared], voters);
      expect(entries(x.g)[0]!.status).toBe("open");
      expect(lied(x.g, x.ally)).toEqual([]);
      const shares = [PLAYER, x.away].map((v) => sev(x.g, x.ally, v, kind));
      expect(shares[0]!).toBeGreaterThan(0);
      expect(shares[1]!).toBeCloseTo(shares[0]!, 12);
    });
  }
  it("in the open (the player's tie-break) it closes broken and the ally knows", () => {
    const { session, g, ally, target, other } = started();
    pledge(session, [ally], target);
    g.assuranceVotedOut(PLAYER, other);
    g.assuranceKeptAtVote(PLAYER, target);
    expect(entries(g)[0]!.status).toBe("broken");
    expect(lied(g, ally).filter((c) => c.subject === PLAYER)).toHaveLength(1);
  });
  it("told to the target themselves: judged on the record, but no favour and no grudge is folded either way", () => {
    for (const keep of [true, false]) {
      const { session, g, target, other } = started();
      expect(pledge(session, [target], target).outcome).toBe("recorded");
      g.assuranceVotedOut(PLAYER, keep ? target : other);
      g.assuranceKeptAtVote(PLAYER, keep ? other : target);
      expect(entries(g)[0]!.status).toBe(keep ? "kept" : "broken");
      expect(sev(g, target, PLAYER, "deal-kept") + sev(g, target, PLAYER, "deal-broken") + lied(g, target).length).toBe(0);
    }
  });
  it("the target who overheard is not folded as a witness", () => {
    const { session, g, ally, target, other } = started();
    pledge(session, [ally], target);
    g.assuranceVotedOut(PLAYER, target);
    g.assuranceKeptAtVote(PLAYER, other);
    expect(sev(g, target, PLAYER, "deal-kept")).toBe(0);
  });
});

describe("the player's own ballot, played through the engine", () => {
  it("the eviction vote the player casts judges the pledge", () => {
    const { session, g, ally, target, other } = started();
    pledge(session, [ally], target);
    const hoh = g.house.npcs.map((n) => n.id).find((i) => ![ally, target, other].includes(i))!;
    const live = (session as unknown as { live: Record<string, unknown> & { pending?: { kind?: string } } }).live;
    // the board at the player's own ballot, then the real submit: the same ctx hooks a played eviction night fires
    Object.assign(live, { beat: "eviction", hoh, nominees: [target, other], finalNominees: [target, other], ceremony: undefined, competition: undefined, pending: { kind: "eviction-vote", by: PLAYER, nominees: [target, other] } });
    session.submitDecision({ kind: "eviction-vote", vote: target } as never);
    expect(live.pending?.kind).not.toBe("eviction-vote");
    expect(sev(g, ally, PLAYER, "deal-kept")).toBeGreaterThan(0);
    expect(sev(g, ally, PLAYER, "deal-broken")).toBe(0);
  });
});

describe("the boundary", () => {
  it("dispatches evict-vote through McpServer.callTool", async () => {
    const { sb, ally, target, g } = started();
    const r = (await sb.mcp.player.callTool("disposePromise", { what: "evict-vote", to: [ally], subject: target })) as DisposePromiseResult;
    expect(r.outcome).toBe("recorded");
    expect(entries(g)).toHaveLength(1);
  });
});
