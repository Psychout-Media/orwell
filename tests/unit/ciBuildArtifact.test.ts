import { describe, it, expect, beforeAll, afterAll } from "vitest";
import { execFileSync, spawnSync } from "node:child_process";
import { mkdtempSync, mkdirSync, readFileSync, rmSync, symlinkSync, writeFileSync, readdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { createHash } from "node:crypto";

/**
 * ORW-1700: the deploy artifact. ci/pack_build_artifact.py packs the engine bundle and the /play build of one commit with a
 * MANIFEST.json; ci/check_build_artifact.py refuses a tarball that holds anything else. Both run on throwaway git repos and
 * hand-made tarballs here (no npm, no real build). Secret-looking and internal-looking strings are assembled at run time,
 * so this file itself carries none.
 */
const pack = fileURLToPath(new URL("../../ci/pack_build_artifact.py", import.meta.url));
const checker = fileURLToPath(new URL("../../ci/check_build_artifact.py", import.meta.url));
const updater = fileURLToPath(new URL("../../deploy/orwell-update.sh", import.meta.url));
const NOT_INPUTS = "^(frontend|deploy|docs|tests|features|[.]github|[.]claude)$|[.]md$";

const dirs: string[] = [];
function tmp(prefix: string): string {
  const d = mkdtempSync(join(tmpdir(), prefix));
  dirs.push(d);
  return d;
}
afterAll(() => {
  for (const d of dirs) rmSync(d, { recursive: true, force: true });
});

function write(root: string, rel: string, text: string): void {
  mkdirSync(join(root, rel, ".."), { recursive: true });
  writeFileSync(join(root, rel), text);
}
function git(cwd: string, ...args: string[]): string {
  return execFileSync("git", args, { cwd, encoding: "utf8" }).trim();
}

/** A tiny checkout with a commit and finished builds, the way the CI job leaves it. */
function fixtureRepo(opts: { play?: boolean; playBuilt?: boolean } = {}): string {
  const repo = tmp("art-repo-");
  git(repo, "init", "-q");
  git(repo, "config", "user.email", "ci@example.invalid");
  git(repo, "config", "user.name", "ci");
  write(repo, "deploy/orwell-update.sh", `#!/usr/bin/env bash\n_ENGINE_NOT_INPUTS='${NOT_INPUTS}'\n`);
  write(repo, "src/main.ts", "export {};\n");
  write(repo, "package.json", "{}\n");
  write(repo, "README.md", "# x\n");
  write(repo, "frontend/static/js/markdown.js", "export {};\n");
  if (opts.play !== false) write(repo, "frontend/web/package.json", "{}\n");
  git(repo, "add", "-A");
  git(repo, "commit", "-qm", "fixture");
  write(repo, "dist/main.js", "console.log('engine');\n");
  write(repo, "dist/embedWorker.js", "console.log('worker');\n");
  if (opts.play !== false && opts.playBuilt !== false) {
    write(repo, "frontend/web/dist/index.html", "<!doctype html><script src=/play/assets/index-abc.js></script>\n");
    write(repo, "frontend/web/dist/assets/index-abc.js", "console.log('play');\n");
  }
  return repo;
}

function runPack(repo: string): { status: number | null; out: string; dir: string } {
  const dir = tmp("art-out-");
  const r = spawnSync("python3", [pack, "--out", dir, "--repo", repo], { encoding: "utf8", env: { ...process.env, GITHUB_RUN_ID: "" } });
  return { status: r.status, out: r.stdout + r.stderr, dir };
}
function runCheck(tarball: string, sha?: string): { status: number | null; out: string } {
  const args = [checker, tarball, ...(sha ? ["--sha256-file", sha] : [])];
  const r = spawnSync("python3", args, { encoding: "utf8" });
  return { status: r.status, out: r.stdout + r.stderr };
}
function tarList(tarball: string): string[] {
  return execFileSync("tar", ["-tzf", tarball], { encoding: "utf8" }).trim().split("\n");
}
function tarFile(tarball: string, name: string): string {
  return execFileSync("tar", ["-xzOf", tarball, name], { encoding: "utf8" });
}
const sha256 = (s: string | Buffer) => createHash("sha256").update(s).digest("hex");

describe("pack_build_artifact.py", () => {
  let repo: string;
  let packed: { status: number | null; out: string; dir: string };
  let tarball: string;
  beforeAll(() => {
    repo = fixtureRepo();
    packed = runPack(repo);
    tarball = join(packed.dir, `orwell-build-${git(repo, "rev-parse", "HEAD")}.tar.gz`);
  });

  it("packs exactly the manifest, the two engine files and the /play build", () => {
    expect(packed.status, packed.out).toBe(0);
    expect(tarList(tarball)).toEqual([
      "MANIFEST.json",
      "engine/dist/embedWorker.js",
      "engine/dist/main.js",
      "play/dist/assets/index-abc.js",
      "play/dist/index.html",
    ]);
    const sum = readFileSync(`${tarball}.sha256`, "utf8");
    expect(sum).toBe(`${sha256(readFileSync(tarball))}  orwell-build-${git(repo, "rev-parse", "HEAD")}.tar.gz\n`);
  });

  it("the manifest names the commit, its tree, the inputs the box recomputes and every file's checksum", () => {
    const man = JSON.parse(tarFile(tarball, "MANIFEST.json"));
    expect(man.schema).toBe(1);
    expect(man.commit).toBe(git(repo, "rev-parse", "HEAD"));
    expect(man.tree).toBe(git(repo, "rev-parse", "HEAD^{tree}"));
    // the engine inputs are the updater's own filter over `git ls-tree HEAD`: src/ and package.json in, frontend/, deploy/ and *.md out
    expect(man.inputs.engine.not_inputs).toBe(NOT_INPUTS);
    const names = man.inputs.engine.entries.map((e: string) => e.split("\t")[1]);
    expect(names).toEqual(["package.json", "src"]);
    expect(man.inputs.engine.entries).toEqual(git(repo, "ls-tree", "HEAD").split("\n").filter((l) => ["package.json", "src"].includes(l.split("\t")[1]!)));
    expect(man.inputs.engine.sha256).toBe(sha256(man.inputs.engine.entries.join("\n") + "\n"));
    expect(man.inputs.play).toEqual({
      "frontend/web": git(repo, "rev-parse", "HEAD:frontend/web"),
      "frontend/static/js": git(repo, "rev-parse", "HEAD:frontend/static/js"),
    });
    expect(man.files["engine/dist/main.js"]).toEqual({ sha256: sha256("console.log('engine');\n"), size: 23 });
    expect(Object.keys(man.files).sort()).toEqual(tarList(tarball).filter((n) => n !== "MANIFEST.json"));
    expect(man.run).toBeNull();
  });

  it("packing the same build again gives the same bytes", () => {
    const again = runPack(repo);
    expect(again.status, again.out).toBe(0);
    const name = readdirSync(again.dir).find((n) => n.endsWith(".tar.gz"))!;
    expect(sha256(readFileSync(join(again.dir, name)))).toBe(sha256(readFileSync(tarball)));
  });

  it("the real tarball passes the content check", () => {
    const r = runCheck(tarball, `${tarball}.sha256`);
    expect(r.status, r.out).toBe(0);
  });

  it("a commit without frontend/web packs the engine only", () => {
    const r = runPack(fixtureRepo({ play: false }));
    expect(r.status, r.out).toBe(0);
    const name = readdirSync(r.dir).find((n) => n.endsWith(".tar.gz"))!;
    expect(tarList(join(r.dir, name))).toEqual(["MANIFEST.json", "engine/dist/embedWorker.js", "engine/dist/main.js"]);
  });

  it("refuses when a build output is missing, or the /play build holds a symlink", () => {
    const noPlay = runPack(fixtureRepo({ playBuilt: false }));
    expect(noPlay.status).toBe(1);
    expect(noPlay.out).toContain("frontend/web/dist/index.html is missing");
    const noEngine = fixtureRepo();
    rmSync(join(noEngine, "dist/main.js"));
    expect(runPack(noEngine).out).toContain("dist/main.js is missing");
    const linked = fixtureRepo();
    symlinkSync("/etc/hostname", join(linked, "frontend/web/dist/assets/leak.txt"));
    const r = runPack(linked);
    expect(r.status).toBe(1);
    expect(r.out).toContain("other than a plain file");
  });

  it("reads the engine-input filter from the updater itself (the line it depends on exists)", () => {
    expect(readFileSync(updater, "utf8")).toMatch(/^_ENGINE_NOT_INPUTS='[^']+'$/m);
  });
});

/** Writes a tarball from a spec (members + an optional manifest override) with Python's tarfile, so any member type can be made. */
const MAKE = String.raw`
import hashlib, io, json, sys, tarfile, gzip
spec = json.load(sys.stdin)
out = spec["out"]
files = {m["name"]: m.get("data", "").encode() for m in spec["members"] if m.get("type", "file") == "file"}
man = {"schema": 1, "commit": spec["commit"], "tree": "0" * 40, "inputs": {}, "tools": {}, "run": None,
       "files": {n: {"sha256": hashlib.sha256(d).hexdigest(), "size": len(d)} for n, d in files.items() if n != "MANIFEST.json"}}
man.update(spec.get("manifest", {}))
members = [] if spec.get("no_manifest") else [{"name": "MANIFEST.json", "data": json.dumps(man)}]
raw = io.BytesIO()
with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
    for m in members + spec["members"]:
        info = tarfile.TarInfo(m["name"])
        kind = m.get("type", "file")
        if kind == "file":
            data = m.get("data", "").encode()
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        else:
            info.type = {"dir": tarfile.DIRTYPE, "symlink": tarfile.SYMTYPE, "hardlink": tarfile.LNKTYPE, "fifo": tarfile.FIFOTYPE, "chr": tarfile.CHRTYPE}[kind]
            info.linkname = m.get("linkname", "")
            tar.addfile(info)
with open(out, "wb") as f:
    with gzip.GzipFile(fileobj=f, mode="wb", mtime=0) as g:
        g.write(raw.getvalue())
`;
const COMMIT = "a".repeat(40);
const ENGINE = [
  { name: "engine/dist/main.js", data: "console.log(1)\n" },
  { name: "engine/dist/embedWorker.js", data: "console.log(2)\n" },
];
type Member = { name: string; data?: string; type?: string; linkname?: string };
function makeTar(members: Member[], extra: Record<string, unknown> = {}): string {
  const out = join(tmp("art-chk-"), `orwell-build-${COMMIT}.tar.gz`);
  const r = spawnSync("python3", ["-c", MAKE], { input: JSON.stringify({ out, commit: COMMIT, members, ...extra }), encoding: "utf8" });
  expect(r.status, r.stderr).toBe(0);
  return out;
}

describe("check_build_artifact.py", () => {
  it("passes a tarball of only the listed build outputs", () => {
    const r = runCheck(makeTar([...ENGINE, { name: "play/dist/index.html", data: "<html></html>" }, { name: "play/dist/assets/a.js", data: "x" }]));
    expect(r.status, r.out).toBe(0);
  });

  const key = ["-----BEGIN", "RSA PRIVATE", "KEY-----"].join(" ");
  const token = "gh" + "p_" + "A1b2C3d4".repeat(5);
  const lan = ["10", "0", "1", "7"].join(".");
  it.each<[string, Member[], string, string?]>([
    ["a symlink", [{ name: "play/dist/x", type: "symlink", linkname: "/etc/passwd" }], "not a plain file"],
    ["a hard link", [{ name: "play/dist/x", type: "hardlink", linkname: "engine/dist/main.js" }], "not a plain file"],
    ["a directory entry", [{ name: "play/dist/assets", type: "dir" }], "not a plain file"],
    ["a device", [{ name: "play/dist/dev", type: "chr" }], "not a plain file"],
    ["a FIFO", [{ name: "play/dist/fifo", type: "fifo" }], "not a plain file"],
    ["an absolute path", [{ name: "/etc/cron.d/x", data: "x" }], "absolute or malformed"],
    ["a '..' path", [{ name: "play/dist/../../x", data: "x" }], "'..' segment"],
    ["a file from data/", [{ name: "data/.env", data: "x" }], "not a listed build output"],
    ["another engine file", [{ name: "engine/dist/extra.js", data: "x" }], "not a listed build output"],
    ["a .env in the /play build", [{ name: "play/dist/.env", data: "x" }], "secret-looking file name"],
    ["a key file", [{ name: "play/dist/assets/server.pem", data: "x" }], "secret-looking file name"],
    ["a node_modules path", [{ name: "play/dist/node_modules/a.js", data: "x" }], "forbidden directory"],
    ["a source map with an absolute path", [{ name: "play/dist/assets/a.js.map", data: JSON.stringify({ version: 3, sources: ["/srv/build/src/a.ts"] }) }], "absolute path"],
    ["an inline source map", [{ name: "play/dist/assets/b.js", data: "x\n//# sourceMappingURL=data:application/json;base64,e30=" }], "inline source map"],
    ["a private key in a text file", [{ name: "play/dist/assets/c.js", data: `const k = "${key}";` }], "a private key", key],
    ["a GitHub token in a text file", [{ name: "play/dist/assets/d.js", data: `const t = "${token}";` }], "a GitHub token", token],
    ["an internal address in a text file", [{ name: "play/dist/assets/e.js", data: `fetch("http://${lan}/x")` }], "internal LAN address", lan],
  ])("refuses %s, naming the kind and never the matched text", (_n, extra, kind, secret) => {
    const r = runCheck(makeTar([...ENGINE, ...extra]));
    expect(r.status).toBe(1);
    expect(r.out).toContain(kind);
    if (secret) expect(r.out).not.toContain(secret);
  });

  it("refuses a manifest that does not match the members", () => {
    const wrongSum = runCheck(makeTar(ENGINE, { manifest: { files: { "engine/dist/main.js": { sha256: "0".repeat(64), size: 15 }, "engine/dist/embedWorker.js": { sha256: sha256("console.log(2)\n"), size: 15 } } } }));
    expect(wrongSum.out).toContain("does not match its manifest");
    const unlisted = runCheck(makeTar(ENGINE, { manifest: { files: { "engine/dist/main.js": { sha256: sha256("console.log(1)\n"), size: 15 } } } }));
    expect(unlisted.out).toContain("engine/dist/embedWorker.js: not in the manifest");
    const ghost = runCheck(makeTar([ENGINE[0]!], { manifest: { files: { "engine/dist/main.js": { sha256: sha256("console.log(1)\n"), size: 15 }, "engine/dist/embedWorker.js": { sha256: "1".repeat(64), size: 1 } } } }));
    expect(ghost.out).toContain("in the manifest but not in the tarball");
    expect(runCheck(makeTar(ENGINE, { manifest: { commit: "nope" } })).out).toContain("not a 40-hex sha");
    expect(runCheck(makeTar(ENGINE, { manifest: { commit: "b".repeat(40) } })).out).toContain("does not carry the manifest's commit");
    expect(runCheck(makeTar(ENGINE, { no_manifest: true })).out).toContain("MANIFEST.json: missing");
    for (const r of [wrongSum, unlisted, ghost]) expect(r.status).toBe(1);
  });

  it("refuses a tarball whose checksum file does not match", () => {
    const t = makeTar(ENGINE);
    const sum = `${t}.sha256`;
    writeFileSync(sum, `${"0".repeat(64)}  orwell-build-${COMMIT}.tar.gz\n`);
    const r = runCheck(t, sum);
    expect(r.status).toBe(1);
    expect(r.out).toContain("checksum does not match");
  });
});

describe("ci.yml wiring of the deploy artifact", () => {
  const yml = readFileSync(fileURLToPath(new URL("../../.github/workflows/ci.yml", import.meta.url)), "utf8");
  const job = (name: string, next: string) => yml.slice(yml.indexOf(`\n  ${name}:\n`), yml.indexOf(`\n  ${next}:\n`));
  const build = job("build-artifact", "attest-build-artifact");
  const attest = job("attest-build-artifact", "publish-build-release");
  const publish = job("publish-build-release", "backlog-whole");

  it("builds, proves the engine bundle reproducible, packs and checks on every run; uploads only on a push to main", () => {
    expect(build).not.toContain("needs.changes.outputs.full");   // not behind a path filter
    expect(build).toContain("npm ci --ignore-scripts");
    expect(build).toContain("sha256sum -c");
    expect(build).toContain("python3 ci/pack_build_artifact.py");
    expect(build).toContain("python3 ci/check_build_artifact.py");
    expect(build).toMatch(/- name: upload \(push to main only\)\n\s+if: github\.event_name == 'push' && github\.ref == 'refs\/heads\/main'\n\s+uses: actions\/upload-artifact@[0-9a-f]{40}/);
    expect(build).not.toContain("permissions:");
  });

  it("only the attest job gets OIDC / attestation write, on a push to main, and runs no repository code", () => {
    expect(attest).toContain("if: github.event_name == 'push' && github.ref == 'refs/heads/main'");
    expect(attest).toMatch(/permissions:\n\s+contents: read\n\s+id-token: write\n\s+attestations: write\n/);
    expect(attest).toMatch(/uses: actions\/attest-build-provenance@[0-9a-f]{40}/);
    expect(attest).not.toContain("actions/checkout");
    expect(attest).not.toMatch(/\n\s+run: /);
    expect(yml.match(/id-token: write/g)).toHaveLength(1);
    expect(yml).toMatch(/\npermissions:\n  contents: read\n/);
  });

  it("the release job (ORW-1700) is the one place with contents: write: main pushes only, no repository code, the checksum verified before it publishes", () => {
    expect(publish).toContain("if: github.event_name == 'push' && github.ref == 'refs/heads/main' && needs.build-artifact.result == 'success'");
    expect(publish).toMatch(/permissions:\n\s+contents: write\n/);
    expect(yml.match(/contents: write/g)).toHaveLength(1);
    expect(publish).not.toContain("actions/checkout");
    expect(publish).toContain("sha256sum -c");
    // ORW-1728: published only after its attestation exists (the updater checks the attestation before it uses the asset)
    expect(publish).toContain("needs: [build-artifact, attest-build-artifact]");
    expect(publish).toContain("&& needs.attest-build-artifact.result == 'success'");
    expect(publish).toContain("--prerelease");
    expect(publish).toContain('gh release create "$tag"');
  });

  it("is one of the jobs ci-gate waits for, and its result is read (ORW-1700 slice 4)", () => {
    const gate = yml.slice(yml.indexOf("\n  ci-gate:\n"), yml.indexOf("\n    if: always()", yml.indexOf("\n  ci-gate:\n")));
    expect(gate).toContain("      - build-artifact");
    expect(yml).toContain("build-artifact=${{ needs.build-artifact.result }}");
  });
});
