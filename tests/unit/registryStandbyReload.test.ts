import { describe, it, expect } from "vitest";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { GameSessionRegistry } from "../../src/composition/registry";
import { FileSaveStore } from "../../src/adapters/engine/FileSaveStore";
import type { UserSaveStore } from "../../src/ports/UserSaveStore";
import type { SessionSnapshot } from "../../src/engine/sessionSnapshot";

/** A store with no version reporting (the optional port method is absent). */
class PlainStore implements UserSaveStore {
  private readonly m = new Map<string, SessionSnapshot>();
  saveFor(u: string, s: SessionSnapshot): void { this.m.set(u, s); }
  hasSave(u: string): boolean { return this.m.has(u); }
  loadLatest(u: string): SessionSnapshot | null { return this.m.get(u) ?? null; }
}

/** ORW-1475: the registry pieces a standby engine uses: reload a game when the owner saved a newer one, drop one, and never write while the gate says not to. */
const dir = (): string => mkdtempSync(join(tmpdir(), "reg-standby-"));

describe("registry: standby reload and the write gate", () => {
  it("reloadIfStale: a game not resident is not built; an unchanged one is not reloaded; a newer save on disk reloads it", () => {
    const d = dir();
    const owner = new GameSessionRegistry(new FileSaveStore(d));
    owner.sandboxFor("p"); owner.saveUser("p");
    const standby = new GameSessionRegistry(new FileSaveStore(d));
    expect(standby.reloadIfStale("p")).toBe(false);          // not resident: nothing to refresh (it is built on first use)
    expect(standby.loadedVersionOf("p")).toBeUndefined();
    standby.sandboxFor("p");
    expect(standby.loadedVersionOf("p")).toBe(1);
    expect(standby.reloadIfStale("p")).toBe(false);          // same version
    owner.saveUser("p");                                     // the owner moves on
    expect(standby.reloadIfStale("p")).toBe(true);
    expect(standby.loadedVersionOf("p")).toBe(2);
  });

  it("a store that cannot report versions never reloads; a fresh game reports version 0", () => {
    const reg = new GameSessionRegistry(new PlainStore());
    reg.sandboxFor("p");
    expect(reg.reloadIfStale("p")).toBe(false);
    expect(new GameSessionRegistry().loadedVersionOf("nobody")).toBeUndefined();
    const fresh = new GameSessionRegistry(new FileSaveStore(dir()));
    fresh.sandboxFor("new");
    expect(fresh.loadedVersionOf("new")).toBe(0);
  });

  it("dropSandbox forgets a resident game without saving it, and says false for one that is not resident", () => {
    const d = dir();
    const reg = new GameSessionRegistry(new FileSaveStore(d));
    reg.sandboxFor("p"); reg.saveUser("p");
    expect(reg.dropSandbox("nobody")).toBe(false);
    expect(reg.dropSandbox("p")).toBe(true);
    expect(reg.usernames()).not.toContain("p");
    expect(reg.dropSandbox("p")).toBe(false);
  });

  it("with the write gate closed, evicting an idle game over the resident cap does not write a save", () => {
    const d = dir();
    const store = new FileSaveStore(d);
    const reg = new GameSessionRegistry(store, { maxResident: 1 });
    reg.sandboxFor("a"); reg.saveUser("a");
    const before = store.latestVersionOf("a");
    reg.setWriteGate(() => false);
    reg.sandboxFor("b");                                      // pushes "a" out of memory
    expect(reg.usernames()).not.toContain("a");
    expect(store.latestVersionOf("a")).toBe(before);          // nothing was written while the gate was closed
    reg.setWriteGate(() => true);
    reg.sandboxFor("a");                                      // back (resident cap 1 evicts "b" and, the gate open, saves it)
    expect(reg.usernames()).not.toContain("b");
    expect(store.latestVersionOf("b")).toBeGreaterThan(0);
  });
});
