import { Given, Then } from "@cucumber/cucumber";
import { advancePremiere } from "../../tests/support/premiereAdvance";
import assert from "node:assert/strict";
import { GameSessionRegistry } from "../../src/composition/registry";
import type { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { isCommonArea } from "../../src/engine/houseTour";
import { areAdjacent, type Room } from "../../src/domain/house";
import { WALK_MINUTES_PER_ROOM } from "../../src/engine/sleepConstants";
import { resolvePending } from "../support/answerPending";

// Feature 0206 (ORW-654). Roles only. Real played sandboxes; the tour runs on advanceGame and movePlayer.
type Live = { premiereEntrance?: { stage: string; order: string[]; arrived: number; playerPos: number }; houseTour?: { seen: string[] }; champagneCircle?: string; beds?: { owner: Record<string, string>; claims: Array<{ who: string }> }; bedRush?: { done: boolean; windowEnded?: boolean } };
const liveOf = (s: GameSessionAdapter): Live => (s as unknown as { live: Live }).live;
let n = 0;
let s: GameSessionAdapter;
let many: GameSessionAdapter[] = [];
const open = (seed: number, tour: boolean, spoken = true): GameSessionAdapter => {
  const x = new GameSessionRegistry().sandboxFor(`tour-bdd-${n++}`).session as GameSessionAdapter;
  x.setPremiereEntrancesEnabled(true); x.setBedRushEnabled(true); x.setHouseTourEnabled(tour);
  x.createCharacter({ playerName: "P", seed });
  if (spoken) x.noteMessage({ messageId: "m1" }); // ORW-1524: the first message walks the player in
  return x;
};
const step = (x: GameSessionAdapter): void => { const v = advancePremiere(x); if (v.pending) resolvePending(v.pending, (req) => void x.submitDecision(req)); };
const pe = (x: GameSessionAdapter) => liveOf(x).premiereEntrance!;
const walkedIn = (x: GameSessionAdapter): void => { for (let i = 0; i < 20 && pe(x).arrived <= pe(x).playerPos; i++) step(x); };
const everyoneIn = (x: GameSessionAdapter): void => { for (let i = 0; i < 20 && pe(x).arrived < pe(x).order.length; i++) step(x); };

Given("tour: a played premiere where the player has not yet walked in", function () {
  for (const seed of [3, 5, 7, 9, 11, 13, 17, 19]) { s = open(seed, true, false); if (pe(s).playerPos >= 2) break; }
});
Then("tour: a move is refused until the player's own entrance and allowed after it", function () {
  const before = s.whereabouts()!.room;
  s.movePlayer("kitchen");
  assert.equal(s.whereabouts()!.room, before);
  s.noteMessage({ messageId: "m1" });
  walkedIn(s);
  s.movePlayer("kitchen");
  assert.equal(s.whereabouts()!.room, "kitchen");
});
Given("tour: a played premiere with everyone inside", function () { s = open(7, true); everyoneIn(s); });
Then("tour: production's minute calls the circle and the player is in the living room", function () {
  assert.equal(pe(s).stage, "entrances");
  s.movePlayer("backyard");
  step(s);
  assert.equal(pe(s).stage, "toast");
  assert.equal(liveOf(s).champagneCircle, "gathered");
  assert.equal(s.whereabouts()!.room, "living-room");
});
// ORW-1568: the houseguests WALK to where they stand (2 game minutes a room), so the house is read after two player messages (ten game minutes), well before production calls the circle
Given("tour: several played premieres with everyone inside a few game minutes", function () { many = [2, 4, 6, 8, 10, 12].map((seed) => { const x = open(seed, true); everyoneIn(x); x.noteMessage({ messageId: "w1" }); x.noteMessage({ messageId: "w2" }); return x; }); });
Then("tour: most houseguests stand in the common area and only a bounded few are elsewhere", function () {
  let out = 0, all = 0;
  for (const x of many) for (const [id, room] of (x as unknown as { presence: Map<string, string> }).presence) { if (id === "player") continue; all++; if (!isCommonArea(room as never)) out++; }
  assert.ok(out / all < 0.5, "most are in the common area");
  assert.ok(out > 0, "a few wander");
});
Given("tour: a played premiere with the player inside", function () { s = open(7, true); walkedIn(s); });
Then("tour: the first entry into a room hands over a card once and a second entry does not", function () {
  s.movePlayer("kitchen");
  assert.equal(s.whereabouts()!.roomCard?.room, "kitchen");
  s.noteMessage({ messageId: "m2" });
  s.movePlayer("living-room");
  s.noteMessage({ messageId: "m3" });
  s.movePlayer("kitchen");
  assert.equal(s.whereabouts()!.roomCard, undefined);
});
Given("tour: a played premiere run through the tour and the bed rush", function () {
  s = open(11, true);
  for (let i = 0; i < 80 && pe(s).stage !== "done"; i++) { step(s); assert.equal(liveOf(s).beds?.claims.length ?? 0, 0); }
  for (let i = 0; i < 12 && !liveOf(s).bedRush?.done && !liveOf(s).bedRush?.windowEnded; i++) step(s);
  (s as unknown as { bedThePlayer(): void }).bedThePlayer();
});
Then("tour: no bed is claimed on the tour and sixteen distinct beds end owned", function () {
  const owners = Object.values(liveOf(s).beds!.owner);
  assert.equal(owners.length, 16);
  assert.equal(new Set(owners).size, 16);
});
Given("tour: a played premiere with the tour off", function () { s = open(7, false); });
Then("tour: the player is held through the entrances and no tour record is saved", function () {
  assert.equal(liveOf(s).houseTour, undefined);
  for (let i = 0; i < 20 && pe(s).stage === "entrances"; i++) {
    const before = s.whereabouts()!.room;
    s.movePlayer("kitchen");
    assert.equal(s.whereabouts()!.room, before);
    step(s);
  }
  assert.equal(pe(s).stage, "toast");
});

// ORW-1568: every engine move of a houseguest on the tour, logged with the room it left and the game minute (the jump this replaced would show as a move between rooms that are not next door).
let walked: Array<{ id: string; from: string; to: string; source: string; minute: number }> = [];
Given("tour: a played premiere run on the game clock until the circle is called", function () {
  s = open(7, true, false);
  const a = s as unknown as { presence: Map<string, string>; engineMoveNpc(id: string, to: string, cause: { source: string }, opts?: unknown): boolean };
  const real = a.engineMoveNpc.bind(a);
  walked = [];
  a.engineMoveNpc = (id, to, cause, opts) => {
    const from = a.presence.get(id)!;
    const ok = real(id, to, cause, opts);
    if (ok && from !== to) walked.push({ id, from, to, source: cause.source, minute: Math.round((s.inGameAbsHour() ?? 0) * 60) });
    return ok;
  };
  for (let i = 1; i < 60 && pe(s).stage === "entrances"; i++) s.noteMessage({ messageId: `g${i}` });
});
Then("tour: every houseguest move on the tour is one room along the floor plan, at most one room per walking step of game time", function () {
  const tour = walked.filter((m) => m.source === "tour");
  assert.ok(tour.length > 0, "the houseguests walk on the tour");
  for (const m of tour) assert.ok(areAdjacent(m.from as Room, m.to as Room), `${m.from} -> ${m.to} is one room on the floor plan`);
  const ids = [...new Set(tour.map((m) => m.id))];
  for (const id of ids) {
    const mins = tour.filter((m) => m.id === id).map((m) => m.minute);
    const distinct = [...new Set(mins)].sort((x, y) => x - y);
    for (let i = 1; i < distinct.length; i++) assert.ok(mins.filter((m) => m === distinct[i]).length <= Math.floor((distinct[i]! - distinct[i - 1]!) / WALK_MINUTES_PER_ROOM), "no faster than the walking time");
  }
});
Then("tour: a houseguest who walks in stands in the living room first", function () {
  const doors = walked.filter((m) => m.source === "tour-arrival");
  assert.ok(doors.length > 0, "somebody walked in through the door during the tour");
  for (const m of doors) assert.equal(m.to, "living-room");
});
