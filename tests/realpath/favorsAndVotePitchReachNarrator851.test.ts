import { describe, it, expect } from "vitest";
import { playUntil } from "./playedSeason";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER } from "../../src/domain/ids";

/**
 * ORW-851 (leftover of ORW-794): a favor the player is owed, and a vote pitch a houseguest has floated, were told to the narrator only through gameStatus (it had to call the tool and read the field), so one the model did
 * not go and look up was never voiced. The moment prompt now carries a line for each from the view's own fields. Real path: the scripted talking player plays a seed until the engine itself reaches the state (a favor owed
 * to them after a kept deal; a vote pitch the engine floated), then the narrator's per-turn moment prompt must name it. Reads only; nothing is set by hand. Roles only.
 */
describe("owed favors and an open vote pitch are in the narrator's moment prompt (played)", () => {
  it("while a favor is owed the prompt names who owes it and the lever", async () => {
    // ORW-1198 (built, not hinted): the played season is driven only as far as a few messages in (houseguests present, a played game); then the engine's own bank call
    // makes the situation the test needs: a favor owed to the player by a houseguest (the same call a kept deal makes). Nothing here waits for a seed to produce a kept deal.
    const at = await playUntil(1, (s) => s.msg >= 3 && (s.sess.livingIds() as string[]).length > 2, { user: "wf-1", maxMessages: 200 });
    const npc = (at.sess.livingIds() as string[]).find((id) => id !== PLAYER)!;
    at.sess.bankOwedFavor(npc, PLAYER);
    const owed = at.sess.gameStatus().owedFavors!;
    expect(owed?.length, "the favor is owed").toBeGreaterThan(0);
    const line = (at.sess.getMomentPrompt({}).systemPrompt as string).split("\n").find((l: string) => l.startsWith("- FAVORS OWED TO THE PLAYER")) ?? "";
    expect(line, "the prompt carries the owed-favors line").not.toBe("");
    for (const f of owed) { expect(line).toContain(f.from.name); expect(line).toContain(`(${f.n})`); }
    expect(line).toContain("callInFavor");
  }, 600_000);
  it("while a vote pitch is open the prompt names who floated it and what they ask", async () => {
    // ORW-1401 (built, not scanned): the same few played messages, then the engine's own state is set as the engine writes it (a floated pitch rides its own slot beside a standing deal offer, as
    // `maybeFloatVotePitch` builds it); the narrator's moment prompt must then name who floated it and what they ask. The scan for a season that floats one to the player took about 220 s.
    const at = await playUntil(1, (s) => s.msg >= 3 && (s.sess.livingIds() as string[]).length > 2, { user: "wf-pitch-1", maxMessages: 200 });
    const [pitcher, nominee] = (at.sess.livingIds() as string[]).filter((id) => id !== PLAYER);
    const live = (at.sess as any).live; // eslint-disable-line @typescript-eslint/no-explicit-any
    const name = (id: string): string => (at.sess as any).nameOf(id); // eslint-disable-line @typescript-eslint/no-explicit-any
    const offer = { id: `pitch:${pitcher}:${live.week}`, from: pitcher, kind: "vote", terms: `${name(pitcher!)} asks ${name(PLAYER)} to keep ${name(nominee!)} at this week's eviction`, madeWeek: live.week };
    live.dealOffer = { ...offer, id: `offer:${pitcher}:${live.week}`, kind: "safety", terms: "a safety pact" };
    live.votePitch = offer;
    const pitch = at.sess.gameStatus().openVotePitch!;
    expect(pitch, "the view carries the open pitch").toBeTruthy();
    const line = (at.sess.getMomentPrompt({}).systemPrompt as string).split("\n").find((l: string) => l.startsWith("- VOTE PITCH OPEN")) ?? "";
    expect(line, "the prompt carries the vote-pitch line").not.toBe("");
    expect(line).toContain(pitch.from.name);
    expect(line).toContain(pitch.terms);
    live.votePitch = undefined; // not vacuous: with the pitch gone the line goes
    expect((at.sess.getMomentPrompt({}).systemPrompt as string).includes("- VOTE PITCH OPEN")).toBe(false);
  }, 600_000);
  it("with nothing owed and no pitch there is neither line", () => {
    const s = new GameSessionRegistry().sandboxFor("no-fav-pitch").session as any; // eslint-disable-line @typescript-eslint/no-explicit-any
    s.createCharacter({ playerName: "The Player", seed: 5 });
    s.noteMessage({ messageId: "m0" });
    const text = s.getMomentPrompt({}).systemPrompt as string;
    expect(text).not.toContain("- FAVORS OWED TO THE PLAYER");
    expect(text).not.toContain("- VOTE PITCH OPEN");
  });
});
