import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { DECISION_SOURCES, UNREAD_PROVIDERS_ALLOWED, type MemoryProvider, type StrategicDecision } from "../../src/engine/memorySources";

/**
 * B7 / #2017 M0 - the DECISION x MEMORY-SOURCE gate. Scans the pure loop's source (`liveSeason.ts`) for the `ctx.<provider>` each strategic decision reads and holds it to
 * `DECISION_SOURCES`: (a) a decision reading a provider the table does not list FAILS (update the table, deliberately); (b) a listed provider that EXISTS in `SeasonCtx` but the decision no
 * longer reads FAILS; (c) any `SeasonCtx` memory-like provider (`*TiltFor` / `*PushFor` / `dealsOf` / the assurance + pitch providers) read by NO decision FAILS unless allow-listed with a reason
 * (the "write-only source" trap). Providers that do not exist on this branch yet are tolerated in the table (so feature PRs can land in either order). Roles only.
 */
const SRC = readFileSync("src/engine/liveSeason.ts", "utf8");
const ctxBody = (): string => {
  const a = SRC.indexOf("export interface SeasonCtx");
  const b = SRC.indexOf("\n}\n", a);
  return SRC.slice(a, b);
};
const interfaceMembers = (): Set<string> => new Set([...ctxBody().matchAll(/^\s{2}(\w+)\??:/gm)].map((m) => m[1]!));
const MEMORY_LIKE = /^(?:\w+TiltFor|\w+PushFor|dealsOf|assuranceVoteFor|assuranceProtects|pitchTiltFor|vetoMemoryFor|drivePushFor|moodVetoFor|moodApproachFor|dealNomPushFor|hcMemoryFor|hcStrategyFor|juryMemoryFor|endgameMemoryFor|feelingKeepFor|promiseVetoFor|promiseFinalTwoFor)$/;
const SCANNED = (Object.keys(DECISION_SOURCES) as StrategicDecision[]).filter((d): d is Exclude<StrategicDecision, "approaches"> => d !== "approaches");

function fnBody(startMarker: string, endMarker: string): string {
  const a = SRC.indexOf(startMarker);
  if (a < 0) throw new Error(`marker not found: ${startMarker}`);
  const b = SRC.indexOf(endMarker, a + startMarker.length);
  if (b < 0) throw new Error(`end marker not found: ${endMarker}`);
  return SRC.slice(a, b);
}
// `approaches` is not read in liveSeason (it is the adapter's player-facing approach ranking); it is held by approachMemory.test.ts, so the scan skips it.
const SLICES: Record<Exclude<StrategicDecision, "approaches">, () => string> = {
  evictionVote: () => fnBody("export function voteChoice(", "\n/** Count the eviction votes"),
  hohNominations: () => fnBody("const plan = nominationPlan(s.hoh!, s.active, ctx.rel, {", "const nominees = plan.nominees;"),
  replacementNominee: () => fnBody("function npcReplacementPick(", "/** ORW-281 4c: stage the veto ceremony")  /* ORW-281 4c: the NPC replacement read moved into this shared helper */,
  vetoSave: () => fnBody("function npcVetoSave(", "/** The NPC HOH's replacement read")  /* ORW-281 4c: the NPC veto-save read moved into this shared helper */,
  houseguestsChoice: () => fnBody("function rollVetoDraw(", "\nfunction resolveVetoDraw(")  /* ORW-281 4b: the draw + NPC Houseguest's-Choice reads live in the shared roll */,
  juryVote: () => fnBody("function jurorProfileFor(", "export function roundtableNudges(") + fnBody("function precomputeVotes(", "return votes;"), // ORW-1609: the juror's lean read moved into a shared helper
  final3Eviction: () => fnBody('case "final-eviction": {', "\n    }\n"),
  secretVetoReplacement: () => fnBody("function playSecretVeto(", "/**\n * Resolve the battle-back") + fnBody("function npcReplacementPick(", "/** ORW-281 4c: stage the veto ceremony") /* ORW-581: the played read is the shared replacement read; the legacy read stays for headless sims */,
};
const readsOf = (body: string): Set<string> => new Set([...body.matchAll(/ctx\.(\w+)/g)].map((m) => m[1]!).filter((n) => MEMORY_LIKE.test(n)));

describe("decision x memory-source matrix (the drift gate)", () => {
  const members = interfaceMembers();
  for (const d of SCANNED) {
    it(`${d}: reads exactly the providers the table lists (among those that exist on this branch)`, () => {
      const found = readsOf(SLICES[d]());
      const listed = new Set<string>(DECISION_SOURCES[d]);
      for (const f of found) expect(listed.has(f), `${d} reads ctx.${f}, which DECISION_SOURCES does not list - update src/engine/memorySources.ts deliberately`).toBe(true);
      for (const l of listed) if (members.has(l)) expect(found.has(l), `${d} no longer reads ctx.${l}, but DECISION_SOURCES lists it`).toBe(true);
    });
  }
  it("no memory-like SeasonCtx provider is read by NO decision (the write-only source trap), unless allow-listed with a reason", () => {
    const readByAny = new Set<string>();
    for (const d of SCANNED) for (const f of readsOf(SLICES[d]())) readByAny.add(f);
    for (const m of members) {
      if (!MEMORY_LIKE.test(m)) continue;
      const allowed = (UNREAD_PROVIDERS_ALLOWED as Record<string, string | undefined>)[m];
      expect(readByAny.has(m) || !!allowed, `SeasonCtx.${m} is read by no strategic decision - wire it or allow-list it with a reason in UNREAD_PROVIDERS_ALLOWED`).toBe(true);
    }
  });
  it("the table is the only declaration: every decision has at least the campaign or memory source or is a known gap", () => {
    for (const d of Object.keys(DECISION_SOURCES) as StrategicDecision[]) expect(DECISION_SOURCES[d].length).toBeGreaterThan(0);
  });
});

/**
 * AMEND 3b item 3 / S22 - the KNOWN-GAP decisions. These strategic decisions read NO memory-like `SeasonCtx` provider today (the 2026-11-05 matrix refresh; the jury vote LEFT this list when B26 gave it `juryMemoryFor`, now held in DECISION_SOURCES above: it reads edges + manner, the Final-3 eviction reads threat,
 * the secret-veto replacement reads threat + mood, the AUTO decision proxy reads none). The gate pins that: the day one of them starts reading a provider this FAILS, and the reader must move it into `DECISION_SOURCES`
 * (and decide deliberately whether it should) instead of a memory source creeping in unlisted. Tie-break needs no slice: it calls `voteChoice`, already held above.
 */
const GAP_SLICES: Record<string, () => string> = {
  autoDecision: () => fnBody("export function autoDecision(", "\n}\n"),
};
describe("known-gap decisions read no memory provider (AMEND 3b #3)", () => {
  for (const [name, slice] of Object.entries(GAP_SLICES)) {
    it(`${name}: reads no memory-like provider today`, () => {
      const found = [...readsOf(slice())];
      expect(found, `${name} now reads ${found.join(", ")} - add it to DECISION_SOURCES (src/engine/memorySources.ts) deliberately`).toEqual([]);
    });
  }
  it("the scan is not vacuous: the same reader finds the providers in a decision that does read them", () => {
    expect(readsOf(SLICES.evictionVote()).size).toBeGreaterThan(2);
  });
});

