# 0026 — Release versions are calendar numbers, stamped at deploy time

> **Status:** **Accepted** (owner directive, Kevin, 2026-12-02: "fix our versioning to a best practice instead of just mirroring the PR number").
> **Replaces:** the PR-number version (`PR / 100`) in `frontend/src/orwell_version.py`.

## Context

The app reported `version = highest "#NNNN" in the git log / 100`. Prod deploys on 2026-12-02 showed
36.92, 36.90, 36.93, then 35.85. The deployed checkout is shallow (`--depth 1`), so "the highest PR in the
history" was really "the PR of the head commit", and PRs merge out of order through the merge queue
(head f3af76727 is PR #3585 while its parent is #3691). A version that mirrors the PR number cannot be
strictly increasing.

## Decision

`version = YYYY.MM.DD.N`, for example `2026.12.02.10`.

- **Date:** the deployed main commit's committer date, read in America/Phoenix. That zone is a fixed UTC-7
  with no daylight saving, and it is the day Kevin sees.
- **N:** the commit's 1-based position among the first-parent commits of main on that date.
- **Why it only goes up:** main is linear through the merge queue, so first-parent history is a single line.
  Walking it oldest to newest, the date never decreases and N counts up within a date. The date uses a running
  maximum along the chain, so a commit with a slow clock cannot move it backwards.
- **Computed at deploy time** by `deploy/orwell-update.sh`, from real history: after the fetch it widens
  `--shallow-since` (2, 7, 31, 366 days, then `--unshallow`) until an earlier day is visible, so N is exact.
  The result is stamped into `frontend/BUILD_INFO.json` (untracked): `version`, `build`, `commit`,
  `committed_at`, `built_at`. `/api/version` returns `{version, build}` from the stamp.
- **`build` is unchanged:** the short commit SHA. The page shell's stale-reload check (ORW-203) compares it.
- **Fallbacks:** a stamp for a different commit than HEAD is ignored. With no stamp the app computes from git
  when the history is complete; on a shallow checkout it reports `YYYY.MM.DD.0` (N unknown, never a guess);
  with no git at all, `0000.00.00.0`. `ORWELL_FE_VERSION` still overrides.
- **Downgrade guard:** the updater refuses to deploy a version lower than the live one (compared as numbers,
  not text) unless this is `--rollback`, a pinned `REF=`, or `ORWELL_ALLOW_DOWNGRADE=1`. It checks before it
  touches the tree.
- **Release notes:** before building, the updater prints the version and the first-parent subjects (the PRs)
  merged since the build that was live.

## Alternatives rejected

- **SemVer:** it encodes API compatibility promises. Orwell is a deployed service with no consumers to promise
  to, so every number would be an arbitrary bump.
- **PR number or commit count:** the PR number is not ordered by merge. A raw commit count is ordered but says
  nothing about when, and still needs full history.
- **Git tags per release:** needs a tagging step and a token with push rights on every deploy.

## Consequences

- Strictly increasing along main, readable as a date, and every release has a notes list.
- A deploy needs a few KB of extra history fetched; a long idle gap fetches more.
- Pre-change prod showed `35.85`; the first calendar version replaces it. The old and new shapes are never
  compared (the guard skips a live value that is not a calendar version).
- Tests: `frontend/tests/test_fe_version.py` holds the formatter, shallow / no-git / stamp paths, and a
  strictly-increasing property over a committed capture of main's last 1,000 first-parent commits (plus the
  live checkout's own history when it is deep enough).
