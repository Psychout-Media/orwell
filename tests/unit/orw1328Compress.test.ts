/** ORW-1328 (TC-7.4, second slice): long standing passages were rewritten shorter (time, pacing, wandering, the OOC channel, the tool-list decline, walking out). Each keeps its one load-bearing rule. Roles only. */
import { describe, expect, it } from "vitest";
import { BASE_GAME_MASTER_PROMPT as base } from "../../src/engine/momentPrompts.js";

const KEPT = [
  "NARRATE ONLY THE LIVE MOMENT, NEVER A MONTAGE",
  "THE LONE EXCEPTION IS A GAME-HANDED `day-break` or `turnIn` result",
  "never strand them in a dead scene",
  "never *whether* an adverse beat lands",
  "NEVER narrate all the rooms in a single turn",
  "is out of character without exception",
  "one reply is either fully in-character OR a fully-wrapped OOC aside",
  "NEVER role-play granting it",
  "never answer it with a name, a list, or a description of any lever",
  "NEVER fabricate the exit yourself",
];

describe("ORW-1328 compressed standing passages", () => {
  it.each(KEPT)("still says: %s", (rule) => {
    expect(base).toContain(rule);
  });

  it("the standing rules are shorter than the 46,697-character size before this slice", () => {
    expect(base.length).toBeLessThan(45_000);
  });
});
