#!/usr/bin/env bash
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true ]] || { echo 'Live campaigns run on GitHub Actions.' >&2; exit 2; }
ROOT=$(git rev-parse --show-toplevel)
cd "$ROOT"
export STUDY_RUNTIME="$ROOT/.run"
mkdir -p .run evidence
checkout_subject() {
  local key="$1" target="$2" url sha
  url=$(jq -r --arg key "$key" '.[$key].repo' study-lock.json)
  sha=$(jq -r --arg key "$key" '.[$key].commit' study-lock.json)
  if [[ ! -d "$target/.git" ]]; then
    git init -q "$target"
    git -C "$target" remote add origin "https://github.com/$url.git"
    git -C "$target" fetch --quiet --depth=1 origin "$sha"
    git -C "$target" checkout --quiet --detach FETCH_HEAD
  fi
  [[ $(git -C "$target" rev-parse HEAD) == "$sha" ]]
}
