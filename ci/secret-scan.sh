#!/usr/bin/env bash
# ORW-239: scan the commits a CI run brings for secrets. The repo is public, so a finding fails the run and the value is redacted.
#   SECRET_SCAN_RANGE  git range to scan (default: the PR's own commits in the merge ref, else the last commit)
#   GITLEAKS_BIN       an already-installed scanner (default: download the pinned release and verify its checksum)
set -euo pipefail
cd "${SECRET_SCAN_REPO:-.}"
if [ -n "${SECRET_SCAN_RANGE:-}" ]; then range="$SECRET_SCAN_RANGE"
elif git rev-parse -q --verify HEAD^2 >/dev/null; then range="HEAD^1..HEAD^2"
else range="HEAD^1..HEAD"; fi
bin="${GITLEAKS_BIN:-}"
if [ -z "$bin" ]; then
  dir="$(mktemp -d)"
  tar="gitleaks_${GITLEAKS_VERSION:?}_linux_x64.tar.gz"
  curl -sSfL --retry 4 --retry-delay 5 -o "$dir/$tar" "https://github.com/gitleaks/gitleaks/releases/download/v${GITLEAKS_VERSION}/$tar"
  echo "${GITLEAKS_SHA256:?}  $dir/$tar" | sha256sum -c -
  tar -xzf "$dir/$tar" -C "$dir" gitleaks
  bin="$dir/gitleaks"
fi
echo "secret scan of $range"
"$bin" git --log-opts="$range" --redact=100 --no-banner --verbose .
