import { describe, it, expect, afterEach } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PREMIERE_ARRIVAL_EVERY_MINUTES, PREMIERE_CIRCLE_AFTER_LAST_MINUTES } from "../../src/engine/premiereEntrances";
import { MINUTES_PER_MESSAGE } from "../../src/engine/sleepConstants";
import { isCommonArea, isSleepingRoom } from "../../src/engine/houseTour";
import { answerPending } from "../../features/support/answerPending";

/**
 * ORW-1524 (Ryne 2026-12-06, record 0025): the premiere runs on PRODUCTION TIMING. A played premiere through the real session: the player only sends messages (and the narrator's own advance for the
 * toast and the night). Logs the nine beats in order with the game minute of each. Roles only.
 */
afterEach(() => GameSessionAdapter.setTimeOfDayEnabled(null));
type Sess = Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any

function start(seed: number): Sess {
  GameSessionAdapter.setTimeOfDayEnabled(true);
  const s = new GameSessionRegistry().sandboxFor(`prod1524-${seed}`).session as Sess;
  s.createCharacter({ playerName: "The Player", seed });
  return s;
}
let m = 0;
const say = (s: Sess): void => { s.noteMessage({ messageId: `p${m++}` }); };
const minute = (s: Sess): number => Math.round(s.inGameAbsHour() * 60);
const live = (s: Sess) => s.live;
const pe = (s: Sess) => s.live.premiereEntrance;
const rooms = (s: Sess): [string, string][] => [...(s.presence as Map<string, string>)];
const insideNpcs = (s: Sess): string[] => pe(s).order.slice(0, pe(s).arrived).filter((id: string) => id !== "player");

