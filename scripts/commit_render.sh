#!/usr/bin/env bash
set -euo pipefail
message=$1
shift
git add -- "$@"
if git diff --cached --quiet; then
  echo "Render is unchanged."
  exit 0
fi
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git commit -m "$message [skip ci]"
if ! git push origin HEAD:main; then
  echo "::error::Could not push from the rendered revision. Run the workflow again from current main."
  exit 1
fi
