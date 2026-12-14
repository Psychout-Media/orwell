import { composeRuntime, createShutdown, createEngineSwitchOps, DEFAULT_HARD_EXIT_MS, DEFAULT_DRAIN_MS, DEFAULT_FLUSH_MS, tokenPostureLine } from "./composition/runtime";
import { startHttpMcp } from "./adapters/mcp/HttpMcpServer";
import { createEmbeddingsStatusTracker } from "./adapters/embedding/embeddingsStatus";

/**
 * target). Brings up the permissioned MCP server over HTTP; the Orwell
 * front-end connects to it via `ORWELL_ENGINE_MCP_URL`. Port comes from the
 * environment (no secrets here) — `ORWELL_ENGINE_PORT` is the documented engine
 * port (8765, per docs/INSTALL.md); `ORWELL_PORT` is kept as a legacy fallback.
 */
// parseInt + trim guards against stray whitespace or inline-comment fragments that some
// systemd EnvironmentFile parsers pass through (a real crash we hit: Number("8765 # ...") → NaN).
function parsePort(raw: string | undefined, fallback: number): number {
  const n = parseInt((raw ?? "").trim(), 10);
  return n > 0 && n < 65536 ? n : fallback;
}
// ORW-1624: the fixed event salt is a TEST seam. The server entry never runs under a test runner, so it refuses the seam outright (a fixed salt on a server would make the opaque event ids predictable):
// both names are removed before anything is composed, and the refusal is logged once (names only).
for (const seam of ["ORWELL_TEST_EVENT_SALT", "ORWELL_BDD_RUNNER"]) {
  if (process.env[seam] !== undefined) { delete process.env[seam]; console.error(`[orwell] ${seam} is a test seam and is refused by the server (removed)`); }
}
// ORWELL_* are the primary names; BBAI_* are kept as silent deprecated fallbacks so a pre-rename
// .env keeps working.
const port = parsePort(
  process.env["ORWELL_ENGINE_PORT"] ?? process.env["BBAI_ENGINE_PORT"] ??
  process.env["ORWELL_PORT"] ?? process.env["BBAI_PORT"],
  8765,
);
// The live runtime (0031): one long-lived per-user registry (0021) — each authenticated user
// (asserted over the x-orwell-user header) gets an isolated sandbox, recalled from a disk-backed
// save store (0030) so a started game survives an engine restart. The game runs ONLY on the
// player's play-clock (ruling 2026-06-10; real-time purge 2026-07-10): pure turn-driven — the house
// lives between the player's own turns (one bounded off-screen tick per turn) and does NOT exist
// while the player is away. There is NO wall-clock watcher and NO real-world clock: nothing advances
// the game on real time, by design (deleted, not disabled). Data dir from ORWELL_DATA_DIR
// (BBAI_DATA_DIR legacy fallback).
// Semantic recall provider (ADR 0004 / E86a): ORWELL_EMBEDDINGS=fastembed (the deploy
// default — orwell-install.sh writes it and prefetches the pinned model) warms up the real
// local-ONNX provider BEFORE any sandbox exists, committing the whole process to one vector
// space. Any warm-up failure (no model cache + no network, missing native runtime) falls
// back to the deterministic provider for the WHOLE process — recall degrades gracefully,
// the game never breaks, and the next restart may upgrade again. Unset/anything-else keeps
// the deterministic provider (tests, dev).
const embedMode = (process.env["ORWELL_EMBEDDINGS"] ?? "").trim().toLowerCase();
// G1: the embeddings-provider status surfaced on /health (the admin Health & Logs card).
// `provider` is the EFFECTIVE provider right now; `degraded` is true when fastembed was requested
// but the process is (or has fallen) on the deterministic fallback. A STABLE closure over mutable
// state, so the warm-up — which now runs AFTER the server binds (prod incident 2026-06-19), so a
// cold/blocked model can NEVER delay /health — updates what /health reports without re-wiring
// startHttpMcp. The actual warm-up is at the very bottom, after the listen.
//
// PERSIST-5: a boot-time-only snapshot is assigned once, immediately after a successful warm-up, at
// which point the fresh provider's `degraded` is definitionally false (degrade only ever happens on a
// LATER failed `embed()` call, mid-process — a worker crash/timeout, see FastembedEmbedding.degraded).
// A snapshot alone never re-reads that flag, so a mid-process degrade (PERSIST-1's trigger condition)
// was invisible to `/health` forever — an operator would see "fastembed: healthy" even after recall
// had silently fallen back. `createEmbeddingsStatusTracker` (`adapters/embedding/embeddingsStatus.ts`)
// retains the live provider reference so `status()` re-checks its CURRENT `.degraded` flag every call.
const embeddingsTracker = createEmbeddingsStatusTracker();
const embeddingsStatus = embeddingsTracker.status;

