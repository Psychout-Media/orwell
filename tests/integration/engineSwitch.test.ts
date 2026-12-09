// ORW-1475: two engines over ONE data directory (the live one and the new build waiting to take over). Exactly one may write a game at a
// time. The hand-over: old quiesces (running calls finish and save), new adopts (final catch-up, then the owner record changes). These tests
// fail if two engines could ever write one game, or if a call in flight at the switch is cut.
import { describe, it, expect } from "vitest";
import { mkdtempSync, readdirSync, existsSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import type { AddressInfo } from "node:net";
import { composeRuntime } from "../../src/composition/runtime";
import type { Runtime } from "../../src/composition/runtime";
import { createEngineSwitchOps } from "../../src/composition/handover";
import { createHttpMcpServer } from "../../src/adapters/mcp/HttpMcpServer";
import type { DrainableServer } from "../../src/adapters/mcp/HttpMcpServer";
import { FileSaveStore } from "../../src/adapters/engine/FileSaveStore";
import { EngineOwnership, EngineNotOwner } from "../../src/adapters/engine/EngineOwnership";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import type { SessionSnapshot } from "../../src/engine/sessionSnapshot";

const ADMIN = "ops-secret-for-the-test";
const hex = (u: string): string => Buffer.from(u, "utf8").toString("hex");

/** A FileSaveStore that records who wrote which version (the spy the "one writer" assertions read). */
class SpyStore extends FileSaveStore {
  readonly writes: Array<{ engine: string; user: string }> = [];
  constructor(dir: string, private readonly engine: string, ownerGuard?: () => void) { super(dir, ownerGuard ? { ownerGuard } : {}); }
  override saveFor(user: string, snap: SessionSnapshot): void {
    super.saveFor(user, snap); // the guard (if any) throws first: a refused write is never recorded
    this.writes.push({ engine: this.engine, user });
  }
}

interface Eng { id: string; rt: Runtime; store: SpyStore; own: EngineOwnership; server: DrainableServer; base: string }

async function boot(dir: string, id: string, standby: boolean): Promise<Eng> {
  const own = new EngineOwnership({ file: join(dir, ".engine-owner.json"), id, standby });
  const store = new SpyStore(dir, id, () => own.assertOwner());
  const rt = composeRuntime({ saveStore: store, clock: new FakeClock(), ownership: own });
  let server!: DrainableServer;
  const ops = createEngineSwitchOps({ runtime: rt, drain: (ms) => server.drainInflight(ms) });
  server = createHttpMcpServer({ resolve: rt.registry.resolver() }, { adminToken: ADMIN, token: "player-secret", engineOwner: own, ops });
  await new Promise<void>((r) => server.listen(0, "127.0.0.1", () => r()));
  return { id, rt, store, own, server, base: `http://127.0.0.1:${(server.address() as AddressInfo).port}` };
}
const stop = (e: Eng): Promise<void> => new Promise<void>((r) => e.server.close(() => r()));

async function call(e: Eng, user: string, name: string, args: Record<string, unknown> = {}): Promise<{ status: number; body: Record<string, unknown> }> {
  const res = await fetch(`${e.base}/player/call`, { method: "POST", headers: { "content-type": "application/json", "x-orwell-user": user, authorization: "Bearer player-secret" }, body: JSON.stringify({ name, args }) });
  return { status: res.status, body: (await res.json()) as Record<string, unknown> };
}
async function ops(e: Eng, op: string, method = "POST"): Promise<{ status: number; body: Record<string, unknown> }> {
  const res = await fetch(`${e.base}/ops/${op}`, { method, headers: { authorization: `Bearer ${ADMIN}` } });
  return { status: res.status, body: (await res.json()) as Record<string, unknown> };
}
const versions = (dir: string, user: string): number[] =>
  readdirSync(join(dir, hex(user))).map((f) => /^v(\d+)\.json$/.exec(f)).filter((m): m is RegExpExecArray => !!m).map((m) => Number(m[1])).sort((a, b) => a - b);

async function playBeats(e: Eng, user: string, n: number): Promise<void> {
  for (let i = 0; i < n; i++) {
    const r = await call(e, user, "noteMessage", { messageId: `m-${e.id}-${i}-${Math.random()}` });
    expect(r.status, JSON.stringify(r.body)).toBe(200);
  }
}

describe("ORW-1475 EngineOwnership", () => {
  it("a standby engine does not claim; a normal one claims an unowned dir; adopt raises the epoch; quiesce and resume", () => {
    const dir = mkdtempSync(join(tmpdir(), "orw1475-own-"));
    const file = join(dir, "o.json");
    const standby = new EngineOwnership({ file, id: "green", standby: true });
    expect(existsSync(file)).toBe(false);
    expect(standby.isOwner()).toBe(false);
    expect(() => standby.assertOwner()).toThrow(EngineNotOwner);
    const blue = new EngineOwnership({ file, id: "blue", standby: false });
    expect(blue.read()).toMatchObject({ id: "blue", epoch: 1 });
    expect(blue.admits()).toBe(true);
    blue.closeIntake();
    expect(blue.admits()).toBe(false);
    expect(blue.isOwner()).toBe(true);        // closing intake does not stop a running call from saving
    expect(() => blue.assertOwner()).not.toThrow();
    blue.quiesce();
    expect(() => blue.assertOwner()).toThrow(EngineNotOwner);
    expect(blue.resume()).toBe(true);
    expect(blue.admits()).toBe(true);
    standby.adopt();
    expect(standby.read()).toMatchObject({ id: "green", epoch: 2 });
    expect(blue.isOwner()).toBe(false);       // the record on disk decides, not a stale in-memory belief
    expect(() => blue.assertOwner()).toThrow(EngineNotOwner);
    expect(blue.resume()).toBe(false);        // a hand-over that completed cannot be undone by the old engine
  });
});

describe("ORW-1475 the save store refuses a non-owner and never overwrites a version", () => {
  it("a refused write leaves nothing on disk; a version name that already exists is never overwritten", () => {
    const dir = mkdtempSync(join(tmpdir(), "orw1475-save-"));
    const own = new EngineOwnership({ file: join(dir, ".engine-owner.json"), id: "blue", standby: false });
    const store = new FileSaveStore(dir, { ownerGuard: () => own.assertOwner() });
    const rt = composeRuntime({ saveStore: store, clock: new FakeClock(), ownership: own });
    rt.registry.sandboxFor("p");
    rt.registry.saveUser("p");
    expect(versions(dir, "p")).toEqual([1]);
    const snap = store.loadLatest("p")!;
    // a second writer that is MID-SAVE on the next number holds its reservation (`v000002.json.lock`): this store must take the number after it
    writeFileSync(join(dir, hex("p"), "v000002.json.lock"), "");
    store.saveFor("p", snap);
    expect(versions(dir, "p")).toEqual([1, 3]);
    // and a number whose file already exists is never reused
    const other = new FileSaveStore(dir);
    other.saveFor("p", snap);
    store.saveFor("p", snap);
    expect(versions(dir, "p")).toEqual([1, 3, 4, 5]);
    own.quiesce();
    expect(() => store.saveFor("p", snap)).toThrow(EngineNotOwner);
    expect(versions(dir, "p")).toEqual([1, 3, 4, 5]);  // nothing was written
    expect(readdirSync(join(dir, hex("p"))).filter((f) => f.endsWith(".tmp") || (f.endsWith(".lock") && f !== "v000002.json.lock"))).toEqual([]); // no leftover temp or lock from a refused or finished save
  });
});

describe("ORW-1475 hand-over between two engines over one data dir", () => {
  it("only the owner serves and writes; the standby follows the saves; the hand-over loses nothing; the old engine cannot write after it", async () => {
    const dir = mkdtempSync(join(tmpdir(), "orw1475-switch-"));
    const A = await boot(dir, "blue", false);
    const B = await boot(dir, "green", true);
    try {
      expect((await (await fetch(`${B.base}/health`)).json() as { owner: { isOwner: boolean } }).owner.isOwner).toBe(false);
      // A plays
      expect((await call(A, "p1", "createCharacter", { playerName: "P", seed: 7 })).status).toBe(200);
      await playBeats(A, "p1", 4);
      const vA = versions(dir, "p1");
      expect(vA.length).toBeGreaterThan(3);

      // B is a standby: it refuses game calls with a retryable answer and writes nothing
      const refused = await call(B, "p1", "noteMessage", { messageId: "x" });
      expect(refused.status).toBe(503);
      expect(refused.body).toMatchObject({ code: "engine-restarting", retryable: true, reason: "standby" });
      // the refusal closes the connection: behind the update's one port, a kept-alive connection would otherwise stay on the engine that refuses
      const held = await fetch(`${B.base}/player/call`, { method: "POST", headers: { "content-type": "application/json", "x-orwell-user": "p1", authorization: "Bearer player-secret" }, body: JSON.stringify({ name: "noteMessage", args: { messageId: "y" } }) });
      expect([held.status, held.headers.get("connection")]).toEqual([503, "close"]);
      expect(versions(dir, "p1")).toEqual(vA);
      expect(B.store.writes).toEqual([]);

      // B follows: warms the game, then reloads when A saves more
      const c1 = (await ops(B, "catchup")).body;
      expect(c1).toMatchObject({ ok: true, warmed: 1, reloaded: 0 });
      expect(B.rt.registry.loadedVersionOf("p1")).toBe(vA[vA.length - 1]);
      await playBeats(A, "p1", 2);
      const c2 = (await ops(B, "catchup")).body;
      expect(c2).toMatchObject({ ok: true, reloaded: 1 });
      expect(B.rt.registry.loadedVersionOf("p1")).toBe(versions(dir, "p1").slice(-1)[0]);
      const stateA = (await call(A, "p1", "gameStatus")).body.result;

      // the hand-over
      const q = (await ops(A, "quiesce")).body;
      expect(q).toMatchObject({ ok: true, quiesced: true, isOwner: false });
      const handedOver = await call(A, "p1", "noteMessage", { messageId: "late" });
      expect(handedOver.status).toBe(503);           // between quiesce and adopt: retryable, nothing written
      expect(handedOver.body).toMatchObject({ code: "engine-restarting", reason: "handing-over" });
      const lastBlue = versions(dir, "p1").slice(-1)[0]!;
      const ad = (await ops(B, "adopt")).body;
      expect(ad).toMatchObject({ ok: true, isOwner: true });
      expect(ad.epoch).toBe(2);

      // after: B serves exactly what A had; A refuses and cannot write
      expect((await call(B, "p1", "gameStatus")).body.result).toEqual(stateA);
      await playBeats(B, "p1", 3);
      expect((await call(A, "p1", "noteMessage", { messageId: "after" })).status).toBe(503);
      expect(() => A.rt.registry.saveUser("p1")).toThrow(EngineNotOwner);   // even a direct write from inside the old engine
      const all = versions(dir, "p1");
      expect(all).toEqual(Array.from({ length: all.length }, (_, i) => all[0]! + i)); // one linear history: no gaps (retention only trims the oldest)
      expect(all[all.length - 1]).toBe(lastBlue + B.store.writes.length);
      // who wrote what: A wrote every version up to its last, B only after it
      const bWrites = B.store.writes.length;
      expect(bWrites).toBe(all[all.length - 1]! - lastBlue);
      expect(A.store.writes.length).toBe(lastBlue);
      expect(new Set(A.store.writes.map((w) => w.engine))).toEqual(new Set(["blue"]));
    } finally { await stop(A); await stop(B); }
  });

  it("a call running when the switch starts is not cut: it finishes, saves, answers 200; a call that arrives after is refused", async () => {
    const dir = mkdtempSync(join(tmpdir(), "orw1475-inflight-"));
    const own = new EngineOwnership({ file: join(dir, ".engine-owner.json"), id: "blue", standby: false });
    const store = new SpyStore(dir, "blue", () => own.assertOwner());
    const rt = composeRuntime({ saveStore: store, clock: new FakeClock(), ownership: own });
    rt.registry.sandboxFor("p");
    const snap = (rt.registry as unknown as { saveStore: FileSaveStore }).saveStore.loadLatest("p");
    void snap;
    let release!: () => void;
    const gate = new Promise<void>((r) => { release = r; });
    let started!: () => void;
    const startedP = new Promise<void>((r) => { started = r; });
    const slowResolver = (): { callTool: () => Promise<unknown> } => ({
      callTool: async () => { started(); await gate; rt.registry.saveUser("p"); return { done: true }; }, // a turn's engine call that saves at its end
    });
    let server!: DrainableServer;
    const ops2 = createEngineSwitchOps({ runtime: rt, drain: (ms) => server.drainInflight(ms) });
    server = createHttpMcpServer({ resolve: slowResolver as never }, { adminToken: ADMIN, engineOwner: own, ops: ops2, knownUser: () => true });
    await new Promise<void>((r) => server.listen(0, "127.0.0.1", () => r()));
    const base = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
    try {
      const running = fetch(`${base}/player/call`, { method: "POST", headers: { "content-type": "application/json", "x-orwell-user": "p", authorization: `Bearer ${ADMIN}` }, body: JSON.stringify({ name: "slow", args: {} }) });
      await startedP;
      const quiescing = fetch(`${base}/ops/quiesce`, { method: "POST", headers: { authorization: `Bearer ${ADMIN}` } }).then((r) => r.json());
      await new Promise((r) => setTimeout(r, 100));
      const late = await fetch(`${base}/player/call`, { method: "POST", headers: { "content-type": "application/json", "x-orwell-user": "p", authorization: `Bearer ${ADMIN}` }, body: JSON.stringify({ name: "slow", args: {} }) });
      expect(late.status).toBe(503);                   // intake is closed while the running call finishes
      release();
      const r = await running;
      expect(r.status).toBe(200);                      // not cut
      expect(await r.json()).toEqual({ result: { done: true } });
      expect(await quiescing).toMatchObject({ ok: true, quiesced: true });
      expect(store.writes.length).toBe(1);             // its save landed (before the owner stopped owning)
      expect(versions(dir, "p")).toEqual([1]);
    } finally { await new Promise<void>((r) => server.close(() => r())); }
  });

  it("two engines driven at once for one game: every write comes from the one owner, before and after the switch", async () => {
    const dir = mkdtempSync(join(tmpdir(), "orw1475-race-"));
    const A = await boot(dir, "blue", false);
    const B = await boot(dir, "green", true);
    try {
      expect((await call(A, "p", "createCharacter", { playerName: "P", seed: 3 })).status).toBe(200);
      const hammer = async (rounds: number): Promise<void> => {
        for (let i = 0; i < rounds; i++) {
          await Promise.all([
            call(A, "p", "noteMessage", { messageId: `a-${i}-${Math.random()}` }),
            call(B, "p", "noteMessage", { messageId: `b-${i}-${Math.random()}` }),
          ]);
        }
      };
      await hammer(5);
      expect(B.store.writes).toEqual([]);              // the standby wrote nothing while both were driven
      await ops(A, "quiesce");
      await ops(B, "adopt");
      const aBefore = A.store.writes.length;
      await hammer(5);
      expect(A.store.writes.length).toBe(aBefore);     // the old engine wrote nothing after the switch
      expect(B.store.writes.length).toBeGreaterThan(0);
      const all = versions(dir, "p");
      expect(all).toEqual(Array.from({ length: all.length }, (_, i) => all[0]! + i));
      expect(all[all.length - 1]).toBe(A.store.writes.length + B.store.writes.length); // every version is one write by exactly one engine
    } finally { await stop(A); await stop(B); }
  });

  it("/ops needs the admin secret, and a plain engine (no slot) has no /ops and no gate", async () => {
    const dir = mkdtempSync(join(tmpdir(), "orw1475-auth-"));
    const A = await boot(dir, "blue", false);
    try {
      const noAuth = await fetch(`${A.base}/ops/state`);
      expect(noAuth.status).toBe(401);
      const playerTok = await fetch(`${A.base}/ops/state`, { headers: { authorization: "Bearer player-secret" } });
      expect(playerTok.status).toBe(401);
      expect((await ops(A, "state", "GET")).status).toBe(200);
    } finally { await stop(A); }
    const plain = createHttpMcpServer({ resolve: () => { throw new Error("unused"); } });
    await new Promise<void>((r) => plain.listen(0, "127.0.0.1", () => r()));
    try {
      expect((await fetch(`http://127.0.0.1:${(plain.address() as AddressInfo).port}/ops/state`)).status).toBe(404);
    } finally { await new Promise<void>((r) => plain.close(() => r())); }
  });
});

describe("ORW-1475 a standby's catch-up", () => {
  it("builds a game the owner created, forgets one whose save was removed (a season rotated away), and skips a save it cannot resume", async () => {
    const dir = mkdtempSync(join(tmpdir(), "orw1475-catchup-"));
    const a = await boot(dir, "blue", false);
    const b = await boot(dir, "green", true);
    try {
      await call(a, "p", "createCharacter", { playerName: "P", seed: 3 });
      await call(a, "q", "createCharacter", { playerName: "Q", seed: 4 });
      const first = (await ops(b, "catchup")).body;
      expect(first).toMatchObject({ ok: true, warmed: 2, reloaded: 0, dropped: 0 });
      rmSync(join(dir, hex("q")), { recursive: true, force: true });   // the owner rotated this player's game away
      writeFileSync(join(dir, hex("p"), "v000099.json"), "{ not a snapshot");  // a newest save this build cannot resume
      const second = (await ops(b, "catchup")).body;
      expect(second).toMatchObject({ ok: true, dropped: 1 });
      expect(b.rt.registry.usernames()).toEqual(["p"]);
    } finally { await stop(a); await stop(b); }
  });
});
