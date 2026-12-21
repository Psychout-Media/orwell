/** ORW-1328 (TC-7.4, structural pass, first step): nine rare levers (batch two adds seven more: playerReceipts, joinAlliance, formAlliance, playerDossier, getGameState/gameStatus, seasonRecap, tradeSecret) are said in one line each in the glossary. Each line keeps its load-bearing rule word for word, and the tool it names is one the narrator is actually given (the front end sends the schema with the same rules). */
import { describe, expect, it } from "vitest";
import { BASE_GAME_MASTER_PROMPT as base } from "../../src/engine/momentPrompts.js";
import { PLAYER_TOOLS } from "../../src/surfaces/tools/registry.js";

const LEVERS: ReadonlyArray<readonly [string, readonly string[]]> = [
  ["accuseTie", ["you never invent or confirm one yourself", "On { landed: true } voice the pair's reaction", "no tell between a miss and a hit"]],
  ["exposeSecret", ["The GAME rejects a secret the player did not learn.", "{ bluff:true, subject }", "Voice the house reeling and the subject's fury, never a number.", "It never tells you whether a bluff was true."]],
  ["confide", ["you never invent a confession", "NEVER say which tier it was or whether it was true", "Narrated without confide, it is unrecorded."]],
  ["tradeSecret", ["tradeSecret({ factId, toNpcId })", "the recipient now KNOWS it", "Voice the barter, never a number.", "A STANDING deal uses makeDeal with { leverage } or { tradedSecret }"]],
  ["callInFavor", ["ask is a deal kind (default vote)", "The GAME decides whether they honor it", "on { honored: true } a real deal now binds them", "NEVER state why"]],
  ["playerDossier", ["never engine truth, never hidden state"]],
  ["seasonRetrospective", ["It returns nothing while a season is live."]],
  ["createCharacter", ["args may fill gaps or override", "The recorded name is required."]],
  ["playerReceipts", ["the Diary-Room screening room", "about to contradict themselves", "your words, never engine truth or hidden state", "The game never invents a contradiction absent from the data."]],
  ["joinAlliance", ["gameStatus.alliancePitches", "call joinAlliance({ allianceId })", "voice the offer in the houseguest's manner", "if the player accepts", "Narrating 'you're in' without it leaves them outside."]],
  ["formAlliance", ["the MOMENT the player and a group NAME an alliance", "The game bond-gates who buys in", "voice that, don't force them", "you only narrate isn't on the board"]],
  ["getGameState / gameStatus", ["where the game stands", "gameStatus: HOH, nominees, veto", "Check at the start of a turn and before narrating a beat."]],
  ["seasonRecap", ["for any recap or reunion beat", "it is the record, never memory"]],
  ["updateCasting", ["any subset of fields; notes accumulate", "a half-done interview resumes there"]],
];

const bullet = (lever: string): string => {
  const m = base.match(new RegExp(`^  • ${lever.replace("/", "\\/")} — [^\\n]*`, "m"));
  if (!m) throw new Error(`no glossary line for ${lever}`);
  return m[0];
};

const BATCH_TWO = ["playerReceipts", "joinAlliance", "formAlliance", "getGameState / gameStatus", "seasonRecap", "tradeSecret", "playerDossier"];

describe("ORW-1328 rare lever lines", () => {
  const advertised = new Set(PLAYER_TOOLS.map((t) => t.name));
  it.each(LEVERS)("%s: one line, rule kept, tool offered", (lever, rules) => {
    const line = bullet(lever);
    expect(line.length, `${lever} stays one short line`).toBeLessThan(420);
    for (const r of rules) expect(line, `${lever} keeps: ${r}`).toContain(r);
    for (const t of lever.split(" / ")) expect(advertised.has(t), `${t} is a tool the narrator can call`).toBe(true);
  });

  it("each batch-two line stays under 330 characters", () => {
    for (const l of BATCH_TWO) expect(bullet(l).length, l).toBeLessThan(330);
  });

  it("the nine lines together are under 2,650 characters (they were 3,566)", () => {
    expect(["accuseTie", "exposeSecret", "confide", "tradeSecret", "callInFavor", "playerDossier", "seasonRetrospective", "createCharacter", "updateCasting"].reduce((n, l) => n + bullet(l).length, 0)).toBeLessThan(2_650);
  });

  it("the seven batch-two lines together are under 1,750 characters (they were 2,000)", () => {
    expect(BATCH_TWO.reduce((n, l) => n + bullet(l).length, 0)).toBeLessThan(1_750);
  });

  it("npcVoice: the bullet and its three sub-lines keep every conduct rule, and name no field the result lacks", () => {
    const i = base.indexOf("  • npcVoice — ");
    const end = base.indexOf("you only voice it.", i);
    expect(i, "npcVoice bullet found").toBeGreaterThanOrEqual(0);
    expect(end, "npcVoice rivalry line found").toBeGreaterThan(i);
    const block = base.slice(i, end + 18);
    for (const r of ["Speak them ONLY from this", "shade, spin or fib", "a game claim (a target, a vote, a final two) only as the game hands it",
      "do NOT override it with a cheerful default", "do NOT state it or its cause aloud", "(not a recent one of theirs or anyone's)", "never an assertion of how the PLAYER feels",
      "it is their hunch to ACT on, the player's to infer", "A `mayConfide` hint", "when pressed, confide",
      "NEVER state that they are a nemesis", "NEVER invent a rivalry when the hint is absent"]) expect(block, `npcVoice keeps: ${r}`).toContain(r);
    expect(block, "dayOnePerception is not a field the result carries").not.toContain("dayOnePerception");
    expect(block.length).toBeLessThan(2_300);
  });
});
