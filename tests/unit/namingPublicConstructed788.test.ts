import { describe, it, expect } from "vitest";
import { playSeason } from "../support/agendaSeasonDriver";
import { PLAYER } from "../../src/domain/ids";

/**
 * ORW-788, rebuilt on a CONSTRUCTED state (ORW-1364: the seeded real-path scan moved with every gameplay change, and cost about 5 minutes a run). A played season is driven headlessly to its first
 * board; then a real alliance of three living NPCs is stated (sealed, awaiting its own name), one public moment the whole house witnessed and one hidden moment only the members witnessed are recorded, and the
 * engine's own nightly door issues the sealed naming prompts. Every "was in the room when" line in any prompt is the content of a public event; the hidden moment never appears; no week, day or hour does.
 * No seed is scanned. Roles only.
 */
type Ev = { id: string; ts: number; type: string; initiator: string; witnessSet: string[]; hidden: boolean; content: string };
type Internals = {
  live: { active: string[]; playedGame?: boolean; week: number; nameNight?: number; namePending?: string[]; groupIdentity?: Record<string, unknown> };
  record: { events: () => Ev[]; hidden: () => unknown[] };
  issueNameTickets(): void;
  allianceNameTickets(): Array<{ ticket: string; prompt: string }>;
  alliances: { add(name: string, founder: string, members: string[], beat: number): { id?: string } | unknown };
};
const PUBLIC = "a pot boils over and the kitchen erupts";
const HIDDEN = "a quiet plot against the head of the house";

describe("the sealed naming prompt draws on public moments (constructed)", () => {
  it("prompts carry the public moment the members shared, never the hidden one, never a week, day or hour", () => {
    let sess: Internals | undefined;
    playSeason(1, { stopAtWeek: 1, configure: (x) => { sess = x as unknown as Internals; }, observe: () => {} });
    const s = sess!;
    expect(s.live.playedGame, "a person is playing").toBe(true);
    const npcs = s.live.active.filter((x) => x.startsWith("npc:"));
    expect(npcs.length).toBeGreaterThanOrEqual(6);
    const members = npcs.slice(0, 3);
    const house = [PLAYER, ...npcs];
    const made = s.alliances.add("a pact", members[0]!, members, 1) as { id?: string };
    const id = made?.id ?? (s.alliances as unknown as { all(): Array<{ id: string; name: string }> }).all().find((a) => a.name === "a pact")!.id;
    s.live.groupIdentity = { ...(s.live.groupIdentity ?? {}), [id]: { kind: "alliance", since: 0, week: s.live.week, sealed: { name: "a pact", floor: "a pact", authored: false } } };
    s.live.namePending = [id];
    s.live.nameNight = undefined;
    const ev = (n: string, hidden: boolean, witnessSet: string[], content: string): Ev => ({ id: `trigger:erupt:test:${n}`, ts: 0, type: "house-event", initiator: members[0]!, witnessSet, hidden, content });
    const added: Ev[] = [
      ev("1", false, house, PUBLIC),
      ev("2", true, members, HIDDEN),
      ev("3", false, house, "Week 2, day 4: a door slams on the whole house"), // a timed line is stripped to its words
      ev("4", false, house, "At 3 a.m. a door slams"), // a line still carrying a number is left out
    ];
    const was = s.record;
    s.record = { ...was, events: () => [...was.events(), ...added] }; // the house's record, with the stated moments on the end
    s.issueNameTickets();

    const prompts = s.allianceNameTickets().map((t) => JSON.parse(t.prompt.split("\n").pop()!).sharedTraits as string[]);
    expect(prompts.length, "naming prompts were issued").toBeGreaterThan(0);
    const all = prompts.flat();
    const moments = all.filter((t) => t.startsWith("was in the room when: ")).map((t) => t.slice("was in the room when: ".length));
    expect(moments.length, "public material reached the naming prompts").toBeGreaterThan(0);
    for (const c of moments) {
      expect(["a pot boils over and the kitchen erupts", "a door slams on the whole house"], "a moment in a prompt is a public event").toContain(c);
      expect(/\d/.test(c), "a moment carries no week, day or hour").toBe(false);
    }
    expect(all.some((t) => t.includes(HIDDEN)), "no hidden moment in any prompt").toBe(false);
    const tickets = Object.values((s as unknown as { live: { nameTickets: Record<string, { kind: string; prompt: string }> } }).live.nameTickets);
    const real = tickets.filter((t) => t.kind === "real").map((t) => JSON.parse(t.prompt.split("\n").pop()!).sharedTraits as string[]);
    expect(real.length, "the real alliance's prompt was issued").toBe(1);
    expect(real[0]!.some((t) => t.startsWith("was in the room when: ")), "a real prompt carried a public moment every member shared").toBe(true);
  }, 120_000);
});
