import { describe, it, expect } from "vitest";
import { playMixGame } from "../support/houseMixDriver";
import { walkInLine, WALK_IN_REACTIONS, WALK_IN_MAX_HOURS, WALK_IN_SLIP_NOTE, isPrivateTalk } from "../../src/engine/walkIn";

/**
 * ORW-1321 (TC-6.4; ADR 0023 step 1, the Vault Wall): the player can sense the hidden game through what it leaves behind, as a fixed public cue and never as content. The trace tested here is the talk that stops
 * when the player walks in: a REAL hidden private talk between two houseguests (made by the house's own life, nothing injected), the player walks into the room, and the narrator is handed who is there and the
 * MANNER of each reaction (one of the four fixed lines), never what the talk was about. Where nothing hidden happened, no trace appears. Played seasons of the house-mix driver; the player's only act is moving
 * (the real `moveTo` lever); every check READS the session. Roles only. HEAVY LANE (tests/uat/**).
 */
type Ev = { id: string; hidden?: boolean; content?: string; type: string; witnessSet: string[]; houseLife?: { action: string; place: string; at?: number } };
type Sess = {
  house?: { player: { id: string } }; live: { evictionOrder?: string[] }; presence: Map<string, string>; walkInDone: string[]; inGameAbsHour(): number | undefined; awakeNow(): Set<string> | null;
  record?: { events(): Ev[] }; getGameState(): { walkedIn?: { room: string; with: Array<{ id: string; name: string }>; reactions: Array<{ id: string; line: string }> } };
  getMomentPrompt(r: { moment: string }): unknown;
};
const SEEDS = [3, 11, 12, 13];
const LINES = new Set(WALK_IN_REACTIONS.map((r) => walkInLine(r)));

describe("a talk that stops when the player walks in (played, from real hidden talks)", () => {
  it("the trace is a fixed manner line for the pair that was talking and never the talk's content; with no hidden talk there is none", async () => {
    let caught = 0, controls = 0;
    for (const seed of SEEDS) {
      let s: Sess | undefined;
      let wait = 0;
      await playMixGame(seed, 900, { user: `mixdrv-${seed}`,
        onStep: (sess) => { s = sess as Sess; },
        onMessage: async (call) => {
          if (!s?.house || ++wait % 3 !== 0) return;
          const me = s.house.player.id, hour = s.inGameAbsHour(), awake = s.awakeNow();
          if (hour === undefined || s.live.evictionOrder?.includes(me)) return; // an evicted player cannot walk anywhere
          const here = (id: string) => s!.presence.get(id);
          const events = s.record?.events() ?? [];
          // a hidden private talk, recent in game time, whose whole company is in one room (not the player's) and awake
          const talk = [...events].reverse().slice(0, 40).find((e) => {
            const hl = e.houseLife;
            if (!e.hidden || !hl || hl.place === "hoh-room" || hl.at === undefined || !isPrivateTalk(hl.action) || hour - hl.at > WALK_IN_MAX_HOURS || hour < hl.at || s!.walkInDone.includes(e.id)) return false;
            const people = [...new Set(e.witnessSet)].filter((x) => x !== me);
            // Ryne 2026-11-17 (b): an ordinary talk in the same room is walked in on too, and the latest one is the one met, so the strategic talk is only the one met when no later hidden talk happened in that room in the window
            const laterHere = events.slice(events.indexOf(e) + 1).some((o) => o.hidden && o.houseLife?.place === hl.place && o.houseLife.at !== undefined && hour - o.houseLife.at <= WALK_IN_MAX_HOURS);
            return !laterHere && people.length === 2 && people.every((x) => here(x) === hl.place && (!awake || awake.has(x))) && here(me) !== hl.place;
          });
          const rooms = new Map<string, number>();
          for (const [id, r] of s.presence) if (id !== me && (!awake || awake.has(id))) rooms.set(r, (rooms.get(r) ?? 0) + 1);
          if (talk) {
            const hl = talk.houseLife!;
            const before = JSON.stringify(s.getMomentPrompt({ moment: "social" })); // the prompt's own wording (boilerplate, names, the roster) is not the talk's content: only words new to the prompt count
            await call("moveTo", { room: hl.place.replace(/-/g, " ") });
            const w = s.getGameState().walkedIn;
            expect(w, "the player walked in on a real private talk: the trace appears").toBeDefined();
            expect(w!.room).toBe(hl.place);
            expect(w!.with.map((x) => x.id).sort(), "the pair that was talking").toEqual([...new Set(talk.witnessSet)].filter((x) => x !== me).sort());
            for (const r of w!.reactions) expect(LINES, "a fixed manner line").toContain(r.line);
            const blob = (JSON.stringify(w) + JSON.stringify(s.getMomentPrompt({ moment: "social" }))).split(WALK_IN_SLIP_NOTE).join(""); // the slip note is the engine's fixed instruction, not the talk
            const words = String(talk.content ?? "").split(/\W+/).filter((x) => x.length >= 5 && !before.includes(x));
            for (const x of words) expect(blob, `the talk's content word "${x}" never reaches the narrator`).not.toContain(x);
            expect(blob).not.toContain(talk.content ?? "\u0000");
            expect(JSON.stringify(w), "the kind of talk is never named").not.toMatch(/scheme|plot|alliance|attack|wedge|target|pitch/i);
            caught++;
          } else {
            // control: a room with two or more awake houseguests where no private talk happened that the player could walk in on
            const room = [...rooms].find(([r, n]) => n >= 2 && r !== s!.presence.get(me) && r !== "diary-room" && !events.slice(-40).some((e) => e.hidden && e.houseLife?.place === r && e.houseLife.at !== undefined && hour - e.houseLife.at <= WALK_IN_MAX_HOURS));
            if (!room) return;
            await call("moveTo", { room: room[0].replace(/-/g, " ") });
            if (s.presence.get(me) === room[0]) { expect(s.getGameState().walkedIn, "no hidden talk happened here: no trace").toBeUndefined(); controls++; }
          }
        },
      });
    }
    console.log(`TRACES walkedIn=${caught} controls=${controls}`);
    expect(caught, "non-vacuous: real hidden talks were walked in on").toBeGreaterThan(0);
    expect(controls, "non-vacuous: rooms with company and no hidden talk were entered").toBeGreaterThan(0);
  }, 900_000);
});
