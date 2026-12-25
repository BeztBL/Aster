#!/usr/bin/env bash
# Exercise release routing against a disposable repository. No network or tokens.
set -euo pipefail
script="$(cd "$(dirname "$0")/.." && pwd)/scripts/release-draft.sh"
tmp="$(mktemp -d)"
trap 'rm -rf -- "$tmp"' EXIT
cd "$tmp"
git init -q
git config user.name "Test"
git config user.email "test@example.invalid"
git commit -q --allow-empty -m fixture
export GITHUB_OUTPUT="$tmp/output" GITHUB_REF=refs/tags/v1
digest="$(printf '%064d' 0)"
tag() { git tag -f -a v1 -m 'Release' -m "$1" >/dev/null; }
reject() {
  if bash "$script" select 2>/dev/null; then
    echo "Accepted invalid draft metadata" >&2
    exit 1
  fi
}
git tag v1
bash "$script" select
tag "Normal hosted build"
bash "$script" select
test ! -s "$GITHUB_OUTPUT"
tag 'Mac-Draft:'
reject
tag 'Mac-Draft: abc'
reject
tag $'Mac-Draft: 42\nAster-SHA256: bad'
reject
tag "Mac-Draft: 42
Aster-SHA256: $digest"
reject
tag "Mac-Draft: 42
Aster-SHA256: $digest
AIUsageHub-SHA256: $digest"
bash "$script" select
test "$(cat "$GITHUB_OUTPUT")" = "draft=42"
git commit -q --allow-empty -m newer
reject
echo "Hosted builds, pinned drafts, invalid digests and tag targets checked"
