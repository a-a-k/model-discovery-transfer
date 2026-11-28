#!/usr/bin/env bash
source "$(dirname "$0")/common.sh"

phase=$1
system=$2
replicas=$3
budget=$4
candidate=${5:-.run/no-candidate.json}
measurement=(python -m study.capacity "$phase" --system "$system" --replicas "$replicas" --candidate "$candidate")
if [[ $phase == payout ]]; then
  [[ $system == fineract && $replicas == 2 && $candidate =~ ^(3600|1800)$ ]]
  measurement=(python -m study.payout_qualification measure --window "$candidate")
fi
start=$(date +%s)
deadline=$((start+budget*60))
status=setup_failed
finish() {
  local rc=$? end
  end=$(date +%s)
  jq -n --arg phase "$phase" --arg system "$system" --arg status "$status" --arg sha "$GITHUB_SHA" \
    --argjson replicas "$replicas" --argjson start "$start" --argjson end "$end" --argjson exit "$rc" \
    --argjson run "$GITHUB_RUN_ID" --argjson attempt "$GITHUB_RUN_ATTEMPT" \
    '{system:$system,phase:$phase,replicas:$replicas,status:$status,source_sha:$sha,run_id:$run,run_attempt:$attempt,
      start:$start,end:$end,elapsed_seconds:($end-$start),exit:$exit}' > evidence/job.json
}
trap finish EXIT
{ uname -sr; nproc; free -m; df -h /; } > evidence/runner.txt
timeout 120 python -m pip install --quiet pyyaml==6.0.2 requests==2.32.3

status=deployment_failed
if timeout "$((deadline-$(date +%s)))" bash "scripts/$system.sh" up full "$replicas"; then
  bash "scripts/$system.sh" status > evidence/deployment.txt
else
  rc=$?
  if [[ $rc == 124 ]]; then status=deployment_time_budget; fi
  exit "$rc"
fi

status=measurement_failed
remaining=$((deadline-$(date +%s)))
if ((remaining <= 0)); then status=runner_time_budget; exit 1; fi
if timeout "$remaining" "${measurement[@]}" --deadline-at "$deadline"; then
  status=completed
else
  rc=$?
  if [[ $rc == 124 ]]; then status=runner_time_budget; fi
  exit "$rc"
fi