// deferResume: bind the HTTP server + warm the embedder FIRST, then resume saved games (at the
// bottom) — so a cold/blocked embedding model can never delay /health, and resumed souls still
// capture the real embedder once it is warm (prod incident 2026-06-19).
const runtime = composeRuntime({ durable: true, deferResume: true });

// Network-edge guardrails (audit E1 / B34). Default to a trusted-loopback single-tenant deploy;
// any of these can be turned on for an exposed / multi-user deployment:
//   ORWELL_ENGINE_HOST      bind address (default 127.0.0.1 — loopback, matching docs/INSTALL.md)
//   ORWELL_ENGINE_TOKEN     shared secret required on every tool route (401 on mismatch)
//   ORWELL_ENGINE_ADMIN_TOKEN  SEPARATE secret demanded on /admin/* (audit E27) — the player
//                           token must not grant God Mode; admin's accepted on player routes
//   ORWELL_ENGINE_MULTIUSER reject a missing x-orwell-user header (400) instead of routing to "default"
const host = process.env["ORWELL_ENGINE_HOST"] ?? process.env["BBAI_ENGINE_HOST"] ?? "127.0.0.1";
const token = process.env["ORWELL_ENGINE_TOKEN"] || process.env["BBAI_ENGINE_TOKEN"] || undefined;
const adminToken = process.env["ORWELL_ENGINE_ADMIN_TOKEN"] || undefined;
const requireUser = /^(1|true|yes|on)$/i.test(process.env["ORWELL_ENGINE_MULTIUSER"] ?? "");
// A user is "known" once they have a live sandbox or a durable save — so an anonymous caller can't
// spray ids to mint unlimited sandboxes (only createCharacter may start a fresh one).
const knownUser = (user: string): boolean => runtime.knownUser(user);

// ORW-1475: an engine started in a slot (ORWELL_ENGINE_SLOT) shares its data dir with the engine it replaces; only the recorded owner serves games, and
// the update switch moves ownership at /ops/* (admin secret). A plain engine has none of this: no gate, no /ops.
const ownership = runtime.ownership;
const switchOps = ownership ? createEngineSwitchOps({ runtime, drain: (ms) => httpServer.drainInflight(ms) }) : undefined;
const httpServer = startHttpMcp({ resolve: runtime.registry.resolver() }, port, { token, adminToken, requireUser, knownUser, embeddingsStatus, timeOfDayStatus: runtime.timeOfDayStatus, warmStatus: runtime.warmStatus, saveStatus: runtime.saveDurability, shuttingDown: runtime.isShuttingDown, ...(ownership ? { engineOwner: ownership, ops: switchOps } : {}) }, host);
// Clean shutdown (no background timers to tear down — the runtime is purely turn-driven). ORW-404: the
// per-save fsync runs in the background, so flush the newest un-synced save of every user (async,
// bounded to 6 s) before exiting. A hard-exit timer (12 s) is armed BEFORE the flush, so a stalled
// disk can never hold the process in the handler; the flush is non-blocking so the timer can fire.
const shutdown = createShutdown({
  // Stop taking NEW tool calls with a clear, retryable answer (503 engine-restarting) instead of closing the
  // listener: the front end waits that answer out, and a request on a kept-alive connection is answered
  // rather than reset. Then let requests already in flight finish (bounded) BEFORE the save flush, so no
  // request can write a newer save after the flush snapshots its work (review of #2732).
  onStart: () => runtime.beginShutdown(),
  drain: () => httpServer.drainInflight(DEFAULT_DRAIN_MS),
  drainMs: DEFAULT_DRAIN_MS,
  pending: () => httpServer.pendingDetail(),
  flush: () => runtime.flushSavesAsync(DEFAULT_FLUSH_MS), // drain (5 s) + flush (6 s) fit inside the hard exit (12 s)
  exit: (code) => process.exit(code),
  hardExitMs: DEFAULT_HARD_EXIT_MS,
});
for (const signal of ["SIGINT", "SIGTERM"] as const) {
  process.on(signal, () => { void shutdown(); });
}
// eslint-disable-next-line no-console
console.log(`Orwell engine MCP server listening on http://${host}:${port}`);
console.log(tokenPostureLine(token, adminToken)); // ORW-241: presence only, never a value