describe("ORW-1524: the scripted premiere logs the nine beats in order, spaced in game time", () => {
  for (const seed of [3, 7, 21]) {
    it(`seed ${seed}`, () => {
      const s = start(seed);
      const log: Array<{ beat: number; at: number }> = [];
      const mark = (beat: number): void => { if (!log.some((l) => l.beat === beat)) log.push({ beat, at: minute(s) }); };
      // 1) already inside when the player walks in
      const insideAtStart = pe(s).arrived;
      expect(insideAtStart).toBe(pe(s).playerPos);
      say(s); mark(1);
      expect(pe(s).arrived, "the player's own walk-in is released at once").toBe(insideAtStart + 1);
      // 2, 3, 4) entrances every ten game minutes, whatever the player says; the crowd fills the open rooms; the tour is free
      const arrivals: number[] = [minute(s)];
      let triedDoor = false;
      for (let i = 0; i < 200 && pe(s).arrived < pe(s).order.length; i++) {
        const before = pe(s).arrived;
        const adv = s.advanceGame(); // the narrator (or a "next") asking: production does not hurry
        expect(pe(s).arrived, "an advance never brings anyone in early").toBe(before);
        expect(adv.held?.next).toBe("premiere-arrival");
        say(s);
        expect(pe(s).arrived - before).toBeLessThanOrEqual(1);
        if (pe(s).arrived > before) { arrivals.push(minute(s)); mark(2); }
        const open = insideNpcs(s).map((id) => (s.presence as Map<string, string>).get(id)!);
        expect(open.every((r) => isCommonArea(r as never)) || pe(s).arrived >= pe(s).order.length, "arrivals stand in the open common area").toBe(true);
        if (log.some((l) => l.beat === 2) && insideNpcs(s).length >= 12 && pe(s).arrived < pe(s).order.length) {
          expect(new Set(open).size, "pockets, not one room").toBeGreaterThan(1);
          mark(3);
        }
        expect(rooms(s).filter(([id, r]) => (id === "player" || insideNpcs(s).includes(id)) && isSleepingRoom(r as never)), "nobody is behind a locked door").toEqual([]);
        if (!triedDoor) {
          triedDoor = true;
          const here = s.whereabouts().room;
          const refused = s.movePlayer("bedroom-a");
          expect(refused.moveRefused?.reason).toBe("bedroom-locked");
          expect(refused.moveRefused?.detail).toMatch(/locked/);
          expect(s.whereabouts().room).toBe(here);
          const words = s.resolvePlayerMove({ text: "I go to bedroom B" });
          expect(words.playerMove).toMatchObject({ refused: true });
          expect(words.playerMove.reason).toMatch(/locked/);
          expect(s.movePlayer("backyard").room, "the rest of the house is theirs to walk").toBe("backyard");
        }
      }
      expect(pe(s).arrived).toBe(16);
      expect(s.movePlayer("kitchen").room, "the tour: everyone is in and the player still walks freely").toBe("kitchen");
      expect(s.movePlayer("backyard").room).toBe("backyard");
      mark(4);
      // ORW-1280: a walk costs minutes, so the clock can sit between the five-minute message ticks; production keeps its own ten-minute schedule and each arrival shows at the first message after its minute
      for (let i = 1; i < arrivals.length; i++) {
        expect(arrivals[i]! - arrivals[i - 1]!).toBeGreaterThan(PREMIERE_ARRIVAL_EVERY_MINUTES - MINUTES_PER_MESSAGE);
        expect(arrivals[i]! - arrivals[i - 1]!).toBeLessThan(PREMIERE_ARRIVAL_EVERY_MINUTES + MINUTES_PER_MESSAGE);
      }
      // 5) the circle is called on production timing, with no ready cue from the player
      const lastArrival = arrivals[arrivals.length - 1]!; // the arrival itself, not the end of the tour walk after it
      for (let i = 0; i < 20 && pe(s).stage === "entrances"; i++) say(s);
      expect(pe(s).stage).toBe("toast");
      expect(minute(s) - lastArrival).toBeGreaterThan(PREMIERE_CIRCLE_AFTER_LAST_MINUTES - MINUTES_PER_MESSAGE);
      expect(minute(s) - lastArrival).toBeLessThan(PREMIERE_CIRCLE_AFTER_LAST_MINUTES + MINUTES_PER_MESSAGE);
      expect(s.whereabouts().room).toBe("living-room");
      expect(s.movePlayer("bedroom-a").moveRefused?.reason).toBe("bedroom-locked");
      mark(5);
      // 6) the toast, one speaker a release; the player's slot is released alone
      let playerSlotAlone = false;
      for (let i = 0; i < 60 && pe(s).stage === "toast"; i++) {
        say(s);
        const adv = s.advanceGame();
        const speakers: unknown[] = adv.event?.detail?.speakers ?? [];
        if (speakers.some((x: any) => x?.isPlayer)) playerSlotAlone = speakers.length === 1; // eslint-disable-line @typescript-eslint/no-explicit-any
        if (speakers.length) mark(6);
      }
      expect(playerSlotAlone).toBe(true);
      // 7) the host closes the circle and the bedrooms open
      expect(pe(s).stage).toBe("done");
      expect(live(s).beds?.claims.length ?? 0).toBe(0);
      mark(7);
      // 8) the bed rush
      for (let i = 0; i < 20 && !live(s).bedRush?.done && !live(s).bedRush?.windowEnded; i++) say(s);
      expect(live(s).beds.claims.length).toBeGreaterThan(0);
      const door = s.movePlayer("bedroom-a");
      expect(door.moveRefused).toBeUndefined();
      expect(door.room).toBe("bedroom-a");
      mark(8);
      // 9) the first morning, then the first HOH
      s.turnIn();
      for (let i = 0; i < 300 && !live(s).competition && s.phase === "premiere"; i++) {
        say(s);
        const g = s.getGameState();
        if (g.pending) { const r = answerPending(g.pending); if (r) s.submitDecision(r); continue; }
        if (g.daySchedule?.due) s.advanceGame(); else if (live(s).nightDepth < 8) s.turnIn();
      }
      for (let i = 0; i < 100 && s.phase === "premiere"; i++) { say(s); s.advanceGame(); }
      expect(s.phase).toBe("hoh-competition");
      mark(9);
      expect(log.map((l) => l.beat)).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9]);
      for (let i = 1; i < log.length; i++) expect(log[i]!.at).toBeGreaterThanOrEqual(log[i - 1]!.at);
    }, 600_000);
  }

  it("the admin fast-forward is not held by the production timing", () => {
    const s = start(3);
    say(s);
    expect(pe(s).stage).toBe("entrances");
    expect(s.advanceToFinale().finished).toBe(true);
  }, 600_000);
});
