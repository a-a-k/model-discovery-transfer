#!/usr/bin/env bash
source "$(dirname "$0")/common.sh"

case_id=$1
budget=${2:-70}
[[ $case_id == g822-115-29s || $case_id == d94-1012-60s ]]
((budget >= 10 && budget <= 70)) || { echo 'Budget must be between 10 and 70 minutes.' >&2; exit 2; }
start=$(date +%s)
deadline=$((start+budget*60))
status=setup_failed
finish() {
  local rc=$? end
  end=$(date +%s)
  if [[ ! -s evidence/rail.json ]]; then
    jq -n --arg case "$case_id" --arg status "$status" --argjson exit "$rc" \
      '{case:$case,status:"unresolved",reason:$status,job_exit:$exit}' > evidence/rail.json
  fi
  jq -n --arg phase rail --arg system train-ticket --arg status "$status" --arg sha "$GITHUB_SHA" \
    --argjson replicas 2 --argjson start "$start" --argjson end "$end" --argjson exit "$rc" \
    --argjson run "$GITHUB_RUN_ID" --argjson attempt "$GITHUB_RUN_ATTEMPT" \
    '{system:$system,phase:$phase,replicas:$replicas,status:$status,source_sha:$sha,run_id:$run,run_attempt:$attempt,
      start:$start,end:$end,elapsed_seconds:($end-$start),exit:$exit}' > evidence/job.json
}
trap finish EXIT
{ uname -sr; nproc; free -m; df -h /; } > evidence/runner.txt
timeout 120 python -m pip install --quiet pyyaml==6.0.2 requests==2.32.3

status=deployment_failed
if timeout "$((deadline-$(date +%s)))" bash scripts/train-ticket.sh up full 2; then
  bash scripts/train-ticket.sh status > evidence/deployment.txt
else
  rc=$?
  if [[ $rc == 124 ]]; then status=deployment_time_budget; fi
  exit "$rc"
fi

status=measurement_failed
remaining=$((deadline-$(date +%s)))
if ((remaining <= 0)); then status=runner_time_budget; exit 1; fi
if timeout "$remaining" python -m study.rail_qualification measure --case "$case_id" --deadline-at "$deadline"; then
  status=completed
else
  rc=$?
  if [[ $rc == 124 ]]; then status=runner_time_budget; fi
  exit "$rc"
fi
