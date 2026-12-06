import { describe, it, expect } from "vitest";
import { whereaboutsAnswer, secretAskAnswer } from "../../src/engine/askAnswer";
import type { DisclosureInput } from "../../src/engine/disclosure";

type R = "yard" | "kitchen" | "bedroom";
const ROOMS: R[] = ["kitchen", "bedroom"];
const candid = { candor: 1, affinityToPlayer: 0.5, affinityToSubject: 0.5 };
const protective = { candor: 0, affinityToPlayer: 0, affinityToSubject: 1 };

describe("ORW-1293 acceptance 1: a whereabouts ask is answered by the engine from the holder's own record", () => {
  it("a houseguest who saw the subject go to the yard answers the yard", () => {
    const a = whereaboutsAnswer<R>({ sighting: { room: "yard", heading: true }, sheet: candid, roll: 0.5, misleadRooms: ROOMS, roomRoll: 0.1 });
    expect(a).toEqual({ kind: "room", mode: "honest", room: "yard", heading: true });
  });
  it("a houseguest who saw nothing has no idea, and never invents a room (even a protective one)", () => {
    for (const sheet of [candid, protective]) {
      for (const roll of [0, 0.3, 0.99]) expect(whereaboutsAnswer<R>({ sheet, roll, misleadRooms: ROOMS, roomRoll: 0.4 })).toEqual({ kind: "no-idea", mode: "honest" });
    }
  });
  it("a houseguest whose aims protect the subject lies with a flag, naming a room from the pool and never the true one", () => {
    const a = whereaboutsAnswer<R>({ sighting: { room: "yard" }, sheet: protective, roll: 0, misleadRooms: ROOMS, roomRoll: 0.7 });
    expect(a.kind).toBe("room");
    if (a.kind === "room" && a.mode === "lie") { expect(a.flagged).toBe(true); expect(ROOMS).toContain(a.room); expect(a.room).not.toBe("yard"); } else throw new Error("expected a lie");
  });
  it("a wary houseguest who does not warm to the player dodges and gives nothing away", () => {
    const wary = { candor: 0, affinityToPlayer: 0, affinityToSubject: 0 };
    expect(whereaboutsAnswer<R>({ sighting: { room: "yard" }, sheet: wary, roll: 0.01, misleadRooms: ROOMS, roomRoll: 0 })).toEqual({ kind: "dodge", mode: "cover" });
  });
  it("is deterministic in its rolls", () => {
    const i = { sighting: { room: "yard" as R }, sheet: protective, roll: 0.2, misleadRooms: ROOMS, roomRoll: 0.6 };
    expect(whereaboutsAnswer<R>(i)).toEqual(whereaboutsAnswer<R>(i));
  });
});

const base: Omit<DisclosureInput, "roll"> = { motive: 0.9, holderTrustsListener: 0.9, listenerTrustsHolder: 0.9, risk: 0.2, audience: 0, leakiness: 0, cunning: 0, rattled: 0, pressure: 0.5 };

describe("ORW-1293 acceptance 2: an ask about a secret never returns a secret the holder does not know", () => {
  it("a holder who does not know the fact has no idea and the answer carries no fact id", () => {
    for (const roll of [0, 0.5, 0.99]) {
      const a = secretAskAnswer({ factId: "fact-1", holds: new Set(["fact-2"]), disclosure: { ...base, roll } });
      expect(a).toEqual({ kind: "no-idea", mode: "honest" });
      expect(JSON.stringify(a)).not.toContain("fact-1");
    }
  });
  it("a holder who knows it and has reason to tell gives it, honestly when their guile is low", () => {
    const a = secretAskAnswer({ factId: "fact-1", holds: new Set(["fact-1"]), disclosure: { ...base, roll: 0 } });
    expect(a).toEqual({ kind: "gives", mode: "honest", factId: "fact-1", slipped: false });
  });
  it("a cunning holder spins or lies, and the mode says which", () => {
    const spun = secretAskAnswer({ factId: "f", holds: new Set(["f"]), disclosure: { ...base, cunning: 0.6, roll: 0 } });
    const lied = secretAskAnswer({ factId: "f", holds: new Set(["f"]), disclosure: { ...base, cunning: 0.9, roll: 0 } });
    expect(spun).toMatchObject({ kind: "gives", mode: "softened" });
    expect(lied).toMatchObject({ kind: "gives", mode: "lie" });
  });
  it("a risky fact asked of a near-stranger is withheld with a cover, carrying no fact id", () => {
    const a = secretAskAnswer({ factId: "f", holds: new Set(["f"]), disclosure: { ...base, risk: 1, holderTrustsListener: 0.1, roll: 0.99 } });
    expect(a).toEqual({ kind: "withholds", mode: "cover" });
  });
});
