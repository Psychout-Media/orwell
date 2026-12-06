import { describe, it, expect } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { buildSystemPrompt } from "../../src/engine/momentPrompts";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";

/**
 * World first, slice S2 (ORW-1247 / TC-2.2): the engine's own moment prompt stops inviting `feltMinutes` when the front end opts the turn in (`worldFirst` on `getMomentPrompt`). Off (absent or false), the
 * prompt is byte-identical to before.
 */
const view = () => new GameSessionAdapter().createCharacter({ playerName: "P", seed: 11 });

describe("moment prompt: feltMinutes under worldFirst", () => {
  it("off: the prompt still invites feltMinutes, and absent equals false byte for byte", () => {
    const v = view();
    const none = buildSystemPrompt("social", v);
    const off = buildSystemPrompt("social", v, undefined, undefined, undefined, undefined, { worldFirst: false });
    expect(none).toContain("feltMinutes");
    expect(off).toBe(none);
  });
  it("on: no feltMinutes anywhere, and the rest of the recordInteraction bullet is intact", () => {
    const v = view();
    const none = buildSystemPrompt("social", v);
    const on = buildSystemPrompt("social", v, undefined, undefined, undefined, undefined, { worldFirst: true });
    expect(on).not.toContain("feltMinutes");
    expect(on).toContain("Use\n    makeDeal when a promise is struck. Bank the consequence, then move on.");
    expect(on).toContain("recordInteraction — log a scene");
    // ORW-1297 slice 3 appends one "the game moves the beats" paragraph under world first; take it out so this still measures only what the feltMinutes strip removed.
    const onWithoutAdvanceLine = on.replace(/\n\nTHE GAME MOVES THE BEATS[\s\S]*?does not apply to you\./, "");
    expect(onWithoutAdvanceLine.length).toBeLessThan(on.length);
    expect(none.length - onWithoutAdvanceLine.length).toBeGreaterThan(100);
  });
  it("through the port: getMomentPrompt({worldFirst:true, snapshotId}) strips it; without the field the prompt is main's", async () => {
    const reg = composeRuntime({ clock: new FakeClock(), seed: 3 }).registry as GameSessionRegistry;
    const mcp = reg.resolver()("player", "wf-mp");
    await mcp.callTool("createCharacter", { playerName: "The Player", seed: 3, archetype: "floater" });
    const plain = (await mcp.callTool("getMomentPrompt", {})) as { systemPrompt: string };
    const on = (await mcp.callTool("getMomentPrompt", { worldFirst: true, snapshotId: "1:m1" })) as { systemPrompt: string };
    expect(plain.systemPrompt).toContain("feltMinutes");
    expect(on.systemPrompt).not.toContain("feltMinutes");
    await expect(Promise.resolve(mcp.callTool("getMomentPrompt", { worldFirst: "yes" }))).rejects.toThrow();
  });
});
