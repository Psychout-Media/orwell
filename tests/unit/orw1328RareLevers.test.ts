/** ORW-1328 (TC-7.4, structural pass, first step): nine rare levers are said in one line each in the glossary. Each line keeps its load-bearing rule word for word, and the tool it names is one the narrator is actually given (the front end sends the schema with the same rules). */
import { describe, expect, it } from "vitest";
import { BASE_GAME_MASTER_PROMPT as base } from "../../src/engine/momentPrompts.js";
import { PLAYER_TOOLS } from "../../src/surfaces/tools/registry.js";

const LEVERS: ReadonlyArray<readonly [string, readonly string[]]> = [
  ["accuseTie", ["you never invent or confirm one yourself", "On { landed: true } voice the pair's reaction", "no tell between a miss and a hit"]],
  ["exposeSecret", ["The GAME rejects a secret the player did not learn.", "{ bluff:true, subject }", "Voice the house reeling and the subject's fury, never a number.", "It never tells you whether a bluff was true."]],
  ["confide", ["you never invent a confession", "NEVER say which tier it was or whether it was true", "Narrated without confide, it is unrecorded."]],
  ["tradeSecret", ["Voice the barter, never a number.", "A STANDING deal uses makeDeal"]],
  ["callInFavor", ["ask is a deal kind (default vote)", "The GAME decides whether they honor it", "on { honored: true } a real deal now binds them", "NEVER state why"]],
  ["playerDossier", ["never engine truth, never hidden state"]],
  ["seasonRetrospective", ["It returns nothing while a season is live."]],
  ["createCharacter", ["args may fill gaps or override", "The recorded name is required."]],
  ["updateCasting", ["any subset of fields; notes accumulate", "a half-done interview resumes there"]],
];

const bullet = (lever: string): string => {
  const m = base.match(new RegExp(`^  • ${lever} — [^\\n]*`, "m"));
  if (!m) throw new Error(`no glossary line for ${lever}`);
  return m[0];
};

describe("ORW-1328 rare lever lines", () => {
  const advertised = new Set(PLAYER_TOOLS.map((t) => t.name));
  it.each(LEVERS)("%s: one line, rule kept, tool offered", (lever, rules) => {
    const line = bullet(lever);
    expect(line.length, `${lever} stays one short line`).toBeLessThan(420);
    for (const r of rules) expect(line, `${lever} keeps: ${r}`).toContain(r);
    expect(advertised.has(lever), `${lever} is a tool the narrator can call`).toBe(true);
  });

  it("the nine lines together are under 2,500 characters (they were 3,566)", () => {
    expect(LEVERS.reduce((n, [l]) => n + bullet(l).length, 0)).toBeLessThan(2_500);
  });
});
