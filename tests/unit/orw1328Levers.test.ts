/** ORW-1328 (TC-7.4, fifth slice): the lever glossary (YOUR LEVERS) was rewritten shorter. Each lever keeps its one load-bearing rule, word for word. */
import { describe, expect, it } from "vitest";
import { BASE_GAME_MASTER_PROMPT as base } from "../../src/engine/momentPrompts.js";

const KEPT = [
  "never mention a lever by name in the fiction",
  "any subset of fields; notes accumulate",
  "The recorded name is required.",
  "Check at the start of a turn and before narrating a beat.",
  "You announce ONLY that winner.",
  "the loop STOPS and hands you the player's pending decision",
  "Binding ones bind on the player's card confirm; you voice the outcome, never decide it.",
  "You voice the handshake, never the math.",
  "The game bond-gates who buys in",
  "Narrating 'you're in' without it leaves them outside.",
  "an unrecorded scene changes no one's mind and is forgotten",
  "never names off-screen events",
  "Speak them ONLY from this",
  "do NOT override it with a cheerful default",
  "never an assertion of how the PLAYER feels",
  "it is their hunch to ACT on, the player's to infer",
  "NEVER invent a rivalry when the hint is absent",
  "you never invent a confession",
  "NEVER say the player's information was wrong or state any reason why",
  "voice them brushing it off — NEVER state why",
  "you never invent or confirm one yourself",
  "The GAME rejects a secret the player did not learn.",
  "Voice the barter, never a number.",
  "never state the motive word or any read to the player",
  "presence is the game's ground truth, never invented",
  "never place a houseguest from memory or a guess",
  "never invent a room that isn't on that list",
  "move that fact into the player's knowledge along the pathway it travelled",
  "Nothing here reaches any houseguest.",
  "it is the record, never memory",
  "NEVER name who wins the next HOH or who goes up or who goes home",
  "It returns nothing while a season is live",
  "your words, never engine truth or hidden state",
  "never engine truth, never hidden state",
  "NEVER submitDecision a confirmed self-evict yourself",
  "never ask the player's permission to pull one",
  "The game never invents a contradiction absent from the data.",
  "The GAME decides whether they honor it",
  "Never reveal stats or scores"
];

describe("ORW-1328 lever glossary", () => {
  it.each(KEPT)("still says: %s", (rule) => {
    expect(base).toContain(rule);
  });

  it("the standing rules are shorter than the 42,957-character size before this slice", () => {
    expect(base.length).toBeLessThan(40_500);
  });
});
