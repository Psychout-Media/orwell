// ORW-1445: merge the seed-catalog lines (`catalog-*.jsonl`, one JSON object per line: { key, seeds }) into one catalog.
// A line that does not parse (a leg killed mid-write leaves a torn tail; the artifact is uploaded `if: always()`) is SKIPPED AND COUNTED, never fatal: the catalog is a hint
// to the scans (a missing key changes nothing), so one torn line must not fail the whole merge. The writers start every record with a newline, so a torn tail cannot glue onto the next record.
import { existsSync, readdirSync, readFileSync, writeFileSync, mkdirSync, appendFileSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

export function mergeCatalogLines(dir) {
  const scans = {};
  let bad = 0, lines = 0;
  for (const f of (existsSync(dir) ? readdirSync(dir) : []).filter((n) => n.endsWith(".jsonl")).sort()) {
    for (const line of readFileSync(join(dir, f), "utf8").split("\n").filter((l) => l.trim())) {
      let rec;
      try { rec = JSON.parse(line); } catch { bad++; continue; }
      if (!rec || typeof rec.key !== "string" || !Array.isArray(rec.seeds)) { bad++; continue; }
      lines++;
      const have = (scans[rec.key] ??= []);
      for (const s of rec.seeds) if (!have.includes(s)) have.push(s);
    }
  }
  return { scans, bad, lines };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const [dir = "catalog-lines", out = "out/seed-catalog.json"] = process.argv.slice(2);
  const { scans, bad, lines } = mergeCatalogLines(dir);
  mkdirSync(join(out, ".."), { recursive: true });
  writeFileSync(out, JSON.stringify({ generatedAt: new Date().toISOString(), commit: process.env.COMMIT ?? "", scans }, null, 1));
  const note = `### Seed catalog\n\n${Object.keys(scans).length} scans recorded from ${lines} lines at ${(process.env.COMMIT ?? "").slice(0, 9)}; ${bad} unreadable line(s) skipped.\n`;
  if (process.env.GITHUB_STEP_SUMMARY) appendFileSync(process.env.GITHUB_STEP_SUMMARY, note);
  if (bad) console.log(`::warning::seed catalog: ${bad} unreadable line(s) skipped (a leg was killed mid-write, or a writer tore a line)`);
  console.log(note);
}
