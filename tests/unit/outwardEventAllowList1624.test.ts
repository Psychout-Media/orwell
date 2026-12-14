import { describe, it, expect } from "vitest";
import { PLAYER, npc } from "../../src/domain/ids";
import type { GameEvent } from "../../src/domain/event";
import { GameSessionRegistry } from "../../src/composition/registry";
import { buildEngineCore } from "../../src/composition/engineRoot";
import { VisibleStateService, OUTWARD_EVENT_KEYS } from "../../src/services/VisibleStateService";

/**
 * ORW-1624 (the Vault wall): the event projection that leaves for the player is an ALLOW-LIST. Every engine-only field an event can carry stays inside whatever the event type, and the outward
 * id is an opaque digest, so the gaps the hidden events leave in the numbering cannot be counted. Roles only.
 */
const TYPES = ["conversation", "confessional", "competition", "surfacing", "house-event", "strategy", "conflict", "bonding", "alliance", "ceremony", "comp-elimination", "toast-speech"];

function loaded(type: string, n: number): GameEvent {
  return {
    id: `roomlife:slot|npc:3|${n}`, ts: n, type, initiator: npc(3), witnessSet: [PLAYER, npc(3)], hidden: false, content: `a scene with ${npc(3)} and ${npc(4)}`,
    interactionKind: "alliance", sceneParties: [PLAYER, npc(3)], compRound: true, baseContent: `raw ${npc(3)} line`, reveal: true,
    feud: "blowup", houseLife: { action: "chat", place: "kitchen", manner: "warm", truthful: false, stretch: 4 }, seenBy: [npc(5)],
  } as unknown as GameEvent;
}

