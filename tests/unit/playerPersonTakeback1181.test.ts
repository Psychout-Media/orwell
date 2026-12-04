import { describe, it, expect } from "vitest";
import { parsePlayerPersonIntent, matchHouseguestName } from "../../src/engine/playerMoveIntent";

/** ORW-1181 review gap: a person move the player takes back in the same message does not happen; plain walk-with phrasings with a trailing place or filler still name the person. Parser only, invented names. */
const roster = [{ name: "Dana Reed" }, { name: "Jake Cole" }, { name: "Mia Stone" }];
const person = (t: string) => parsePlayerPersonIntent(t, "living-room");

describe("a taken-back person move is no move", () => {
  it.each([
    "I walk with Dana. Actually never mind.",
    "I walk with Dana! Wait, no.",
    "go find Dana... no, forget it",
    "I follow Dana. Never mind.",
    "I follow Dana. Scratch that.",
    "go join Dana. Nvm",
    "I walk with Dana. No wait.",
    "I walk with Dana, actually never mind",
    "go find Dana and then forget it",
    "I walk with Dana. On second thought, no.",
  ])("%s", (t) => expect(person(t)).toBeNull());

  it("a take-back followed by a new person names the new one", () => {
    expect(person("I walk with Dana. Actually no, go find Jake.")).toBe("jake");
  });
  it.each([
    ["actually no, go find Jake", "jake"],
    ["never mind, go find Jake", "jake"],
    ["scratch that, I follow Jake", "jake"],
    ["I walk with Dana, actually no, go find Jake", "jake"],
    ["nvm go find Jake", "jake"],
    ["wait, go find Jake", "jake"],
    ["on second thought, walk with Jake", "jake"],
    ["find Dana, no wait, find Jake", "jake"],
    ["I walk with Dana, never mind, I follow Mia, scratch that, go find Jake", "jake"],
    ["go find Jake, actually no, go find Dana, never mind", null],
    ["I walk with Dana, actually no", null],
  ])("take-back then a real move in one clause: %s", (t, want) => expect(person(t as string)).toBe(want));
  it("a take-back before any move changes nothing, and a later move still counts", () => {
    expect(person("Wait. I walk with Dana.")).toBe("dana");
    expect(person("I walk with Dana. Jake is a liar.")).toBe("dana");
  });
});

describe("plain walk-with phrasings name the person", () => {
  it.each([
    ["I walk with Dana in the hallway", "dana"],
    ["I walk with Dana to the kitchen", "dana"],
    ["I am walking with Dana", "dana"],
    ["walking with Dana", "dana"],
    ["come join Dana in the kitchen", "dana"],
    ["go join Dana", "dana"],
    ["I walk with Dana lol", "dana"],
    ["I walk with Dana everyday", "dana"],
    ["go find Dana lol", "dana"],
    ["I follow Dana he whispered", "dana"],
  ])("%s", (t, want) => expect(person(t)).toBe(want));
});

describe("sentences that are not a request to move stay no-person", () => {
  it.each([
    "I can't walk with Dana",
    "I won't walk with Dana",
    "I would never walk with Dana",
    "maybe I walk with Dana",
    "if Dana is free I walk with Dana",
    "while I walk with Dana the lights dim",
    "as I walk with Dana I smile",
    "tell Jake to walk with Dana",
    "Jake should walk with Dana",
    "should I walk with Dana?",
    "did I walk with Dana?",
    "I walked with Dana yesterday",
    "I walk with a limp",
    "I walk with the flow",
    "I walk with them",
    "I walk with me",
    "go join the alliance",
    "I go join in",
    "I will follow the rules",
    "I follow the plan",
    "I don't join anyone",
    "I join the conversation about food",
    "I walk with confidence",
    "I walk with my head down",
    "I follow my gut",
    "we walk with caution",
    "I join in the laughter",
    "I think about walking with Dana",
    "I walk, with a smile",
    "I follow the sound of music",
  ])("%s", (t) => expect(matchHouseguestName(person(t) ?? "", roster)).toBeNull());
});

describe("ORW-1354: waiting and staying are not moves, and a later person is the move", () => {
  it.each([
    ["wait for her, then go find Jake", "jake"],
    ["wait here and go find Jake", "jake"],
    ["I stay put and go find Jake", "jake"],
    ["walk with Dana, wait up Jake", "dana"],
    ["actually never mind Dana, follow Jake", "jake"],
    ["I go find Dana, actually no I stay put, then go find Jake", "jake"],
  ])("%s", (t, want) => expect(person(t as string)).toBe(want));
  it.each([
    "wait for her",
    "I stay put",
    "if Dana is free, I stay and walk with Dana",
    "maybe wait and go find Jake",
    "I can't wait, go find Jake",
  ])("no move: %s", (t) => expect(person(t)).toBeNull());
});
