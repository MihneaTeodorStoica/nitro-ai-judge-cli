#!/usr/bin/env bash
# Read-only verification. Requires local git tags and read access via gh.
set -euo pipefail
REPO=MihneaTeodorStoica/nitro-ai-judge-cli
if (( $# > 0 )); then echo 'usage: backfill-releases.sh (read-only)' >&2; exit 2; fi
for pair in v3.0.1:30275043653 v3.0.2:30277099896; do
  TAG=${pair%%:*}; RUN=${pair##*:}
  NOTES="docs/release-notes-${TAG#v}.md"
  EXPECTED=$(< "$NOTES")
  SHA=$(git rev-parse "$TAG^{commit}")
  ACTUAL=$(gh api "repos/$REPO/actions/runs/$RUN" --jq 'select(.conclusion == "success") | .head_sha')
  if [[ $SHA != "$ACTUAL" ]]; then echo "Successful publication could not be verified for $TAG" >&2; exit 1; fi
  PUBLISHED=$(gh release view "$TAG" --repo "$REPO" --json body --jq .body)
  if [[ -z $EXPECTED || $EXPECTED != "$PUBLISHED" ]]; then echo "Published notes differ for $TAG" >&2; exit 1; fi
  echo "$TAG already exists and its published notes match $NOTES"
done
LATEST=$(gh release view --repo "$REPO" --json tagName --jq .tagName)
if [[ $LATEST == v3.0.1 || $LATEST == v3.0.2 ]]; then
  echo "Historical release $LATEST is unexpectedly marked latest" >&2
  exit 1
fi
echo "Current latest release: $LATEST. No releases changed."
