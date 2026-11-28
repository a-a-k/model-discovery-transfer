#!/usr/bin/env bash
source "$(dirname "$0")/common.sh"
dc=(docker compose -f deploy/fineract/compose.yaml)
replicas=${3:-2}
if [[ $1 == up && $replicas == 3 ]]; then
  cp deploy/fineract/haproxy.cfg .run/haproxy-capacity.cfg
  printf '  server third api3:8080\n' >> .run/haproxy-capacity.cfg
  dc+=(-f deploy/fineract/capacity.yaml)
fi
ready() {
  local code
  for i in {1..180}; do
    code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 3 -u mifos:password -H 'Fineract-Platform-TenantId: default' http://127.0.0.1:18080/fineract-provider/api/v1/offices || true)
    [[ "$code" == 200 ]] && return 0
    sleep 3
  done
  "${dc[@]}" logs --tail=45 api1 gateway
  return 1
}
audit_sql() {
  local query=$1 result rc delay attempt=0
  for delay in 0 1 3; do
    if ((delay)); then sleep "$delay"; fi
    ((attempt+=1))
    # Use PostgreSQL's reserved local admin slots for the external, read-only observer.
    # The service's SQL users and pool settings are unchanged during the probe.
    if result=$(timeout 8 "${dc[@]}" exec -T db sh -ec '
      export PGCONNECT_TIMEOUT=2 PGAPPNAME=study-audit
      export PGOPTIONS="-c default_transaction_read_only=on -c statement_timeout=5000 -c lock_timeout=2000"
      exec psql -X -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" -d fineract_default -At -F "$2" -c "$1"
    ' audit "$query" $'\t'); then
      printf '%s audit connection attempt %s completed\n' "$(date -u +%FT%TZ)" "$attempt" >&2
      if [[ -n $result ]]; then printf '%s\n' "$result"; fi
      return 0
    else
      rc=$?
      printf '%s audit connection attempt %s failed, exit %s\n' "$(date -u +%FT%TZ)" "$attempt" "$rc" >&2
    fi
  done
  return "$rc"
}
case "$1" in
  up)
    checkout_subject fineract .run/fineract
    mkdir -p .run/telemetry
    if [[ ! -s .run/fineract-provider.war ]]; then
      sum=$(jq -r '.fineract.binary_sha512' study-lock.json)
      if [[ ! -f .run/fineract.tar.gz ]] || ! echo "$sum  .run/fineract.tar.gz" | sha512sum -c --status -; then
        bytes=$(jq -r '.fineract.binary_bytes' study-lock.json)
        if [[ -f .run/fineract.tar.gz && $(stat -c %s .run/fineract.tar.gz) -ge $bytes ]]; then
          truncate -s 0 .run/fineract.tar.gz
        fi
        for origin in https://dlcdn.apache.org https://downloads.apache.org https://archive.apache.org/dist; do
          url="$origin/fineract/1.16.1/apache-fineract-bin-1.16.1.tar.gz"
          budget=180
          if [[ $origin == https://archive.apache.org/dist ]]; then budget=1200; fi
          if curl --fail -LsS --continue-at - --connect-timeout 12 --speed-limit 16384 --speed-time 40 --max-time "$budget" -o .run/fineract.tar.gz "$url" &&
             echo "$sum  .run/fineract.tar.gz" | sha512sum -c --status -; then break; fi
        done
      fi
      echo "$sum  .run/fineract.tar.gz" | sha512sum -c -
      tar -xOzf .run/fineract.tar.gz apache-fineract-bin-1.16.1/fineract-provider.war > .run/fineract-provider.war
    fi
    "${dc[@]}" up -d db collector api1 gateway
    ready
    "${dc[@]}" up -d api2
    if [[ $replicas == 3 ]]; then "${dc[@]}" up -d api3; fi
    ;;
  one) "${dc[@]}" stop -t 2 api2; python -m study.readiness fineract 1 ;;
  two) "${dc[@]}" start api2 ;;
  db-off) "${dc[@]}" stop -t 2 db ;;
  db-on) "${dc[@]}" start db ;;
  status) "${dc[@]}" ps -a ;;
  logs) "${dc[@]}" logs --no-color --tail=90 api1 api2 gateway collector ;;
  sql) audit_sql "$2" ;;
  *) exit 2 ;;
esac
if [[ $1 == up || $1 == two ]]; then
  for i in {1..150}; do
    if "${dc[@]}" exec -T api2 bash -c 'exec 3<>/dev/tcp/127.0.0.1/8080; printf "GET /fineract-provider/api/v1/offices HTTP/1.0\r\nAuthorization: Basic bWlmb3M6cGFzc3dvcmQ=\r\nFineract-Platform-TenantId: default\r\n\r\n" >&3; read -r line <&3; [[ "$line" == *" 200 "* ]]'; then python -m study.readiness fineract "$replicas"; exit 0; fi
    sleep 3
  done
  exit 1
fi
