import { describe, it, expect, afterEach, vi } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";

/** ORW-831: every recap names, in one log line, the event type and id of each "your day" and digest line, so a playtest can trace a leak. Ids and type names only: never text, never a hidden event. Roles only. */
afterEach(() => { GameSessionAdapter.setTimeOfDayEnabled(null); vi.restoreAllMocks(); });

describe("ORW-831 recap source log", () => {
  it("logs the type#id of each yourDay line and the kind#ids of each digest line, and none of their words", () => {
    GameSessionAdapter.setTimeOfDayEnabled(true);
    const s = new GameSessionRegistry().sandboxFor("recap-src").session as any;
    s.createCharacter({ playerName: "P", seed: 6 });
    s.live.playedGame = true;
    const pid = s.getGameState().player.id;
    const mk = (id: string, type: string, content: string, hidden = false) => ({ id, ts: 9000 + Number(id.replace(/\D/g, "")), type, initiator: pid, witnessSet: [pid], hidden, content });
    const orig = s.record;
    const extra = [mk("x1", "interaction", "WORDS-ONE-MARKER"), mk("x2", "gossip", "WORDS-TWO-MARKER"), mk("x3", "interaction", "WORDS-HIDDEN-MARKER", true)];
    s.setRecordProviders({ events: () => [...orig.events(), ...extra], hidden: orig.hidden });
    const info = vi.spyOn(console, "info").mockImplementation(() => {});
    s.turnIn();
    const lines = info.mock.calls.map((c) => String(c[0])).filter((l) => l.startsWith("[recap-source]"));
    expect(lines.length).toBe(1);
    expect(lines[0]).toMatch(/yourDay=\[.*interaction#x1.*\]/);
    expect(lines[0]).not.toContain("x2"); // gossip never rides
    expect(lines[0]).not.toContain("x3"); // hidden never rides
    expect(lines[0]).not.toMatch(/MARKER/);
  });
});
