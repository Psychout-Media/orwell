import { describe, it, expect } from "vitest";
import { playedGame } from "../support/playedGame";
import { PLAYER } from "../../src/domain/ids";

/**
 * ORW-931 (Fable W2-7), REAL PATH on a constructed state (ORW-1424): the nightly's seed scan for "a claim the player already heard comes back" lost its moment, and a scan is the wrong shape anyway.
 * A few real messages are played (a real sandbox, the real Orchestrator), then two living houseguests tell the player the same thing through the adapter's own telling door (`tellToPlayer`, the one
 * the narrator's view uses). The rule: the same speaker never re-tells it (nothing new logged); another houseguest's telling is logged and carries `alreadyHeard` (voiced as confirming, never as news).
 * Roles only.
 */
type Claim = { id: string; speaker: string; listener: string; kind: string; subject: string; object?: string };
type Tell = (i: { speaker: string; listener: string; kind: string; subject: string; object?: string; isTrue: boolean; intent: string }) => { mark: { alreadyHeard?: true } } | undefined;
type Peek = { livingIds(): string[]; live?: { claims?: { items: Claim[] } }; tellToPlayer: Tell };

describe("ORW-931 REAL PATH: what the player was already told never comes back as news", () => {
  it("a claim the player already heard comes back only from another houseguest, and the narrator is told it is not news", () => {
    const g = playedGame({ seed: 1, user: "t931-1" });
    for (let i = 0; i < 6; i++) g.turn();
    const s = g.s as unknown as Peek;
    const [a, b, x] = s.livingIds().filter((id) => id !== PLAYER);
    const say = (speaker: string) => s.tellToPlayer({ speaker, listener: PLAYER, kind: "talking-about", subject: x!, object: PLAYER, isTrue: true, intent: "warn" });
    const logged = (): number => (s.live?.claims?.items ?? []).filter((c) => c.listener === PLAYER && c.kind === "talking-about" && c.subject === x).length;
    const first = say(a!);
    expect(first, "the first telling is told").toBeDefined();
    expect(first!.mark.alreadyHeard, "the first telling is news").toBeUndefined();
    expect(logged()).toBe(1);
    expect(say(a!), "the same speaker re-telling the player the same thing").toBeUndefined();
    expect(logged()).toBe(1);
    const second = say(b!);
    expect(second, "another houseguest saying it is told").toBeDefined();
    expect(second!.mark.alreadyHeard, "and marked as not news").toBe(true);
    expect(logged()).toBe(2);
  }, 60_000);
});
