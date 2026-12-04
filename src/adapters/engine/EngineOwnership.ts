import { mkdirSync, readFileSync, renameSync, writeFileSync, existsSync } from "node:fs";
import { dirname } from "node:path";

/**
 * ORW-1475: which engine process may write the games on this data directory.
 *
 * An in-place update runs a NEW engine (standby) beside the live one. Both read the same saves, but
 * exactly one may WRITE: the owner. The owner is named in one small record on disk
 * (`{ id, epoch }`), swapped atomically (temp file + rename). Every check re-reads it, so a process
 * that lost ownership notices on its very next call: no in-memory flag can drift from the disk.
 *
 * Hand-over (driven by deploy/orwell_switch.py), in this order:
 *   1. old.closeIntake()  new game calls are answered "retry shortly"; calls already running keep going
 *   2. (the caller waits for the running calls to finish, then flushes their saves)
 *   3. old.quiesce()      the old engine stops being an owner in memory: from here its writes are refused
 *   4. new.adopt()        writes `{ id: new, epoch + 1 }`
 * A call that was running at step 1 can still save (the owner check ignores the intake flag), so a turn is never cut by a
 * hand-over. From step 4 on, old's `assertOwner()` fails even if something still holds a stale "I own it" state. Between 3 and 4
 * nobody owns the games: callers get a retryable answer for that moment.
 *
 * Not enabled unless the engine is started in a slot (`ORWELL_ENGINE_SLOT`): a plain engine owns its
 * data dir exactly as before and no record is read or written.
 */
export interface OwnerRecord { id: string; epoch: number; at: string }

export class EngineNotOwner extends Error {
  readonly code = "engine-not-owner";
  constructor(detail: string) { super(`engine-not-owner: ${detail}`); }
}

export interface EngineOwnershipOptions {
  /** The owner record's path. */
  file: string;
  /** This process's name, unique among the engines that may share the data dir (the slot name). */
  id: string;
  /** Start without claiming (a new engine waiting to be adopted). A non-standby engine claims an unowned dir at boot. */
  standby: boolean;
  now?: () => Date;
}

export class EngineOwnership {
  private quiesced = false;
  private intakeClosed = false;
  private readonly file: string;
  readonly id: string;
  private readonly now: () => Date;

  constructor(opts: EngineOwnershipOptions) {
    this.file = opts.file;
    this.id = opts.id;
    this.now = opts.now ?? ((): Date => new Date());
    if (!opts.standby && this.read() === null) this.write(1);
  }

  /** Enabled by env: `ORWELL_ENGINE_SLOT` names this engine; `ORWELL_ENGINE_STANDBY=1` starts it waiting. */
  static fromEnv(dataDir: string, env: Record<string, string | undefined> = process.env): EngineOwnership | undefined {
    const id = (env.ORWELL_ENGINE_SLOT ?? "").trim();
    if (!id) return undefined;
    const file = (env.ORWELL_ENGINE_OWNER_FILE ?? "").trim() || `${dataDir.replace(/\/$/, "")}/.engine-owner.json`;
    return new EngineOwnership({ file, id, standby: /^(1|true|yes|on)$/i.test(env.ORWELL_ENGINE_STANDBY ?? "") });
  }

  read(): OwnerRecord | null {
    try {
      const j = JSON.parse(readFileSync(this.file, "utf8")) as Partial<OwnerRecord>;
      if (typeof j.id === "string" && typeof j.epoch === "number" && Number.isFinite(j.epoch)) {
        return { id: j.id, epoch: j.epoch, at: typeof j.at === "string" ? j.at : "" };
      }
      return null;
    } catch {
      return null; // missing or unreadable: nobody owns
    }
  }

  /** True only when the record on disk names this process AND it has not quiesced. */
  isOwner(): boolean {
    if (this.quiesced) return false;
    return this.read()?.id === this.id;
  }

  /** True when this engine should accept NEW game calls: it is the recorded owner and is not handing over. */
  admits(): boolean { return !this.intakeClosed && this.isOwner(); }
  /** Why `admits()` is false, for the retryable answer. */
  refusal(): "standby" | "handing-over" { return this.read()?.id === this.id ? "handing-over" : "standby"; }
  /** Step 1: stop taking new game calls (reversible with `resume`). */
  closeIntake(): void { this.intakeClosed = true; }

  assertOwner(): void {
    if (this.quiesced) throw new EngineNotOwner("this engine has handed its games over");
    const rec = this.read();
    if (rec?.id !== this.id) throw new EngineNotOwner(rec ? `owned by ${rec.id}` : "no owner recorded");
  }

  /** Step 3: stop owning, in memory, at once (after the running calls finished and were flushed). Reversible with `resume()` (a failed hand-over). */
  quiesce(): void { this.quiesced = true; }
  /** Undo `quiesce` when the record still names this process (the hand-over was abandoned before `adopt`). */
  resume(): boolean {
    if (this.read()?.id !== this.id) return false;
    this.quiesced = false;
    this.intakeClosed = false;
    return true;
  }
  isQuiesced(): boolean { return this.quiesced; }

  /** Take ownership: the record becomes `{ id: this, epoch + 1 }`. */
  adopt(): OwnerRecord {
    this.quiesced = false;
    this.intakeClosed = false;
    return this.write((this.read()?.epoch ?? 0) + 1);
  }

  private write(epoch: number): OwnerRecord {
    const rec: OwnerRecord = { id: this.id, epoch, at: this.now().toISOString() };
    mkdirSync(dirname(this.file), { recursive: true });
    const tmp = `${this.file}.${process.pid}.tmp`;
    writeFileSync(tmp, `${JSON.stringify(rec)}\n`, { mode: 0o600 });
    renameSync(tmp, this.file);
    return rec;
  }

  exists(): boolean { return existsSync(this.file); }
}
