#!/usr/bin/env bash
source "$(dirname "$0")/common.sh"
if [[ ! -x .run/k6 ]]; then
  base=https://github.com/grafana/k6/releases/download/v0.55.2
  name=k6-v0.55.2-linux-amd64.tar.gz
  curl -fsSL --retry 3 "$base/$name" -o ".run/$name"
  curl -fsSL --retry 3 "$base/k6-v0.55.2-checksums.txt" -o .run/k6-sums
  (cd .run && grep -F "$name" k6-sums | sha256sum -c -)
  tar -xOzf ".run/$name" k6-v0.55.2-linux-amd64/k6 >.run/k6
  chmod +x .run/k6
fi
