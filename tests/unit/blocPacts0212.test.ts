import { describe, it, expect } from "vitest";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { PactLedger, pactProposer, pactTarget, pactAcceptChance, pactStakes, pactPull, pactSelfPreservation, pactKeepChance, pactVerdict, defectsFromPact, pactBindsVote, pactAtCount, lapsePactsAtRoll, type BlocPact } from "../../src/engine/blocPacts";
import { voteChoice, type SeasonCtx } from "../../src/engine/liveSeason";
import { RelationshipModel } from "../../src/engine/relationships";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER, type EntityId } from "../../src/domain/ids";

/** 0212 / ORW-1340 - the bloc vote pact: the pure rules, the vote seam, the recorder boundary and the wall. Roles only. */
const row = (over: Partial<BlocPact> = {}): BlocPact => ({ id: "pact:1", week: 3, proposer: "npc:1", members: ["npc:1", "npc:2", "npc:3"], declined: [], target: "npc:8", other: "npc:9", source: "npc", status: "open", verdicts: { "npc:1": "kept", "npc:2": "kept", "npc:3": "broken" }, ...over });

describe("0212 the pure rules", () => {
  it("the proposer is the leader with a ballot, else the most bonded member (id breaks a tie)", () => {
    const bond = (a: string, b: string): number => (a === "npc:2" || b === "npc:2" ? 0.9 : 0.4);
    expect(pactProposer(["npc:1", "npc:2", "npc:3"], bond, "npc:3")).toBe("npc:3");
    expect(pactProposer(["npc:1", "npc:2", "npc:3"], bond, "npc:7")).toBe("npc:2");
    expect(pactProposer(["npc:1", "npc:3"], () => 0.5)).toBe("npc:1");
    expect(pactProposer([], bond)).toBeUndefined();
  });
  it("the target is the members' own majority pick; a member on the block is shielded; both on the block is no pact", () => {
    const fn = ["npc:8", "npc:9"] as const;
    const picks: Record<string, string> = { "npc:1": "npc:9", "npc:2": "npc:9", "npc:3": "npc:8" };
    expect(pactTarget(fn, ["npc:1", "npc:2", "npc:3"], ["npc:1", "npc:2", "npc:3"], "npc:3", (m) => picks[m])).toBe("npc:9");
    expect(pactTarget(fn, ["npc:1", "npc:3"], ["npc:1", "npc:3"], "npc:3", (m) => picks[m])).toBe("npc:8"); // a tie: the proposer's own pick
    expect(pactTarget(fn, ["npc:1", "npc:8"], ["npc:1"], "npc:1", (m) => picks[m])).toBe("npc:9");
    expect(pactTarget(fn, ["npc:8", "npc:9", "npc:1"], ["npc:1"], "npc:1", (m) => picks[m])).toBeUndefined();
  });
  it("acceptance, the keep pull and the stakes are monotone and bounded", () => {
    const base = { bondToProposer: 0.5, loyalty: 0.5, lean: 0.5 };
    for (const k of ["bondToProposer", "loyalty", "lean"] as const) expect(pactAcceptChance({ ...base, [k]: 1 })).toBeGreaterThan(pactAcceptChance({ ...base, [k]: 0 }));
    expect(pactAcceptChance({ bondToProposer: 9, loyalty: 9, lean: 9 })).toBeLessThan(1);
    const p = { loyalty: 0.5, honesty: 0.5, bondToMembers: 0.5, lean: 0.5, stakes: 0 };
    for (const k of ["loyalty", "honesty", "bondToMembers", "lean"] as const) expect(pactPull({ ...p, [k]: 1 })).toBeGreaterThan(pactPull({ ...p, [k]: 0 }));
    expect(pactStakes(5, 5)).toBeGreaterThan(pactStakes(2, 5));
    expect(pactStakes(2, 0)).toBe(0);
    expect(pactKeepChance(0.9)).toBeGreaterThan(pactKeepChance(0.2));
  });

  it("self-preservation: only a watched member, only against the HOH's wish, and less for the loyal (never a bonus)", () => {
    const watched = { hohOnMember: 0.9, hohLean: 0.2, loyalty: 0.2 };
    expect(pactSelfPreservation(watched)).toBeLessThan(0);
    expect(pactSelfPreservation({ ...watched, hohLean: 0.8 })).toBeCloseTo(0);
    expect(pactSelfPreservation({ ...watched, hohOnMember: 0 })).toBeCloseTo(0);
    expect(pactSelfPreservation({ ...watched, loyalty: 0.9 })).toBeGreaterThan(pactSelfPreservation(watched));
  });
  it("a defector breaks whatever the roll; otherwise the member's own roll under the keep chance decides", () => {
    expect(defectsFromPact(0.8, 0.5)).toBe(true);
    expect(defectsFromPact(0.55, 0.5)).toBe(false);
    expect(pactVerdict({ pull: 1, roll: 0, defects: true })).toBe("broken");
    expect(pactVerdict({ pull: 1, roll: 0.01, defects: false })).toBe("kept");
    expect(pactVerdict({ pull: 0, roll: 0.99, defects: false })).toBe("broken");
  });
  it("legality is a veto: never the player, the HOH or a nominee; only a kept verdict on this week's open pact with its target on the block", () => {
    const fn = ["npc:8", "npc:9"] as const;
    const legal = { player: PLAYER, hoh: "npc:5", week: 3 };
    expect(pactBindsVote([row()], "npc:1", fn, legal)).toBe("npc:8");
    expect(pactBindsVote([row()], "npc:3", fn, legal)).toBeUndefined(); // broken
    expect(pactBindsVote([row({ members: ["npc:5", "npc:1"], verdicts: { "npc:5": "kept", "npc:1": "kept" } })], "npc:5", fn, legal)).toBeUndefined(); // the HOH
    expect(pactBindsVote([row({ members: [PLAYER, "npc:1"], verdicts: { "npc:1": "kept" } })], PLAYER, fn, legal)).toBeUndefined(); // the player
    expect(pactBindsVote([row({ members: ["npc:8", "npc:1"], verdicts: { "npc:8": "kept" } })], "npc:8", fn, legal)).toBeUndefined(); // a nominee
    expect(pactBindsVote([row({ week: 2 })], "npc:1", fn, legal)).toBeUndefined(); // last week's
    expect(pactBindsVote([row({ status: "resolved" })], "npc:1", fn, legal)).toBeUndefined();
    expect(pactBindsVote([row({ target: "npc:4" })], "npc:1", fn, legal)).toBeUndefined(); // the target left the block
  });
  it("the count: a break is visible only when the target got fewer votes than the pact held or survived; no break never folds", () => {
    const voteOf = new Map<EntityId, EntityId>([["npc:1", "npc:8"], ["npc:2", "npc:8"], ["npc:3", "npc:9"]]);
    expect(pactAtCount(row(), voteOf, { "npc:8": 2, "npc:9": 1 })).toMatchObject({ visibleBreak: true, pool: ["npc:1", "npc:2", "npc:3"], outcome: { "npc:3": "broken", "npc:1": "kept" } });
    expect(pactAtCount(row(), voteOf, { "npc:8": 6, "npc:9": 1 }).visibleBreak).toBe(false); // the rest of the house hid it
    const allKept = new Map<EntityId, EntityId>([["npc:1", "npc:8"], ["npc:2", "npc:8"], ["npc:3", "npc:8"]]);
    expect(pactAtCount(row(), allKept, { "npc:8": 3, "npc:9": 7 }).visibleBreak).toBe(false); // the target survived but nobody broke it
  });
  it("the ledger round-trips, resolves once, and lapses at the roll (never deleted)", () => {
    const l = new PactLedger();
    const p = l.add({ week: 3, proposer: "npc:2", members: ["npc:2", "npc:1"], declined: [], target: "npc:8", other: "npc:9", source: "npc", verdicts: { "npc:1": "kept", "npc:2": "kept" } });
    expect(p.members).toEqual(["npc:1", "npc:2"]);
    l.markFormed(3);
    const j = PactLedger.fromJSON(JSON.parse(JSON.stringify(l.toJSON())));
    expect(j.formedIn(3)).toBe(true);
    expect(j.openFor("npc:1", 3)).toHaveLength(1);
    expect(j.resolve(p.id, { "npc:1": "kept" })).toBe(true);
    expect(j.resolve(p.id, { "npc:1": "broken" })).toBe(false);
    const s = { week: 4, blocPacts: new PactLedger().toJSON() };
    const l2 = new PactLedger(); l2.add({ week: 3, proposer: "npc:1", members: ["npc:1", "npc:2"], declined: [], target: "npc:8", other: "npc:9", source: "npc", verdicts: {} }); s.blocPacts = l2.toJSON();
    lapsePactsAtRoll(s);
    expect(s.blocPacts.items.map((x) => x.status)).toEqual(["lapsed"]);
    const none: { week: number; blocPacts?: undefined } = { week: 4 };
    lapsePactsAtRoll(none);
    expect(none.blocPacts).toBeUndefined();
  });
});

