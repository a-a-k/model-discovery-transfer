#!/usr/bin/env bash
source "$(dirname "$0")/common.sh"
mkdir -p .run/bin
image='ghcr.io/mb3r-lab/mb3r-software-complex-repro@sha256:b6fb43c7988168cd2d80b2df37881bf6972d8018b824be69dadb5c4c41416e90'
docker pull "$image" >/dev/null
cid=$(docker create "$image")
trap 'docker rm "$cid" >/dev/null' EXIT
for exe in procrustes bering sheaft; do docker cp "$cid:/usr/local/bin/$exe" ".run/bin/$exe"; done
docker cp "$cid:/artifact/toolchain-lock.json" evidence/pbs-lock.json
sha256sum .run/bin/* > evidence/pbs-binaries.sha256
