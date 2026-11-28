#!/usr/bin/env bash
source "$(dirname "$0")/common.sh"
export KUBECONFIG="$STUDY_RUNTIME/kubeconfig"
kc=(kubectl -n transfer)
case "$1" in
  up)
    footprint=${2:-full}
    replicas=${3:-2}
    checkout_subject train_ticket .run/train-ticket
    mkdir -p .run/telemetry
    chmod 777 .run/telemetry
    if [[ ! -s "$KUBECONFIG" ]]; then
      ver='v1.32.3+k3s1'
      base="https://github.com/k3s-io/k3s/releases/download/$ver"
      curl -fsSL --retry 3 "$base/k3s" -o .run/k3s
      curl -fsSL --retry 3 "$base/sha256sum-amd64.txt" -o .run/k3s-checksums
      (cd .run && awk '$2=="k3s" || $2=="*k3s"' k3s-checksums | sha256sum -c -)
      chmod +x .run/k3s
      sudo systemd-run --unit=transfer-k3s "$STUDY_RUNTIME/k3s" server --write-kubeconfig "$KUBECONFIG" --write-kubeconfig-mode 644 --disable traefik --disable servicelb --disable metrics-server
      for i in {1..75}; do
        [[ -n $(kubectl get nodes -o name 2>/dev/null) ]] && break
        sleep 2
      done
      kubectl wait --for=condition=Ready nodes --all --timeout=180s
    fi
    kubectl create namespace transfer --dry-run=client -o yaml | kubectl apply -f -
    python scripts/train_manifest.py infra "$footprint" | kubectl -n transfer apply -f -
    for name in tsdb nacos rabbitmq skywalking; do "${kc[@]}" rollout status deploy/"$name" --timeout=240s; done
    # The image uses a temporary local-socket server during database initialization.
    # Check the TCP listener used by application clients before applying their manifests.
    database_ready=false
    for i in {1..100}; do
      if "${kc[@]}" exec deploy/tsdb -- mysql --protocol=TCP -h127.0.0.1 -uts -pstudy-only ts -NBe 'select 1' >/dev/null 2>&1; then
        database_ready=true
        break
      fi
      sleep 2
    done
    if [[ $database_ready != true ]]; then
      "${kc[@]}" exec deploy/tsdb -- mysql --protocol=TCP -h127.0.0.1 -uts -pstudy-only ts -NBe 'select 1'
    fi
    registry=$("${kc[@]}" get svc nacos -o jsonpath='{.spec.clusterIP}')
    curl --noproxy '*' -fsS --retry 45 --retry-all-errors --retry-delay 2 --max-time 4 "http://$registry:8848/nacos/v1/console/health/readiness"
    python scripts/train_manifest.py apps "$footprint" --order-replicas "$replicas" | kubectl -n transfer apply -f -
    # A multi-object watch can exhaust its deadline just as the last deployments become available.
    if ! "${kc[@]}" wait --for=condition=Available deployment --all --timeout="${TT_READY_TIMEOUT:-26m}"; then
      "${kc[@]}" get deployment -o json --request-timeout=10s > evidence/deployment-wait-timeout.json
      jq -e '.items | length > 0 and all(.[];
        .status.observedGeneration == .metadata.generation and
        .status.availableReplicas == .spec.replicas and
        any(.status.conditions[]; .type == "Available" and .status == "True"))' \
        evidence/deployment-wait-timeout.json >/dev/null
      echo 'All deployments available in the Kubernetes snapshot immediately after the wait timed out.'
    fi
    "${kc[@]}" rollout status deployment/ts-order-service --timeout=180s
    svcport=$("${kc[@]}" get svc ts-gateway-service -o jsonpath='{.spec.ports[0].port}')
    "${kc[@]}" port-forward svc/ts-gateway-service "18080:$svcport" >.run/forward.log 2>&1 &
    echo $! > .run/forward.pid
    python -m study.readiness train-ticket "$replicas"
    for i in {1..60}; do curl -s -o /dev/null --max-time 2 http://127.0.0.1:18080/ && exit 0; sleep 2; done
    exit 1
    ;;
  one|two)
    count=1; if [[ $1 == two ]]; then count=2; fi
    "${kc[@]}" scale deployment/ts-order-service --replicas="$count"
    "${kc[@]}" rollout status deployment/ts-order-service --timeout=300s
    python -m study.readiness train-ticket "$count"
    ;;
  db-off) "${kc[@]}" scale deployment/tsdb --replicas=0; "${kc[@]}" wait --for=delete pod -l app=tsdb --timeout=90s ;;
  db-on) "${kc[@]}" scale deployment/tsdb --replicas=1; "${kc[@]}" rollout status deployment/tsdb --timeout=120s ;;
  status) "${kc[@]}" get deploy,pod -o wide ;;
  logs)
    "${kc[@]}" get events --sort-by=.lastTimestamp | tail -65
    "${kc[@]}" get pods -o json | jq '[.items[] | {pod:.metadata.name,containers:[(.status.containerStatuses // [])[]|{ready,restartCount,lastState}]}]'
    for name in nacos ts-gateway-service ts-travel-service ts-order-service ts-preserve-service skywalking; do
      "${kc[@]}" logs deployment/"$name" --tail=40 2>/dev/null || true
    done
    ;;
  sql) shift; "${kc[@]}" exec -i deployment/tsdb -- mysql -uts -pstudy-only ts --batch --raw --skip-column-names -e "$1" ;;
  *) exit 2 ;;
esac
