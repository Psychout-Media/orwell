/**
 * ORW-508 Layer 1 + acceptance: deal a cast's jobs from the world job table.
 *
 * One `rng.next()` per attempt on the caller's own side stream. A draw is kept only when the person can be
 * that age in that job (licence and seniority floors from the table and the named rules), the job is not
 * already in the cast (at most `maxEach` of one job), no more than `MAX_PER_GROUP` of one occupation group
 * sit in a cast, and the recent-seasons memory has not just used it. Bounded retries loosen those one at a
 * time; the last resort is a plain job that needs no licence and no particular town.
 */
import type { RandomnessSource } from "../../ports/RandomnessSource";
import type { AvoidSets } from "../../domain/recentSeasons";
import { WORLD_JOBS, JOB_FLATTEN, type WorldJob } from "./worldJobs";
import { buildTable, drawConstrained } from "./worldSampler";
import { ageProblem, countRejection, SAFE_VOCATIONS, type AcceptanceReport } from "./worldPlausibility";
import { capFor, tagKind } from "../../domain/castRealism";

/** No more than this many jobs from one occupation group in a cast (health practitioners, food service, ...). */
export const MAX_PER_JOB_GROUP = 4;
const TABLE = buildTable(WORLD_JOBS, (j) => j.weight, JOB_FLATTEN);

const roleCache = new Map<string, string>();
/** ORW-480: the job's head noun ("worker", "technician"), the casting-director role tag. */
export function jobRole(job: string): string {
  let r = roleCache.get(job);
  if (r === undefined) { r = tagKind("role", { vocation: job })[0] ?? ""; roleCache.set(job, r); }
  return r;
}

const sectorCache = new Map<string, string>();
/** ORW-480: the casting-director sector of a job (castRealism.json), the same tag the cast check reads off the card. */
export function jobSector(job: string): string {
  let s = sectorCache.get(job);
  if (s === undefined) { s = tagKind("sector", { vocation: job })[0] ?? "other"; sectorCache.set(job, s); }
  return s;
}

/** The name of the rule a (job, age) breaks, or null. */
export function jobAgeProblem(job: WorldJob, age: number): string | null {
  if (age < job.minAge) return `min-age-${job.minAge}`;
  return ageProblem(job.job, age);
}

export function dealWorldVocations(
  rng: RandomnessSource, ages: readonly number[], maxEach: number, avoid?: AvoidSets, report?: AcceptanceReport,
): string[] {
  const uses = new Map<string, number>();
  const groups = new Map<string, number>();
  const sectors = new Map<string, number>();
  const roles = new Map<string, number>();
  return ages.map((age, i) => {
    const ageOk = (j: WorldJob): boolean => {
      const why = jobAgeProblem(j, age);
      if (why) countRejection(report, why);
      return why === null;
    };
    const fresh = (j: WorldJob): boolean => (uses.get(j.job) ?? 0) < maxEach;
    const spread = (j: WorldJob): boolean => j.group === "legacy" || (groups.get(j.group) ?? 0) < MAX_PER_JOB_GROUP;
    const avoided = (j: WorldJob): boolean => !!avoid && avoid.vocations.has(j.job.toLowerCase());
    const ok = (j: WorldJob): boolean => jobAgeProblem(j, age) === null;
    // ORW-480: no casting-director sector (medical, first responders, coaching, office...) past its cap in this cast: the group spread
    // above is finer-grained and let 4 health jobs and 2 first responders sit in one cast
    const sectorOk = (j: WorldJob): boolean => {
      const sec = jobSector(j.job);
      const role = jobRole(j.job);
      return (sec === "other" || (sectors.get(sec) ?? 0) < capFor("sector", sec, ages.length))
        && (role === "" || (roles.get(role) ?? 0) < capFor("role", role, ages.length));
    };
    const row = drawConstrained(rng, TABLE, [
      (j) => ageOk(j) && fresh(j) && spread(j) && sectorOk(j) && !avoided(j),
      (j) => ok(j) && fresh(j) && sectorOk(j) && !avoided(j),
      (j) => ok(j) && fresh(j) && sectorOk(j),
      (j) => ok(j) && fresh(j),
    ], 80);
    let job = row.job;
    if (jobAgeProblem(row, age) !== null || !fresh(row)) { job = SAFE_VOCATIONS[i % SAFE_VOCATIONS.length]!; if (report) report.fallbacks++; }
    uses.set(job, (uses.get(job) ?? 0) + 1);
    const g = WORLD_JOBS.find((x) => x.job === job)?.group ?? "legacy";
    groups.set(g, (groups.get(g) ?? 0) + 1);
    const sec = jobSector(job);
    sectors.set(sec, (sectors.get(sec) ?? 0) + 1);
    const role = jobRole(job);
    roles.set(role, (roles.get(role) ?? 0) + 1);
    return job;
  });
}
