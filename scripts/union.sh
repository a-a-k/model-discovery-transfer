#!/usr/bin/env bash
source "$(dirname "$0")/common.sh"
target=.run/ebpf-acquisition
sha=$(jq -r .ebpf_study.commit study-lock.json)
if [[ ! -e "$target/src/ebpf_discovery/toolchain_v5.py" ]]; then
  git init -q "$target"
  git -C "$target" remote add origin https://github.com/a-a-k/ebpf-model-discovery-experiments.git
  git -C "$target" sparse-checkout set src/ebpf_discovery
  git -C "$target" fetch --quiet --depth=1 --filter=blob:none origin "$sha"
  git -C "$target" checkout --quiet --detach FETCH_HEAD
  python -m pip install --quiet ijson==3.4.0
fi
[[ $(git -C "$target" rev-parse HEAD) == "$sha" ]]
