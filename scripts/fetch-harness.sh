#!/usr/bin/env bash
# Fetch Anthropic's experiment harness at the commit this spike was built against.
# It is not copied into this repo: vendor/ is git-ignored. Apache-2.0, see its LICENSE and NOTICE.
set -euo pipefail
cd "$(dirname "$0")/.."
REPO=https://github.com/anthropics/multi-agent-political-economy.git
SHA=29170f74b16c08026b782281bc0ea0f052837132
DEST=vendor/multi-agent-political-economy
if [ -d "$DEST/.git" ]; then
  have=$(git -C "$DEST" rev-parse HEAD)
  [ "$have" = "$SHA" ] && { echo "harness already at $SHA"; exit 0; }
  echo "fetch-harness: $DEST is at $have, expected $SHA; move it aside and rerun" >&2; exit 1
fi
mkdir -p vendor
git clone --quiet "$REPO" "$DEST"
git -C "$DEST" checkout --quiet "$SHA"
echo "harness at $SHA in $DEST"
