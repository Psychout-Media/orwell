import { describe, it, expect } from "vitest";
import { playedGame } from "../support/playedGame";
import { firstSeedWhereSync } from "../support/firstSeedWhere";
import { wfScan } from "./playedSeason";

/**
 * ORW-750 (2): the narrator voiced six houseguests promising to keep a nominee while the engine held no promise for any of them, so the vows bound nothing. The moment prompt now lists, in the week of a nomination,
 * the vote promises that ARE on the record for each nominee (names only, what the player was told or heard), and says a vow not listed is not on the record. REAL PATH: a season is played through the player's levers
 * to a week with a nominee (ORW-1645: the block is the HOH's, so the seasons are scanned with no hint; the player walks to a houseguest who is off the block, its own move); the line says nobody for each nominee; one houseguest who is in the room with the player promises to keep a nominee through the real `recordInteraction` lever (the typed promise, as the
 * front-end belt records it); the next prompt lists that houseguest for that nominee ONLY (a houseguest who voiced nothing recorded is not listed). Nothing is set by hand. Roles only. HEAVY LANE (tests/realpath).
 */
type Live = { nominees?: string[]; finalNominees?: string[]; hoh?: string; finished?: boolean };
const promiseLine = (g: ReturnType<typeof playedGame>): string => (g.s.getMomentPrompt({}).systemPrompt as string).split("\n").find((l) => l.startsWith("- VOTE PROMISES ON THE RECORD")) ?? "";
describe("the vote promises on the record are in the narrator's prompt", () => {
  it("lists a recorded promise for its nominee only, says nobody otherwise, and is absent when no one is on the block", async () => {
    // a week with two nominees, neither the player, and a houseguest in the player's room who is not on the block and not the HOH (the player walks to one: its own move)
    let voter = "", nominee = "";
    const { at: g } = firstSeedWhereSync((seed, sandbox) => {
      const game = playedGame({ seed, user: sandbox });
      const lv = (): Live => (game.s.snapshot() as unknown as { live: Live }).live;
      const nominated = (): string[] => (lv().finalNominees ?? lv().nominees ?? []) as string[];
      expect(promiseLine(game), "nobody is on the block at the start").toBe("");
      game.playUntil(() => {
        const nom = nominated();
        if (nom.length < 2 || nom.includes("player")) return false;
        const free = (id: string): boolean => id !== "player" && !nom.includes(id) && id !== lv().hoh;
        const here = (): string[] => (game.s.whereabouts()?.present ?? []).map((p) => p.id as string).filter(free);
        if (here().length === 0 && !game.s.getGameState().pending) {
          const sess = game.s as unknown as { presence: Map<string, string>; livingIds(): string[] };
          const room = sess.livingIds().filter(free).map((id) => sess.presence.get(id)).find((r) => !!r);
          if (room) { try { game.s.movePlayer(room); } catch { /* the walk was refused at this beat: a later message tries again */ } }
        }
        const present = here();
        if (present.length === 0) return false;
        voter = present[0]!; nominee = nom[0]!;
        return true;
      }, 1500, "a week with two nominees and a free houseguest in the room");
      return game;
    }, wfScan([], "a week with two non-player nominees and a free houseguest in the player's room"));
    const live = (): Live => (g.s.snapshot() as unknown as { live: Live }).live;
    const block = (): string[] => (live().finalNominees ?? live().nominees ?? []) as string[];
    const line = (): string => promiseLine(g);
    const nameOf = (id: string): string => (g.s.getGameState().house as Array<{ id: string; name: string }>).find((h) => h.id === id)!.name;
    const before = line();
    expect(before, "the line is present while someone is on the block").toContain("VOTE PROMISES ON THE RECORD");
    expect(before, "no promise is on the record yet: nobody for each nominee").not.toContain(nameOf(voter));
    expect((before.match(/nobody/g) ?? []).length).toBe(block().length);
    expect(before).toContain("A vow that is not listed is not on the record");
    await g.sb.mcp.player.callTool("recordInteraction", { initiator: voter, witnessSet: [voter, "player"], content: "I will vote to keep them.", promise: { what: "no-evict-vote", from: voter, subject: nominee } });
    const after = line();
    expect(after, "the recorded promise is listed for its nominee").toContain(`${nameOf(nominee)}: ${nameOf(voter)}`);
    const other = nameOf(block()[1]!);
    expect(after, "the other nominee still has nobody").toContain(`${other}: nobody`);
    expect(after, "names only: no number, no sincerity").not.toMatch(/\d|sincer|honest|loyal/i);
  }, 1_800_000);
});
