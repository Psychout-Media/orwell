import { describe, it, expect, afterEach } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { PLAYER } from "../../src/domain/ids";

/**
 * ORW-707 (PT-7, a Vault Wall leak from a played game): the bedtime recap told the player a rumor about a houseguest they had never been introduced to. A recap line may only name people the
 * player has met or shared a scene with. Played through the real registry wiring: the premiere entrances run on the player's messages and the night falls before everyone has walked in, then the
 * real knowledge service surfaces rumors to the player. Roles only.
 */
afterEach(() => GameSessionAdapter.setTimeOfDayEnabled(null));

describe("ORW-707 - the bedtime recap never names a houseguest the player has not met (unit: the rumors are set by hand)", () => {
  // ORW-810: the real path is blocked. Houseguests the player has not met exist only during the premiere entrances, and in a played premiere no houseguest holds any fact yet,
  // so no in-game pathway (gossip, overhearing, a confidence, the narrator's surfaceInformationTo, which must be anchored in what the teller holds) can bring the player a rumor
  // about anyone before everyone has walked in. Probed with seeds 3, 5, 7, 11: a talking player, a quiet one, and a player who stays in the premiere for four nights.
  // ORW-1570: the real path, played. The leak needs somebody to hold a fact about a houseguest the player has not met; in play nobody does, so this pins that (if it ever changes, this fails and the
  // recap filter needs a played case) and reads the recap at every step while strangers are still outside the player's acquaintance.
  for (const seed of [3, 7, 21]) {
    it(`played seed ${seed}: while anyone is unmet, nobody holds a fact about them and the recap never names them`, () => {
      GameSessionAdapter.setTimeOfDayEnabled(true);
      const sb = new GameSessionRegistry().sandboxFor(`recap-strangers-played-${seed}`);
      const s = sb.session as any;
      s.setPremiereEntrancesEnabled(true);
      s.createCharacter({ playerName: "P", seed });
      s.setPerConversationClockEnabled(true);
      const npcs = s.house.npcs as { id: string; name: string }[];
      let stepsWithStrangers = 0;
      for (let i = 0; i < 80 && s.live.premiereEntrance && s.live.premiereEntrance.stage !== "done"; i++) {
        s.noteMessage({ messageId: `p${i}` });
        const strangers = npcs.filter((n) => !s.introducedNames.has(n.id));
        if (strangers.length > 0) {
          stepsWithStrangers++;
          for (const holder of [...npcs, { id: PLAYER }]) {
            const about = sb.engine.knowledge.knownTo(holder.id).filter((f) => strangers.some((x) => x.id !== holder.id && (f.subject === x.id || f.content.includes(x.name))));
            expect(about, "nobody holds a fact about an unmet houseguest").toEqual([]);
          }
          const recap = JSON.stringify(s.dailyRecap() ?? {});
          expect(strangers.filter((x) => recap.includes(x.name)), "the recap names no stranger").toEqual([]);
        }
        if (s.live.premiereEntrance?.stage === "toast") s.advanceGame();
      }
      expect(stepsWithStrangers, "precondition: the player spent steps with houseguests still unmet").toBeGreaterThan(0);
    });
  }
  for (const seed of [3, 11]) {
    it(`seed ${seed}: a rumor about a stranger stays out of the recap; one about a met houseguest rides`, () => {
      GameSessionAdapter.setTimeOfDayEnabled(true);
      const sb = new GameSessionRegistry().sandboxFor(`recap-strangers-${seed}`);
      const s = sb.session as any;
      s.setPremiereEntrancesEnabled(true);
      s.createCharacter({ playerName: "P", seed });
      s.setPerConversationClockEnabled(true);
      for (let i = 0; i < 3; i++) s.noteMessage({ messageId: `m${i}` });
      // ORW-1524: production has everyone in within a few game hours, so a night with houseguests still to meet is set on the clock here
      s.live.nightDepth = 23.5; s.live.timeOfDay = "late-night";
      const npcs = s.house.npcs as { id: string; name: string }[];
      const strangers = npcs.filter((n) => !s.introducedNames.has(n.id));
      const friends = npcs.filter((n) => s.introducedNames.has(n.id));
      expect(strangers.length, "precondition: the night fell with houseguests still to meet").toBeGreaterThan(0);
      const tell = (about: { id: string; name: string }, factId: string) => {
        const content = `word around the house is that ${about.name} is carrying something they are not telling anyone`;
        sb.engine.knowledge.seedBelief(friends[0]!.id, { content, factId, subject: about.id }, "witnessed");
        sb.engine.knowledge.surfaceInformationTo(PLAYER, { content, subject: about.id }, `told-by:${friends[0]!.id}`);
      };
      tell(strangers[0]!, "g-stranger");
      tell(friends[1]!, "g-friend");
      const recap = s.turnIn().dailyRecap!;
      expect(JSON.stringify(recap), "no stranger's name in the recap").not.toContain(strangers[0]!.name);
      expect(recap.surfaced.join(" "), "the met houseguest's rumor still rides").toContain(friends[1]!.name);
    });
  }
});
