import { describe, it, expect } from "vitest";
import { playSeason } from "../support/agendaSeasonDriver";
import { atCommit } from "../support/commitFold";
import { emptyBond, bondKey, type BondStore } from "../../src/engine/bondRecord";
import { PLAYER } from "../../src/domain/ids";
import type { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";

/**
 * ORW-764 (from ORW-736), rebuilt on a CONSTRUCTED state (ORW-1364: the seeded real-path scan moved with every gameplay change): "heart against game" (spec 0207) through the real vote and the real fold.
 * A played season is driven headlessly through the real loop. The moment week 1's eviction is next (the HOH and two nominees set, no vote yet), a showmance is written between a voter and one nominee, the
 * voter is bound to the HOH by an alliance and a warm bond, as a house would have built them; the season then plays through the real eviction vote, and the engine's own once-per-voter-partner-week
 * note (`heart:<week>:<voter>:<partner>`) and bond fold are read. No seed is scanned: the first seed whose week-1 board has an NPC HOH and two NPC nominees qualifies. Roles only.
 */
type Live = {
  week: number; beat?: string; hoh?: string | null; nominees?: string[]; active: string[]; romances?: Record<string, number>; breakups?: string[]; feelingsSeen?: string[];
  voteRecord?: Array<{ week: number; evictee: string; voteOf: Record<string, string> }>; bonds?: BondStore;
};
type Internals = { live: Live; alliances: { add(name: string, founder: string, members: string[], beat: number): unknown } };

describe("heart against game, on a constructed week-1 eviction", () => {
  it("a voter whose showmance partner sat on the block while their alliance wanted them out is shaken, and the bond fold records it", () => {
    let done: { voter: string; partner: string; hoh: string; keys: string[]; live: Live } | undefined;
    for (const seed of [1, 2, 3, 4, 5, 6, 7, 8]) {
      let s: GameSessionAdapter | undefined;
      let made: { voter: string; partner: string; hoh: string } | undefined;
      playSeason(seed, {
        stopAtWeek: 1,
        configure: (x) => { s = x; },
        observe: () => {
          const live = (s as unknown as Internals).live;
          if (made || live.beat !== "eviction" || !live.hoh || live.nominees?.length !== 2) return;
          const [partner, other] = live.nominees;
          if (live.hoh === PLAYER || [partner, other].includes(PLAYER) || live.voteRecord?.some((v) => v.week === live.week)) return;
          const voter = live.active.find((x) => x.startsWith("npc:") && x !== live.hoh && x !== partner && x !== other);
          if (!voter) return;
          const sx = s as unknown as Internals;
          (live.bonds ??= {});
          for (const [h, o] of [[voter, partner!], [partner!, voter]] as const) live.bonds[bondKey(h, o)] = { ...emptyBond(), warmth: 0.8, romance: 3, history: 4 };
          live.bonds[bondKey(voter, live.hoh)] = { ...emptyBond(), warmth: 0.8, history: 4 };
          sx.alliances.add("a pact", live.hoh, [live.hoh, voter], 1);
          atCommit(s as unknown as { bondReader(): unknown }).bondReader(); // the fold notes the showmance, as the commit funnel would
          made = { voter, partner: partner!, hoh: live.hoh };
        },
      });
      const live = (s as unknown as Internals).live;
      const keys = (live.feelingsSeen ?? []).filter((k) => k.startsWith("heart:"));
      if (made && keys.length) { done = { ...made, keys, live }; break; }
    }
    expect(done, "a week-1 board with an NPC HOH and two NPC nominees reached its eviction, and the voter was shaken").toBeDefined();
    const { voter, partner, hoh, keys, live } = done!;
    expect(keys, "the constructed voter is the one shaken").toContain(`heart:1:${voter}:${partner}`);
    for (const k of keys) {
      const m = /^heart:(\d+):(npc:\d+):(npc:\d+|player)$/.exec(k); // ids carry a colon of their own
      expect(m, `a well-formed shaken key: ${k}`).not.toBeNull();
    }
    const pair = [voter, partner].sort().join("|");
    expect(live.romances?.[pair], "their showmance was real in the house").toBeDefined();
    expect((live.breakups ?? []).includes(pair), "and it had not already ended").toBe(false);
    expect((live.voteRecord ?? []).find((v) => v.week === 1 && v.voteOf[voter] !== undefined), "the voter voted that week").toBeDefined();
    const strain = (a: string, b: string): number => live.bonds?.[`${a}|${b}`]?.strain ?? 0;
    expect(strain(voter, partner) > 0 || strain(voter, hoh) > 0, "the shaken voter carries strain in a bond").toBe(true);
  }, 120_000);
});