describe("the outward event is an allow-list (ORW-1624)", () => {
  const core = buildEngineCore();
  TYPES.forEach((t, i) => {
    core.events.record(loaded(t, i * 2));
    core.events.record({ id: `hidden:${i}`, ts: i * 2 + 1, type: "conversation", initiator: npc(5), witnessSet: [npc(5), npc(6)], hidden: true, content: "an off-screen scene" }); // the odd numbers belong to events the player was not shown
  });
  const vss = new VisibleStateService(core.events, core.knowledge);
  vss.setIdSalt(() => "salt");
  const state = vss.getVisibleStateFor(PLAYER).visibleEvents;
  const delta = vss.visibleEventsSince(PLAYER, 0);

  for (const [label, events] of [["the visible state", state], ["the delta tail", delta]] as const) {
    it(`${label}: every event of every type carries only the allow-listed keys`, () => {
      expect(events.length).toBe(TYPES.length);
      for (const e of events) expect(Object.keys(e).sort(), `${e.type}`).toEqual(["content", "hidden", "id", "initiator", "ts", "type", "witnessSet"]); // the seven safe keys, spelled out so widening the constant cannot turn this green
      expect([...OUTWARD_EVENT_KEYS].sort()).toEqual(["content", "hidden", "id", "initiator", "ts", "type", "witnessSet"]);
    });
    it(`${label}: no outward id carries the event count, and none shows the gaps`, () => {
      for (const e of events) expect(e.id).toMatch(/^ev:[0-9a-f]{16}$/);
      expect(new Set(events.map((e) => e.id)).size).toBe(events.length);
      expect(events.map((e) => e.ts), "ts is the place among the shown events, with no gap for the hidden ones").toEqual(events.map((_, i) => i));
    });
  }

  it("the digest is stable for a game and differs between games", () => {
    const again = new VisibleStateService(core.events, core.knowledge);
    again.setIdSalt(() => "salt");
    expect(again.getVisibleStateFor(PLAYER).visibleEvents.map((e) => e.id)).toEqual(state.map((e) => e.id));
    again.setIdSalt(() => "other");
    expect(again.getVisibleStateFor(PLAYER).visibleEvents[0]!.id).not.toBe(state[0]!.id);
  });

  it("ts is the event's place among those the player was shown, never the engine's count (a record minted at ts 212 and one at 230 would say 17 events were hidden)", () => {
    const c = buildEngineCore();
    const rec = (id: string, ts: number, witnessed: boolean) => c.events.record({ id, ts, type: "house-event", initiator: npc(1), witnessSet: witnessed ? [PLAYER, npc(1)] : [npc(1), npc(2)], hidden: !witnessed, content: id });
    rec("season:1", 212, true);
    for (let i = 0; i < 17; i++) rec(`hidden:${i}`, 213 + i, false);
    rec("season:2", 230, true);
    const v = new VisibleStateService(c.events, c.knowledge);
    v.setIdSalt(() => "s");
    expect(v.getVisibleStateFor(PLAYER).visibleEvents.map((e) => e.ts)).toEqual([0, 1]);
    expect(v.visibleEventsSince(PLAYER, 0).map((e) => e.ts)).toEqual([0, 1]);
    expect(v.visibleEventsSince(PLAYER, 5).map((e) => e.ts), "the tail keeps the rank the full list gave it").toEqual([1]);
  });

  it("a projected fact carries opaque id, factId and sourceEventId, and a tool handed the opaque id finds the real one", () => {
    const c = buildEngineCore();
    c.knowledge.seedBelief(PLAYER, { content: "a thing", factId: "roomlife:slot|npc:3|57" }, "witnessed");
    const v = new VisibleStateService(c.events, c.knowledge);
    v.setIdSalt(() => "s");
    const [k] = v.getVisibleStateFor(PLAYER).knowledge;
    expect(k!.id).toMatch(/^ev:[0-9a-f]{16}$/);
    expect(k!.factId).toMatch(/^ev:[0-9a-f]{16}$/);
    expect(JSON.stringify(k)).not.toContain("57");
    expect(v.resolveOpaqueId(k!.factId!, PLAYER)).toBe("roomlife:slot|npc:3|57");
    const fresh = new VisibleStateService(c.events, c.knowledge); // a restart: nothing mapped yet
    fresh.setIdSalt(() => "s");
    expect(fresh.resolveOpaqueId(k!.factId!, PLAYER)).toBe("roomlife:slot|npc:3|57");
    expect(fresh.resolveOpaqueId("roomlife:raw|npc:1|3", PLAYER), "an engine id passes through").toBe("roomlife:raw|npc:1|3");
  });

  it("ORW-1629: a sourceEventId crosses opaque and resolves back, and an unknown opaque id does not re-project the knowledge on every call", () => {
    const c = buildEngineCore();
    c.knowledge.seedBelief(PLAYER, { content: "a thing", factId: "roomlife:slot|npc:3|57", sourceEventId: "roomlife:slot|npc:3|58" } as never, "witnessed");
    const v = new VisibleStateService(c.events, c.knowledge);
    v.setIdSalt(() => "s");
    const [k] = v.getVisibleStateFor(PLAYER).knowledge;
    expect(k!.sourceEventId).toMatch(/^ev:[0-9a-f]{16}$/);
    expect(JSON.stringify(k)).not.toContain("58");
    expect(v.resolveOpaqueId(k!.sourceEventId!, PLAYER)).toBe("roomlife:slot|npc:3|58");
    let projections = 0;
    const real = v.getVisibleStateFor.bind(v);
    v.getVisibleStateFor = ((e: never) => { projections++; return real(e); }) as typeof v.getVisibleStateFor;
    const bogus = "ev:0000000000000000";
    for (let i = 0; i < 5; i++) expect(v.resolveOpaqueId(bogus, PLAYER)).toBe(bogus);
    for (let i = 0; i < 20; i++) expect(v.resolveOpaqueId(`ev:${String(i).padStart(16, "1")}`, PLAYER)).toBe(`ev:${String(i).padStart(16, "1")}`); // twenty DIFFERENT made-up ids
    expect(projections, "one rebuild for the first miss; neither a repeated nor a different bad id scans again within the second").toBe(1);
  });

  it("the salt is random per game, saved in the snapshot and restored; it is not derived from the seed a player can choose", () => {
    const fixed = process.env["ORWELL_TEST_EVENT_SALT"]; delete process.env["ORWELL_TEST_EVENT_SALT"]; // the real source: random bytes (the suite fixes one)
    try {
    const a = new GameSessionRegistry().sandboxFor("salt-a").session as unknown as { createCharacter(r: object): unknown; eventIdSalt(): string; snapshot(): { eventSalt?: string } };
    const b = new GameSessionRegistry().sandboxFor("salt-b").session as unknown as typeof a;
    a.createCharacter({ playerName: "The Player", seed: 7 });
    b.createCharacter({ playerName: "The Player", seed: 7 });
    expect(a.eventIdSalt()).toMatch(/^[0-9a-f]{32}$/);
    expect(a.eventIdSalt(), "the same seed, a different salt").not.toBe(b.eventIdSalt());
    expect(a.snapshot().eventSalt).toBe(a.eventIdSalt());
    } finally { if (fixed !== undefined) process.env["ORWELL_TEST_EVENT_SALT"] = fixed; }
  });

  it("a fact's pathway crosses as its kind: an overheard scene's own id (its type and the event count) never does; a teller stays", () => {
    const c = buildEngineCore();
    c.knowledge.seedBelief(PLAYER, { content: "heard it", factId: "f1" }, "overheard:offscreen:alliance:57:123456");
    c.knowledge.seedBelief(PLAYER, { content: "was told", factId: "f2" }, `told-by:${npc(3)}`);
    c.knowledge.seedBelief(PLAYER, { content: "saw it", factId: "f3" }, "witnessed");
    const v = new VisibleStateService(c.events, c.knowledge);
    v.setIdSalt(() => "s");
    const k = v.getVisibleStateFor(PLAYER).knowledge;
    expect(k.map((f) => f.pathway)).toEqual(["overheard", `told-by:${npc(3)}`, "witnessed"]);
    expect(JSON.stringify(k.map((f) => f.pathway))).not.toMatch(/offscreen|alliance|57|123456/);
    expect(k.map((f) => f.ts), "the place among the facts held, with no gap for gossip the player never heard").toEqual([0, 1, 2]);
  });

  it("a suspicion carries a ranked ts and a confidence word, never the raw number", () => {
    const c = buildEngineCore();
    c.knowledge.addSuspicion(PLAYER, { content: "a hunch", subject: npc(2), confidence: 0.37 });
    c.knowledge.addSuspicion(PLAYER, { content: "another", subject: npc(3), confidence: 0.2 });
    const v = new VisibleStateService(c.events, c.knowledge);
    const s = v.suspicionsFor(PLAYER);
    expect(s.length).toBe(2);
    for (const x of s) {
      expect(x.ts).toBe(s.indexOf(x));
      expect("confidence" in x).toBe(false);
      expect(typeof (x as unknown as { confidenceBand: string }).confidenceBand).toBe("string");
    }
  });

  it("the test salt is honoured only under a test runner marker: with each marker absent it is ignored (and said once)", () => {
    const keep = { vitest: process.env["VITEST"], bdd: process.env["ORWELL_BDD_RUNNER"], salt: process.env["ORWELL_TEST_EVENT_SALT"] };
    process.env["ORWELL_TEST_EVENT_SALT"] = "fixed";
    delete process.env["VITEST"]; delete process.env["ORWELL_BDD_RUNNER"];
    try {
      const reg = new GameSessionRegistry().sandboxFor("salt-env").session as unknown as { createCharacter(r: object): unknown; eventIdSalt(): string };
      reg.createCharacter({ playerName: "The Player", seed: 3 });
      expect(reg.eventIdSalt()).not.toBe("fixed");
      process.env["ORWELL_BDD_RUNNER"] = "1"; // the BDD marker alone honours it
      const bdd = new GameSessionRegistry().sandboxFor("salt-env-bdd").session as unknown as { createCharacter(r: object): unknown; eventIdSalt(): string };
      bdd.createCharacter({ playerName: "The Player", seed: 3 });
      expect(bdd.eventIdSalt()).toBe("fixed");
    } finally {
      if (keep.bdd !== undefined) process.env["ORWELL_BDD_RUNNER"] = keep.bdd; else delete process.env["ORWELL_BDD_RUNNER"];
      if (keep.vitest !== undefined) process.env["VITEST"] = keep.vitest;
      if (keep.salt !== undefined) process.env["ORWELL_TEST_EVENT_SALT"] = keep.salt; else delete process.env["ORWELL_TEST_EVENT_SALT"];
    }
  });
});
