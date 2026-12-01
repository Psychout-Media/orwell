import { describe, it, expect } from "vitest";
import { playSeason } from "../support/whatFired/player";

/**
 * ORW-788 REAL PATH: a played season (the scripted talking player, real levers, nothing set by hand). Every night's sealed naming prompts are read as issued.
 * Public material reaches them (week results, usual rooms, public moments), and nothing hidden does: every "was in the room when" line in any prompt is the content of
 * a public (not hidden) event. Roles only.
 */
describe("the sealed naming prompt draws on public moments (played)", () => {
  it("prompts carry public material and never a hidden moment", async () => {
    const prompts: string[] = [];
    const realPrompts: string[] = [];
    let sharedPublic = 0;
    let publicSeen = 0;
    let hiddenContents = new Set<string>(), publicContents = new Set<string>();
    await playSeason({ seed: 3, user: "wf-788", maxMessages: 1200, survive: true, watch: async ({ sess }) => {
      const s = sess as any;
      for (const t of Object.values(s.live?.nameTickets ?? {}) as Array<{ prompt: string; kind: string }>) { prompts.push(t.prompt); if (t.kind === "real") {
        realPrompts.push(t.prompt);
        const members: string[] = s.alliances.byId((t as { allianceId?: string }).allianceId)?.members ?? [];
        const table = s.traitTable();
        const shown: string[] = JSON.parse(t.prompt.split("\n").pop()!).sharedTraits;
        if (members.length && shown.some((x) => /^(has held|has sat|has won|was pulled|usually found in|was in the room when)/.test(x) && members.every((m) => (table.get(m) ?? []).includes(x)))) sharedPublic++;
      } }
      for (const e of s.record?.events() ?? []) (e.hidden ? hiddenContents : publicContents).add(String(e.content).trim().slice(0, 160));
      return false;
    } });
    expect(prompts.length, "naming prompts were issued").toBeGreaterThan(0);
    for (const p of prompts) {
      const traits: string[] = JSON.parse(p.split("\n").pop()!).sharedTraits;
      for (const t of traits) {
        if (/^(has held|has sat|has won|was pulled|usually found in|was in the room when)/.test(t)) publicSeen++;
        if (t.startsWith("was in the room when: ")) {
          const c = t.slice("was in the room when: ".length);
          expect([...publicContents].some((x) => x.endsWith(c)), "a public moment in a prompt is a public event").toBe(true);
          expect(/\d/.test(c), "a public moment never carries a week, day or hour").toBe(false);
        }
      }
    }
    expect(publicSeen, "public material reached the naming prompts").toBeGreaterThan(0);
    const isPublic = (t: string) => /^(has held|has sat|has won|was pulled|usually found in|was in the room when)/.test(t);
    expect(realPrompts.some((p) => (JSON.parse(p.split("\n").pop()!).sharedTraits as string[]).some(isPublic)), "a real alliance's prompt drew on what its members lived through in public").toBe(true);
    expect(sharedPublic, "a real prompt carried a public moment every member of the alliance shared").toBeGreaterThan(0);
  }, 900_000);
});