describe("0212 the vote seam (red-first: no hook decided a vote before)", () => {
  const ctxOf = (extra: Partial<SeasonCtx> = {}, k = 0): SeasonCtx => {
    const c = { rel: new RelationshipModel((k % 10) / 10), player: PLAYER, ...extra } as unknown as SeasonCtx;
    c.rel.edge("npc:1", "npc:2").threat = (k % 7) / 7; c.rel.edge("npc:1", "npc:3").threat = ((k * 3) % 7) / 7;
    return c;
  };
  it("a bound voter votes the pact's target whatever the rest of the read says; no hook or a non-nominee changes nothing", () => {
    for (let k = 0; k < 40; k++) {
      const fn: [EntityId, EntityId] = k % 2 ? ["npc:2", "npc:3"] : ["npc:3", "npc:2"];
      expect(voteChoice("npc:1", fn, ctxOf({ blocPactBindsVoteFor: () => "npc:2" }, k))).toBe("npc:2");
      expect(voteChoice("npc:1", fn, ctxOf({ blocPactBindsVoteFor: () => "npc:3" }, k))).toBe("npc:3");
      const free = voteChoice("npc:1", fn, ctxOf({}, k));
      expect(voteChoice("npc:1", fn, ctxOf({ blocPactBindsVoteFor: () => undefined }, k))).toBe(free);
      expect(voteChoice("npc:1", fn, ctxOf({ blocPactBindsVoteFor: () => "npc:9" }, k))).toBe(free);
    }
  });
  it("the why record names the pact rule", () => {
    const whys: Array<{ rule?: string }> = [];
    voteChoice("npc:1", ["npc:2", "npc:3"], ctxOf({ blocPactBindsVoteFor: () => "npc:3" }), [], undefined, (w) => whys.push(w));
    expect(whys[0]?.rule).toBe("bloc-pact");
  });
});

