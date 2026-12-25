#!/usr/bin/env bash
# A maintainer can bind already-tested Mac archives to an annotated release tag
# when the hosted Mac pool has no capacity. No draft is used by default.
set -euo pipefail
fail() { echo "$1" >&2; exit 1; }
[[ "$GITHUB_REF" == refs/tags/v* ]] || fail "Expected a release tag"
[[ "$(git rev-parse "$GITHUB_REF^{commit}")" == "$(git rev-parse HEAD)" ]] || fail "Wrong tag target"
if [[ "$(git cat-file -t "$GITHUB_REF")" == tag ]]; then
  trailers=$(git cat-file tag "$GITHUB_REF" | git interpret-trailers --parse)
  draft=$(awk '$1=="Mac-Draft:" {print (NF == 2 ? $2 : "invalid")}' <<< "$trailers")
else
  draft=""
fi
if [[ -z "$draft" ]]; then
  [[ "$1" == select ]] || fail "Missing draft ID"
  exit 0
fi
[[ "$draft" =~ ^[0-9]+$ ]] || fail "Invalid draft ID"
sums=()
for app in Aster AIUsageHub; do
  sha=$(awk -v key="$app-SHA256:" '$1==key {print (NF == 2 ? $2 : "invalid")}' <<< "$trailers")
  [[ "$sha" =~ ^[a-f0-9]{64}$ ]] || fail "Invalid or missing $app SHA-256"
  sums+=("$sha  $app-macOS-Universal.zip")
done
if [[ "$1" == select ]]; then
  echo "draft=$draft" >> "$GITHUB_OUTPUT"
  exit 0
fi
[[ "$draft" == "$DRAFT_ID" ]] || fail "Draft ID changed"
route="repos/$GITHUB_REPOSITORY/releases/$draft"
check_draft() {
  gh api "$route" | jq -e --arg tag "$GITHUB_REF_NAME" --arg commit "$(git rev-parse HEAD)" '
    select(.draft and .tag_name == $tag and .target_commitish == $commit)
  '
}
if [[ "$1" == download ]]; then
  release="$(check_draft)"
  for app in Aster AIUsageHub; do
    name="$app-macOS-Universal.zip"
    id="$(jq -er --arg name "$name" '.assets[] | select(.name == $name and .state == "uploaded") | .id' <<< "$release")"
    [[ "$id" =~ ^[0-9]+$ ]] || fail "Invalid asset ID"
    gh api -H 'Accept: application/octet-stream' "repos/$GITHUB_REPOSITORY/releases/assets/$id" > "packages/$name"
  done
  (cd packages && printf '%s\n' "${sums[@]}" | sha256sum --check -)
elif [[ "$1" == publish ]]; then
  check_draft > /dev/null
  gh release upload "$GITHUB_REF_NAME" packages/{Aster-Windows.zip,Aster-Linux.tar.gz,SHA256SUMS.txt} --clobber
  # Re-read the entire draft, including the Mac archives, just before publication.
  (cd packages && sha256sum *.zip *.tar.gz SHA256SUMS.txt | sort) > "$RUNNER_TEMP/expected"
  check_draft | jq -er '.assets[] | (.digest | ltrimstr("sha256:")) + "  " + .name' | sort > "$RUNNER_TEMP/actual"
  diff -u "$RUNNER_TEMP/expected" "$RUNNER_TEMP/actual"
  gh api --method PATCH "$route" -F draft=false -f make_latest=true -F prerelease=false \
    -f tag_name="$GITHUB_REF_NAME" -f target_commitish="$(git rev-parse HEAD)" \
    -f name="Aster $GITHUB_REF_NAME" -F "body=@docs/releases/$GITHUB_REF_NAME.md" --jq .html_url
else
  exit 2
fi
