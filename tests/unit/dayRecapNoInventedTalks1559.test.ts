import { describe, it, expect, afterEach } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { buildSandbox } from "../support/sandbox";
import { PLAYER } from "../../src/domain/ids";

/**
 * ORW-1559 (dev practice week 2026-12-08): the day recap named an alliance the player was in no way part of, with its members, and listed pitches, refusals and a confidence that never happened on screen,
 * with how people felt in brackets. Roles only.
 */
afterEach(() => { delete process.env.ORWELL_TIME_OF_DAY; });
/* eslint-disable @typescript-eslint/no-explicit-any */

describe("an alliance formed by someone who likes the player (the engine's own formation tick)", () => {
  it("offers the player a place without ever recording the forming as something they saw", () => {
    process.env.ORWELL_TIME_OF_DAY = "1";
    const s = new GameSessionRegistry().sandboxFor("orw1559").session as any;
    s.setCampaignsEnabled(true);
    s.createCharacter({ playerName: "The Player", seed: 2026 });
    const ids: string[] = s.snapshot().house.npcs.map((n: any) => n.id);
    const warm = (a: string, b: string): void => { for (const [x, y] of [[a, b], [b, a]]) { const e = s.rel.edge(x, y); e.trust = 0.9; e.affinity = 0.9; e.threat = 0.05; } };
    for (const a of [PLAYER, ...ids.slice(0, 3)]) for (const b of ids.slice(0, 3)) if (a !== b) warm(a, b);
    for (let k = 0; k < 4; k++) s.campaignTick();
    const pitched = s.gameStatus().alliancePitches ?? [];
    expect(pitched.length, "the offer itself still stands").toBeGreaterThan(0);
    const names: string[] = s.alliances.all().map((a: any) => a.name);
    const seen = s.record.events().filter((e: any) => !e.hidden && e.witnessSet.includes(PLAYER) && names.some((n) => e.content.includes(n)));
    expect(seen.map((e: any) => e.content)).toEqual([]);
  });
});

describe("the recap lists only what happened in front of the player", () => {
  it("leaves out unspoken offers, room crossings and placed beliefs, and never says how anyone felt", () => {
    process.env.ORWELL_TIME_OF_DAY = "1";
    const sb = buildSandbox(5);
    const session = new GameSessionAdapter();
    session.setPlayerKnowledgeReader(() => sb.engine.knowledge.knownTo(PLAYER).map((f) => ({ id: f.id, content: f.content, subject: f.subject, factId: f.factId, pathway: f.pathway })));
    session.setRecordProviders({ events: () => sb.engine.events.queryAll(), hidden: () => sb.engine.vault.readHidden() });
    session.createCharacter({ playerName: "The Player", seed: 5 });
    const npc = session.livingIds().filter((id) => id !== PLAYER)[0]!;
    let n = 0;
    const record = (type: string, content: string): void => { sb.engine.events.record({ id: `e-${++n}`, ts: 100 + n, type: type as never, initiator: npc, witnessSet: [PLAYER, npc], hidden: false, content }); };
    record("alliance-pitch", "OFFER-LINE");
    record("alliance-pitch-withdrawn", "REFUSAL-LINE");
    record("house-event", "The player went through the hallway into the bedroom, in plain sight of someone");
    record("house-event", "The player and someone left the backyard together for the kitchen, in plain sight of others");
    record("house-event", "CONTROL-HOUSE-LINE");
    sb.engine.events.record({ id: "season:drop-1", ts: 900, type: "house-event", initiator: npc, witnessSet: [PLAYER, npc], hidden: false, content: "One and Two answer wrong and are out; 8 remain. COLOUR-LINE running on fumes" });
    record("overheard", "(overheard, muffled) SCRAP-EVENT…");
    for (const content of ["Someone confided in you — you came away believing something", "CONTROL-HEARD checked in (warm)", "CONTROL-ASIDE confronted them (angry); they turn the question aside", "(overheard, muffled) SCRAP-FACT…"]) {
      sb.engine.knowledge.seedBelief(npc, { content, factId: `gossip:${content}` }, "witnessed");
      sb.engine.knowledge.surfaceInformationTo(PLAYER, { content }, `told-by:${npc}`);
    }
    const recap = session.turnIn().dailyRecap!;
    const text = JSON.stringify([recap.highlights, recap.surfaced, recap.yourDay ?? []]);
    for (const gone of ["OFFER-LINE", "REFUSAL-LINE", "went through", "together for the", "confided in you", "(warm)", "(angry)", "COLOUR-LINE", "SCRAP-EVENT", "SCRAP-FACT"]) expect(text).not.toContain(gone);
    expect(text).toContain("CONTROL-HOUSE-LINE");
    expect(text).toContain("One and Two answer wrong and are out; 8 remain.");
    expect(text).toContain("CONTROL-HEARD checked in");
  });
});
