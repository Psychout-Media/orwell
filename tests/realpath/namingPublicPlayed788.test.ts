import { describe, it, expect } from "vitest";
import { playSeason } from "../support/whatFired/player";
import { firstSeedWhere } from "../support/firstSeedWhere";
import { wfScan } from "./playedSeason";

/**
 * ORW-788 REAL PATH: a played season (the scripted talking player, real levers, nothing set by hand). Every night's sealed naming prompts are read as issued.
 * Public material reaches them (week results, usual rooms, public moments), and nothing hidden does: every "was in the room when" line in any prompt is the content of
 * a public (not hidden) event. Roles only.
 */
describe("the sealed naming prompt draws on public moments (played)", () => {
  it("prompts carry public material and never a hidden moment", async () => {
    // ORW-1130: one toast a turn moved the played seasons (the old fixed season no longer carries a public moment every member of a real alliance shared), so the season is picked: the first where prompts carry public
    // material, a real alliance's prompt drew on it, and every member shared one. Every season tried is checked for a hidden moment in a prompt (a leak is kept and fails below, whichever season is picked).
    const isPublic = (t: string) => /^(has held|has sat|has won|was pulled|usually found in|was in the room when)/.test(t);
    const leaks: string[] = [];
    const found = await firstSeedWhere(async (seed) => {
      const prompts: string[] = [];
      const realPrompts: string[] = [];
      let sharedPublic = 0;
      const hiddenContents = new Set<string>(), publicContents = new Set<string>();
      await playSeason({ seed, user: `wf-${seed}`, maxMessages: 1200, survive: true, watch: async ({ sess }) => {
        const s = sess as any;
        for (const t of Object.values(s.live?.nameTickets ?? {}) as Array<{ prompt: string; kind: string }>) { prompts.push(t.prompt); if (t.kind === "real") {
          realPrompts.push(t.prompt);
          const members: string[] = s.alliances.byId((t as { allianceId?: string }).allianceId)?.members ?? [];
          const table = s.traitTable();
          const shown: string[] = JSON.parse(t.prompt.split("\n").pop()!).sharedTraits;
          if (members.length && shown.some((x) => isPublic(x) && members.every((m) => (table.get(m) ?? []).includes(x)))) sharedPublic++;
        } }
        for (const e of s.record?.events() ?? []) (e.hidden ? hiddenContents : publicContents).add(String(e.content).trim().slice(0, 160));
        return false;
      } });
      let publicSeen = 0;
      for (const p of prompts) {
        for (const t of JSON.parse(p.split("\n").pop()!).sharedTraits as string[]) {
          if (isPublic(t)) publicSeen++;
          if (t.startsWith("was in the room when: ")) {
            const c = t.slice("was in the room when: ".length);
            if (![...publicContents].some((x) => x.endsWith(c))) leaks.push(`seed ${seed}: a moment in a prompt is not a public event`);
            if (/\d/.test(c)) leaks.push(`seed ${seed}: a moment carries a week, day or hour`);
          }
        }
      }
      const realPublic = realPrompts.some((p) => (JSON.parse(p.split("\n").pop()!).sharedTraits as string[]).some(isPublic));
      return prompts.length > 0 && publicSeen > 0 && realPublic && sharedPublic > 0 ? { prompts: prompts.length, publicSeen, sharedPublic } : undefined;
    }, wfScan([3, 1, 2, 4, 5], "a played season whose naming prompts carry public moments, one a real alliance's members all shared"));
    expect(leaks, "a public moment in a prompt is a public event, and never carries a week, day or hour").toEqual([]);
    expect(found.at.prompts, "naming prompts were issued").toBeGreaterThan(0);
    expect(found.at.publicSeen, "public material reached the naming prompts").toBeGreaterThan(0);
    expect(found.at.sharedPublic, "a real prompt carried a public moment every member of the alliance shared").toBeGreaterThan(0);
  }, 900_000);
});
