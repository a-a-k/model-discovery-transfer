#!/usr/bin/env bash
source "$(dirname "$0")/common.sh"
phase="$1"
system="$2"
footprint="$3"
mode="$4"
seed="${5:-0}"
profile="${6:-normal}"
if [[ $phase != calibrate ]]; then
  [[ $(jq -r .system inputs/settings.json) == "$system" ]]
  footprint=$(jq -r .footprint inputs/settings.json)
fi
python -m pip install --quiet pyyaml==6.0.2 requests==2.32.3
start=$(date +%s)
trap 'rc=$?; printf "{\"system\":\"%s\",\"phase\":\"%s\",\"seed\":%s,\"load\":\"%s\",\"start\":%s,\"end\":%s,\"exit\":%s,\"run_id\":\"%s\",\"run_attempt\":%s}\n" "$system" "$phase" "$seed" "$profile" "$start" "$(date +%s)" "$rc" "$GITHUB_RUN_ID" "$GITHUB_RUN_ATTEMPT" > evidence/job.json' EXIT
{ uname -sr; nproc; free -m; df -h /; } >evidence/runner.txt
bash "scripts/$system.sh" up "$footprint"
bash "scripts/$system.sh" status >evidence/deployment.txt
if [[ $system == fineract ]]; then
  docker inspect $(docker compose -f deploy/fineract/compose.yaml ps -q) --format '{{.Config.Image}} {{.Image}}' >evidence/images.txt
else
  KUBECONFIG="$STUDY_RUNTIME/kubeconfig" kubectl -n transfer get pods -o json | jq '[.items[] | {pod:.metadata.name,images:[(.status.containerStatuses // [])[]| {image,imageID}]}]' >evidence/images.json
fi
python -m study.campaign "$phase" --system "$system" --footprint "$footprint" --mode "$mode" --seed "$seed" --load "$profile"
