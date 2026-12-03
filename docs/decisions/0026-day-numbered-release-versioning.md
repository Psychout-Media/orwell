# 0026 — Day-numbered release versions, stamped at deploy time

> **Status:** **Accepted** (owner directive, Kevin, 2026-12-02: "fix our versioning to a best practice instead of just mirroring the PR number"; format refinement the same day: "mildly obfuscate the fact that it's obviously a date").
> **Replaces:** the PR-number version (`PR / 100`) in `frontend/src/orwell_version.py`.

## Context

The app reported `version = highest "#NNNN" in the git log / 100`. Prod deploys on 2026-12-02 showed
36.92, 36.90, 36.93, then 35.85. The deployed checkout is shallow (`--depth 1`), so "the highest PR in the
history" was really "the PR of the head commit", and PRs merge out of order through the merge queue
(head f3af76727 is PR #3585 while its parent is #3691). A version that mirrors the PR number cannot be
strictly increasing.

## Decision

`version = MAJOR.DAY.N`, for example `1.179.10`.

- **MAJOR:** the constant `MAJOR_VERSION` in `frontend/src/orwell_version.py` (now 1). Bump it by hand for a
  milestone. DAY never goes down, so a bump cannot lower the version.
- **DAY:** days since Orwell's first day, counted from 1. The epoch is the first commit on main,
  **2026-06-07**, which is day 1. The day is the commit's committer date read in America/Phoenix (a fixed
  UTC-7, no daylight saving, the day Kevin sees). **To decode:** DAY 179 = 2026-06-07 + 178 days = 2026-12-02.
- **N:** the commit's 1-based position among the first-parent commits of main on that day.
- **Why it only goes up:** main is linear through the merge queue, so first-parent history is a single line.
  Walking it oldest to newest, DAY never decreases and N counts up within a day. DAY uses a running maximum
  along the chain, so a commit with a slow clock cannot move it backwards.
- **Mildly obfuscated, per Kevin:** it reads like an ordinary version number, not a date. It is not secret;
  the decode above is the whole key.
- **Computed at deploy time** by `deploy/orwell-update.sh`, from real history: after the fetch it widens
  `--shallow-since` (2, 7, 31, 366 days, then `--unshallow`) until an earlier day is visible, so N is exact.
  The result is stamped into `frontend/BUILD_INFO.json` (untracked): `version`, `build`, `commit`,
  `committed_at`, `built_at`. `/api/version` returns `{version, build}` from the stamp.
- **`build` is unchanged:** the short commit SHA. The page shell's stale-reload check (ORW-203) compares it.
- **Fallbacks:** a stamp for a different commit than HEAD is ignored. With no stamp the app computes from git
  when the history is complete; on a shallow checkout it reports `MAJOR.DAY.0` (N unknown, never a guess);
  with no git at all, `0.0.0`. `ORWELL_FE_VERSION` still overrides.
- **Downgrade guard:** the updater refuses to deploy a version lower than the live one (compared as number
  tuples, not text) unless this is `--rollback`, a pinned `REF=`, or `ORWELL_ALLOW_DOWNGRADE=1`. It checks
  before it touches the tree. A live value that is not `MAJOR.DAY.N` (the old two-part PR shape) is skipped.
- **Release notes:** before building, the updater prints the version and the first-parent subjects (the PRs)
  merged since the build that was live.

## Alternatives rejected

- **SemVer:** it encodes API compatibility promises. Orwell is a deployed service with no consumers to promise
  to, so every number would be an arbitrary bump.
- **A plain date (`YYYY.MM.DD.N`):** correct and readable, but Kevin did not want it to look like a date.
- **PR number or commit count:** the PR number is not ordered by merge. A raw commit count is ordered but says
  nothing about when, and still needs full history.
- **Git tags per release:** needs a tagging step and a token with push rights on every deploy.

## Consequences

- Strictly increasing along main, and every release has a notes list.
- A deploy needs a few KB of extra history fetched; a long idle gap fetches more.
- Pre-change prod showed `35.85`; the first new version replaces it. The old shape is never compared.
- Tests: `frontend/tests/test_fe_version.py` holds the formatter, the day epoch, the shallow / no-git / stamp
  paths, and a strictly-increasing property over a committed capture of main's last 1,000 first-parent commits
  (plus the live checkout's own history).