describe("0212 the recorder boundary", () => {
  it("a malformed pact is refused at the MCP shape guard; the flag off records nothing", async () => {
    const sb = new GameSessionRegistry().sandboxFor(`pact-shape-${Math.random()}`);
    sb.session.createCharacter({ playerName: "The Player", archetype: "floater", seed: 7 });
    sb.session.advanceGame(); sb.session.advanceGame();
    const npc = sb.session.livingIds().find((id) => id !== PLAYER)!;
    await expect(sb.mcp.player.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, npc], content: "c", pact: { target: 7 } })).rejects.toThrow(/pact/);
    await expect(sb.mcp.player.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, npc], content: "c", pact: "npc:3" })).rejects.toThrow(/pact/);
    await sb.mcp.player.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, npc], content: "let's all vote them out", pact: { target: npc } });
    expect((sb.session.snapshot().live as { blocPacts?: unknown }).blocPacts).toBeUndefined();
    expect((sb.session as unknown as { recordBlocPact(r: unknown): { reason?: string } }).recordBlocPact({ proposer: PLAYER, present: [PLAYER, npc], target: npc }).reason).toBe("off");
  });
});

describe("0212 wall sentinel", () => {
  it("no port, surface or MCP adapter names the pact's pull, verdicts or ledger; the narrator view carries only names", () => {
    const walk = (d: string): string[] => readdirSync(d).flatMap((f) => { const p = join(d, f); return statSync(p).isDirectory() ? walk(p) : p.endsWith(".ts") ? [p] : []; });
    for (const f of [...walk("src/ports"), ...walk("src/surfaces"), ...walk("src/adapters/mcp")]) {
      const s = readFileSync(f, "utf8");
      expect(s, f).not.toMatch(/pactPull|pactKeepChance|pactVerdict|PactLedger|blocPactBindFor|verdicts\b/);
    }
    const port = readFileSync("src/ports/GameSession.ts", "utf8");
    expect(port).toMatch(/blocPacts\?: Array<\{ target: NamedRef; with: NamedRef\[\] \}>/);
  });
});
