import { describe, it, expect } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER } from "../../src/domain/ids";
import { listenerOutcome, meetingPrice } from "../../src/engine/houseMeeting";
import type { EntityId } from "../../src/domain/ids";

/** ORW-57 slice 2: calling the house together costs the caller with the listeners it did not persuade; a persuaded one adds no threat. Player and houseguest callers alike. Roles only. */
type Rel = { edge(a: EntityId, b: EntityId): { trust: number; affinity: number; threat: number } };

function meeting(callerIsPlayer: boolean) {
  const s = new GameSessionRegistry().sandboxFor(`meetprice-${Math.random()}`).session as GameSessionAdapter;
  s.setNpcBeliefsEnabled(true);
  s.createCharacter({ playerName: "The Player", seed: 7 });
  (s as unknown as { live: { playedGame?: boolean } }).live.playedGame = true;
  const rel = (s as unknown as { rel: Rel }).rel;
  const npcs = s.livingIds().filter((id) => id !== PLAYER);
  const caller = callerIsPlayer ? PLAYER : npcs[0]!;
  const accused = npcs[1]!;
  const listeners = npcs.filter((id) => id !== caller && id !== accused);
  listeners.forEach((l, i) => { rel.edge(l, caller).trust = i % 2 ? 0.9 : 0.1; rel.edge(l, accused).trust = i % 2 ? 0.1 : 0.9; rel.edge(l, caller).threat = 0.4; });
  const before = new Map(listeners.map((l) => [l, { ...rel.edge(l, caller) }]));
  const m = s.holdHouseMeeting({ caller, accused, claim: { kind: "lying-about", subject: accused } })!;
  expect(m).toBeDefined();
  const outcome = (l: EntityId) => listenerOutcome(before.get(l)!.trust, i0(l), m.answer!);
  const i0 = (l: EntityId) => (listeners.indexOf(l) % 2 ? 0.1 : 0.9);
  return { m, listeners, before, outcome, now: (l: EntityId) => rel.edge(l, caller) };
}

describe("a house meeting has a price for whoever calls it (ORW-57)", () => {
  for (const [who, isPlayer] of [["the player", true], ["a houseguest", false]] as const) {
    it(`${who} calls: threat rises with the unpersuaded and not with the persuaded`, () => {
      const r = meeting(isPlayer);
      const attending = r.listeners.filter((l) => r.m.attendees.includes(l));
      const unpersuaded = attending.filter((l) => r.outcome(l) !== "holds-harder");
      const persuaded = attending.filter((l) => r.outcome(l) === "holds-harder");
      expect(unpersuaded.length, "the setup leaves someone unpersuaded").toBeGreaterThan(0);
      for (const l of unpersuaded) expect(r.now(l).threat, l).toBeGreaterThan(r.before.get(l)!.threat);
      for (const l of persuaded) expect(r.now(l).threat, l).toBeLessThanOrEqual(r.before.get(l)!.threat);
    });
  }

  it("a peacemaker resents the scene even when persuaded; a hothead respects it", () => {
    expect(meetingPrice("holds-harder", "peacemaker")).toEqual({ affinity: expect.any(Number) });
    expect(meetingPrice("holds-harder", "peacemaker").affinity!).toBeLessThan(0);
    expect(meetingPrice("holds-harder", "hothead").affinity!).toBeGreaterThan(0);
    expect(meetingPrice("holds-harder", "loyalist")).toEqual({});
  });
});