// Warm up the real embedder AFTER /health is already answering (prod incident 2026-06-19): a cold
// cache or a blocked/slow model CDN can NEVER delay boot now. Bounded by ORWELL_EMBED_WARMUP_MS so
// even a stalled download falls through to the deterministic fallback. Saved games are resumed only
// AFTER this, so they still capture fastembed when it is available; on timeout/failure they resume
// on the deterministic fallback. Skipped entirely unless ORWELL_EMBEDDINGS=fastembed.
if (embedMode === "fastembed") {
  const dataDir = process.env["ORWELL_DATA_DIR"] ?? process.env["BBAI_DATA_DIR"] ?? "./.orwell-data";
  const cacheDir = process.env["ORWELL_EMBED_CACHE"] || `${dataDir.replace(/\/$/, "")}/models`;
  const warmupMs = Number(process.env["ORWELL_EMBED_WARMUP_MS"]) || 45000;
  try {
    const { createFastembedEmbedding } = await import("./adapters/embedding/FastembedEmbedding");
    const provider = await Promise.race([
      createFastembedEmbedding({ workerUrl: new URL("./embedWorker.js", import.meta.url), cacheDir }),
      new Promise<never>((_, reject) => {
        const t = setTimeout(
          () => reject(new Error(`fastembed warm-up exceeded ${warmupMs}ms — staying on deterministic recall`)),
          warmupMs,
        );
        if (typeof t.unref === "function") t.unref();
      }),
    ]);
    // A persistent text->vector cache around the worker: a restart re-derives every soul index from the saved notes, which used to mean re-embedding a whole mid-season save
    // (~1500 notes, a minute+ of saturated cores starving /health and turns). Vectors are deterministic derived state, so a restart after the first embeds ~nothing.
    const { withPersistentCache } = await import("./adapters/embedding/FastembedEmbedding");
    const cached = withPersistentCache(provider, dataDir);
    const { setRuntimeEmbedding } = await import("./composition/engineRoot");
    setRuntimeEmbedding(cached);
    // PERSIST-5: wire the live provider so `embeddingsStatus` can re-check `.degraded` on every
    // `/health` call — a warm-up-time crash is caught below (a boot-time snapshot is enough there,
    // since it can never recover), but THIS reference is what catches a degrade that happens LATER,
    // mid-process (a worker timeout/crash while the game is already live).
    embeddingsTracker.setLiveProvider(cached);
    embeddingsTracker.setBootState(
      provider.degraded
        ? { provider: "deterministic", degraded: true } // worker died mid-process — permanent for this run
        : { provider: "fastembed", degraded: false },
    );
    // eslint-disable-next-line no-console
    console.log(`[orwell] semantic recall: fastembed (local ONNX, dim=${provider.dim}, cache=${cacheDir})`);
  } catch (e) {
    embeddingsTracker.setBootState({ provider: "deterministic", degraded: true });
    console.error(
      `[orwell] fastembed warm-up failed (${e instanceof Error ? e.message : String(e)}); ` +
        `semantic recall uses deterministic embeddings this run. ` +
        `Prefetch the model (node dist/embedWorker.js --prefetch --cache-dir ${cacheDir}) and restart to upgrade.`,
    );
  }
}
// Resume saved games now — after warm-up — so resumed souls capture the real embedder when warm.
// (Before this, a request for a saved user still works: the resolver builds their sandbox lazily.)
// ORW-406: warm in the background (yielding per user) and report `warmed` on /health; a request that arrives first builds its own sandbox via the same cached path.
// A save-store enumeration error must never become an unhandled rejection that takes the process down: log it; a request still builds its own sandbox lazily.
void runtime.warmSaved().catch((e: unknown) => {
  console.error(`[orwell] boot warm-up failed (${e instanceof Error ? e.message : String(e)}); saved games load on first request`);
});
