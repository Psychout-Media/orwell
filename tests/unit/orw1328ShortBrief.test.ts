import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { BASE_GAME_MASTER_PROMPT, READING_OWNED_LEVERS, buildSystemPrompt, type GatedLeverFlags } from "../../src/engine/momentPrompts";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";

/** ORW-1328 (TC-7.4, first slice): with the reading call deciding the player's acts, the storyteller holds none of those tools, so its standing instructions no longer tell it to call them. Roles only. */
const game = new GameSessionAdapter();
game.createCharacter({ playerName: "The Player", seed: 7 });
const view = game.getGameState();
const END = "• renderScene — narrate the current moment from the visible projection.";
const BLOCK_END = "a wrong guess carries no tell and no reason.";
/** The standing rules only: everything before the moment fragment and the game context. */
const standing = (levers: GatedLeverFlags): string => {
  const full = buildSystemPrompt("social", view, undefined, undefined, undefined, undefined, levers);
  const last = full.indexOf(BLOCK_END);
  return full.slice(0, last >= 0 ? last + BLOCK_END.length : full.indexOf(END) + END.length);
};
const flat = (s: string) => s.replace(/\s+/g, " ");

describe("the standing instructions of a storyteller that holds no reading-owned tool", () => {
  const short = standing({ worldFirst: true, proseToolless: true });
  const long = standing({ worldFirst: true });

  it("names no lever the request does not hold (the one exception: the list of words never shown to the player)", () => {
    const body = short.replace(`"advance"/"advanceGame"`, "");
    for (const lever of READING_OWNED_LEVERS) expect(body, lever).not.toMatch(new RegExp(`\\b${lever}\\b`));
  });

  it("leaves no call-this-lever phrase behind (a base edit that stops a passage matching fails here)", () => {
    for (const gone of [/CALLED for/, /MUST\s+call/, /you have advanced/, /advance the game/, /press(es)?, confide/, /The GAME owns whether the pressure lands/]) expect(flat(short)).not.toMatch(gone);
  });

  it("is shorter by at least 4,500 characters, and under 87% of the base rules", () => {
    // 6,000 before the lever glossary and passages were rewritten shorter (ORW-1328 slices 5 and 6): the base has less left to strip now.
    expect(long.length - short.length).toBeGreaterThan(4_500);
    expect(short.length).toBeLessThan(BASE_GAME_MASTER_PROMPT.length * 0.87);
  });

  it("keeps the rules those passages carried: no phantom board claim, nothing said about why or whether true", () => {
    for (const rule of [
      "Never narrate a competition, ceremony or vote it has not run, the player somewhere it has not moved them",
      "a deal struck, an alliance formed or joined, or privacy it did not give",
      "never say its tier or whether it is true",
      "never say the player's information was wrong, or why",
      "never confirm one yourself; a wrong guess carries no tell",
      "before the game has handed it to you",
      "until the game has handed it to you",
      "Never promise privacy in a shared room.",
    ]) expect(flat(short), rule).toContain(rule);
  });

  it("keeps every lever the storyteller still holds", () => {
    for (const lever of ["recordInteraction", "submitDecision", "runCompetition", "exposeSecret", "tradeSecret", "surfaceInformationTo", "npcVoice", "whereabouts", "askJuror", "requestSelfEviction"]) {
      expect(short).toContain(`• ${lever} — `);
    }
  });

  it("holds the same list of tools the front end takes out of the request", () => {
    const py = readFileSync("frontend/src/agent_tools.py", "utf8");
    const set = /NARRATOR_READING_OWNED_TOOLS = frozenset\(\{([\s\S]*?)\}\)/.exec(py)![1]!.replace(/#.*$/gm, "");
    expect([...set.matchAll(/"(\w+)"/g)].map((m) => m[1]).sort()).toEqual([...READING_OWNED_LEVERS].sort());
  });

  it("without the flag the text is unchanged, apart from the two casting levers a started season drops (ORW-1244)", () => {
    expect(standing({})).toBe(BASE_GAME_MASTER_PROMPT.replace(/  • updateCasting —[\s\S]*?(?=  • getGameState)/, ""));
  });

  it("crosses the tool boundary, and a non-boolean is refused", async () => {
    const reg = composeRuntime({ clock: new FakeClock(), seed: 3 }).registry as GameSessionRegistry;
    const mcp = reg.resolver()("player", "short-brief");
    await mcp.callTool("createCharacter", { playerName: "The Player", seed: 3, archetype: "floater" });
    const on = (await mcp.callTool("getMomentPrompt", { worldFirst: true, proseToolless: true })) as { systemPrompt: string };
    expect(on.systemPrompt).toContain("THE GAME ACTS ON WHAT THE PLAYER DOES");
    await expect(Promise.resolve().then(() => mcp.callTool("getMomentPrompt", { proseToolless: "yes" }))).rejects.toThrow();
  });
});
