import type { EngineOwnership } from "../adapters/engine/EngineOwnership";
import type { EngineSwitchOps } from "../adapters/mcp/HttpMcpServer";

/**
 * ORW-1475: the engine's side of an in-place update. The update switch (deploy/orwell_switch.py) drives two engines over one data dir:
 *
 *   old engine   POST /ops/quiesce   close intake, let running calls finish, flush their saves, stop owning
 *   new engine   POST /ops/catchup   (any time before; repeatable) bring every game up to the newest save, read only
 *   new engine   POST /ops/adopt     one last catch-up, then take ownership
 *
 * Exactly one engine writes a game at a time: the owner record names it (EngineOwnership), every save checks the record first, and the
 * HTTP layer refuses game calls from a process that is not the recorded owner. This module only orders the steps; it holds no game logic.
 */
/** The slice of the runtime the hand-over needs (structural, so this module never imports the runtime it is re-exported from). */
export interface HandoverRuntime {
  ownership: EngineOwnership | undefined;
  registry: { usernames(): string[]; loadedVersionOf(user: string): number | undefined };
  catchUp(): { reloaded: string[]; warmed: string[]; dropped: string[] };
  flushSavesAsync(timeoutMs?: number): Promise<void>;
}

export interface HandoverDeps {
  runtime: HandoverRuntime;
  /** Resolve when no request or queued job is running, or after `ms` (the HTTP server's drainInflight). */
  drain: (ms: number) => Promise<void>;
  /** How long the old engine waits for running calls (ms). A call is milliseconds of engine work; a model call is the FE's, not the engine's. */
  drainMs?: number;
  flushMs?: number;
  /** Seam for the tests. */
  now?: () => number;
}

export function createEngineSwitchOps(deps: HandoverDeps): EngineSwitchOps {
  const { runtime } = deps;
  const own = runtime.ownership;
  if (!own) throw new Error("hand-over needs an engine started in a slot (ORWELL_ENGINE_SLOT)");
  const drainMs = deps.drainMs ?? 5000;
  const flushMs = deps.flushMs ?? 6000;
  const now = deps.now ?? ((): number => Date.now());
  const state = (): Record<string, unknown> => {
    const rec = own.read();
    const users = runtime.registry.usernames();
    return {
      slot: own.id,
      owner: rec?.id ?? null,
      epoch: rec?.epoch ?? 0,
      isOwner: own.isOwner(),
      admits: own.admits(),
      quiesced: own.isQuiesced(),
      residentGames: users.length,
      loadedVersions: users.map((u) => runtime.registry.loadedVersionOf(u) ?? 0), // versions only, never user ids
    };
  };
  return {
    state,
    async quiesce() {
      const t0 = now();
      if (!own.isOwner()) return { ok: false, reason: "not the owner", ...state() };
      own.closeIntake();                 // 1. new calls get "retry shortly"
      await deps.drain(drainMs);         // 2. running and queued calls finish and save (the owner check ignores the intake flag)
      await runtime.flushSavesAsync(flushMs);
      own.quiesce();                     // 3. from here this engine's writes are refused
      return { ok: true, ms: now() - t0, ...state() };
    },
    async resume() {
      const ok = own.resume();
      return { ok, ...state() };
    },
    async catchUp() {
      const t0 = now();
      const r = runtime.catchUp();
      return { ok: true, ms: now() - t0, reloaded: r.reloaded.length, warmed: r.warmed.length, dropped: r.dropped.length, ...state() };
    },
    async adopt() {
      const t0 = now();
      if (own.isOwner()) return { ok: true, already: true, ...state() };
      const r = runtime.catchUp();       // the old engine has flushed: this load is the final one
      const rec = own.adopt();
      return { ok: true, ms: now() - t0, epoch: rec.epoch, reloaded: r.reloaded.length, warmed: r.warmed.length, ...state() };
    },
  };
}
