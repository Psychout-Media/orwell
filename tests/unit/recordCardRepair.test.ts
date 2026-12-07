import { describe, it, expect } from "vitest";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { composeRuntime } from "../../src/composition/runtime";
import { FileSaveStore } from "../../src/adapters/engine/FileSaveStore";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { McpServer } from "../../src/adapters/mcp/McpServer";
import { FakeClock } from "../../src/adapters/time/FakeClock";

/** ORW-1490 part 2: the repair of a dealt season's public card text. Nothing it replaces is lost. */
function setup() {
  const store = new FileSaveStore(mkdtempSync(join(tmpdir(), "orwell-1490-")));
  const runtime = composeRuntime({ saveStore: store, clock: new FakeClock() });
  const sb = runtime.registry.sandboxFor("u");
  sb.session.createCharacter({ playerName: "Player One", seed: 7 });
  const npc = () => sb.session.snapshot().house!.npcs[0]!;
  return { runtime, sb, id: npc().id, npc, store };
}
const copy = <T>(v: T): T => JSON.parse(JSON.stringify(v)) as T;

describe("recordCardRepair", () => {
  it("replaces only the named fields, keeps every replaced value, and survives a restart", () => {
    const { sb, id, npc, store } = setup();
    const before = copy(npc());
    const bio = `${before.character.biography} Mended.`;
    const r = sb.session.recordCardRepair({ houseguestId: id, repairs: [{ field: "biography", rule: "story-age", value: bio }] });
    expect(r).toMatchObject({ accepted: true, fields: ["biography"], refused: [] });
    const after = copy(npc());
    expect(after.character.biography).toBe(bio);
    after.character.biography = before.character.biography;
    expect(after).toEqual(before); // identity, voice, soul and hidden elements untouched
    const durable = store.loadLatest("u")!;
    expect(durable.cardRepairs).toEqual([{ houseguestId: id, field: "biography", rule: "story-age", before: before.character.biography }]);
    const restored = new GameSessionAdapter();
    restored.restore(durable);
    expect(restored.snapshot().cardRepairs).toEqual(durable.cardRepairs);
    expect(restored.snapshot().house!.npcs[0]!.character.biography).toBe(bio);
  });

  it("is idempotent: the same repair again changes and records nothing", () => {
    const { sb, id, npc } = setup();
    const req = { houseguestId: id, repairs: [{ field: "biography" as const, rule: "story-age", value: `${npc().character.biography} Mended.` }] };
    sb.session.recordCardRepair(req);
    expect(sb.session.recordCardRepair(req)).toMatchObject({ accepted: true, fields: [] });
    expect(sb.session.snapshot().cardRepairs).toHaveLength(1);
  });

  it("clears only the optional signature line, never a field the card needs", () => {
    const { sb, id, npc } = setup();
    sb.session.recordLookExtras({ houseguestId: id, lookSignature: "a plain black beanie" });
    const r = sb.session.recordCardRepair({ houseguestId: id, repairs: [
      { field: "lookSignature", rule: "signature-not-worn", clear: true },
      { field: "biography", rule: "x", clear: true },
      { field: "heightBuild", rule: "x", clear: true },
    ] });
    expect(r.fields).toEqual(["lookSignature"]);
    expect(r.refused).toEqual(["biography", "heightBuild"]);
    expect(npc().character.physicalCharacteristics!.lookSignature).toBeUndefined();
    expect(npc().character.biography).toBeTruthy();
    expect(sb.session.snapshot().cardRepairs![0]!.before).toBe("a plain black beanie");
  });

  it("refuses identity fields, a thinned biography, the player's name and an unknown houseguest", () => {
    const { sb, id, npc } = setup();
    const before = copy(npc());
    const r = sb.session.recordCardRepair({ houseguestId: id, repairs: [
      { field: "name" as never, rule: "x", value: "Someone Else" },
      { field: "age" as never, rule: "x", value: "44" },
      { field: "biography", rule: "x", value: "Short." },
      { field: "identityConcept", rule: "x", value: "The one who watches Player One all day." },
    ] });
    expect(r).toMatchObject({ accepted: true, fields: [], refused: ["name", "age", "biography", "identityConcept"] });
    expect(copy(npc())).toEqual(before);
    expect(sb.session.recordCardRepair({ houseguestId: "npc:999", repairs: [] })).toMatchObject({ accepted: false, reason: "unknown-houseguest" });
    expect(sb.session.recordCardRepair({ houseguestId: id, repairs: [] })).toMatchObject({ accepted: true, fields: [] });
  });

  it("reports the trait contradictions it will not rewrite, as codes", () => {
    const { sb, id } = setup();
    const r = sb.session.recordCardRepair({ houseguestId: id, repairs: [] });
    expect(Array.isArray(r.traitCodes)).toBe(true);
    for (const c of r.traitCodes) expect(c).toMatch(/^trait-/);
  });

  it("a new season starts with an empty record", () => {
    const { runtime, sb, id, npc } = setup();
    sb.session.recordCardRepair({ houseguestId: id, repairs: [{ field: "biography", rule: "story-age", value: `${npc().character.biography} Mended.` }] });
    sb.session.createCharacter({ playerName: "Player One", seed: 8, confirmRestart: true });
    expect(runtime.registry.sandboxFor("u").session.snapshot().cardRepairs).toBeUndefined();
  });

  it("dispatches through McpServer.callTool, and refuses a malformed call", async () => {
    const { sb, id } = setup();
    const mcp = new McpServer("player", { player: sb.player, admin: sb.admin, summary: sb.summary, commands: sb.commands, session: sb.session });
    await expect(mcp.callTool("recordCardRepair", { houseguestId: id, repairs: [] })).resolves.toMatchObject({ accepted: true });
    await expect(mcp.callTool("recordCardRepair", { houseguestId: id })).rejects.toThrow();
  });
});
