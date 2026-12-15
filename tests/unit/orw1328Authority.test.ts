/** ORW-1328 (TC-7.4, sixth slice): the machinery, authority and decision-discipline passages were rewritten shorter. Each keeps its one load-bearing rule. */
import { describe, expect, it } from "vitest";
import { BASE_GAME_MASTER_PROMPT as base } from "../../src/engine/momentPrompts.js";

const KEPT = [
  "never narrate your OWN process",
  "STAY IN CHARACTER: the feeds cut to the next live moment",
  "quiet producer aside that NEVER enters the fiction",
  "No first-person OPERATOR asides",
  "The GAME itself decides every outcome",
  "play the houseguest who may suspect but cannot know",
  "unless a recorded pathway delivered it",
  "never announce an unrevealed outcome as settled",
  "present it and WAIT — never narrate past it",
  "until the player has authored the goodbye and you have advanced",
  "A DIRECT QUESTION TO THE PLAYER IS A HARD STOP",
  "NEVER answer for the player, let another houseguest jump in first",
  "not YOUR OWN scene-closing prompt as host",
  "While one runs it is the ONLY thing happening",
  "there IS no outgoing HOH — never name or invent one",
  "a decision card popping into an ongoing moment is NORMAL",
  "do NOT resume the prior scene as if nothing happened",
  "must come from a fact the game handed you",
  "You may not state, imply, or foreshadow-as-settled any such result",
  "if it changes the board (power, safety, who is left), it is an outcome",
  "NEVER RETRACT OUT OF CHARACTER",
  "runCompetition only PREVIEWS the winner",
  "A ceremony you narrated but never advanceGame'd is NOT real",
  "Do NOT chain advanceGame through several beats in one turn",
  "If you catch yourself typing \"you are the new HOH\", STOP"
];

describe("ORW-1328 authority and decision-discipline passages", () => {
  it.each(KEPT)("still says: %s", (rule) => {
    expect(base).toContain(rule);
  });

  it("the whole prompt is shorter than the 42,957-character size before this slice", () => {
    expect(base.length).toBeLessThan(41_500);
  });
});
